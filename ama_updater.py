"""Atualização opt-in do AMA, independente da captura e das APIs de mercado."""
from dataclasses import dataclass
from pathlib import Path
from contextlib import closing
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from ama_update_config import APP_VERSION, UPDATE_REPOSITORY

MAX_INSTALLER=512*1024*1024
MAX_METADATA=1024*1024
USER_AGENT="AlbionMarketAnalyzer/"+".".join(map(str,APP_VERSION))
RELEASE_HOSTS={"github.com","release-assets.githubusercontent.com","objects.githubusercontent.com","github-releases.githubusercontent.com"}
APP_ID="{A8F5E897-2013-4C41-8C67-8C3120D8C2AC}"
SETUP_MUTEX=r"Local\AlbionMarketAnalyzer_Setup_A8F5E897"
BACKUP_NAMES=("mercado_v47.sqlite3","config_v2.json","historico_v2.json")
BACKUP_DATABASES=(BACKUP_NAMES[0],"fama_v1.sqlite3")

class UpdateError(RuntimeError): pass

@dataclass(frozen=True)
class Release:
    version: tuple
    tag: str
    name: str
    url: str
    digest: str
    size: int
    notes: str
    @property
    def label(self):
        return ".".join(map(str,self.version[:3]))+" Auto "+str(self.version[3])

def valid_repo(repo):
    return isinstance(repo,str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}",repo)) and repo.split("/")[1] not in (".","..")

def parse_version(tag):
    if not isinstance(tag,str) or not re.fullmatch(r"v(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){3}",tag):
        raise UpdateError("Identificador de versão inválido (esperado v5.1.7.15).")
    version=tuple(map(int,tag[1:].split(".")))
    if any(n>65535 for n in version):raise UpdateError("Número de versão inválido.")
    return version

def secure_host(url,hosts):
    try:
        p=urlsplit(url)
        return p.scheme=="https" and p.hostname in hosts and p.username is None and p.password is None and p.port in (None,443)
    except (ValueError,TypeError): return False

def parse_release(data,repo,current=APP_VERSION):
    if not valid_repo(repo):raise UpdateError("Repositório de atualização não configurado.")
    if not isinstance(data,dict):raise UpdateError("Resposta de atualização inválida.")
    if data.get("draft") is not False or data.get("prerelease") is not False:
        raise UpdateError("A publicação não é uma versão estável.")
    tag=data.get("tag_name")
    version=parse_version(tag)
    if version<=tuple(current):return None
    name=f"AlbionMarketAnalyzer_Auto{version[3]}_Setup_x64.exe"
    assets=data.get("assets")
    if not isinstance(assets,list):raise UpdateError("Publicação sem instaladores.")
    matches=[a for a in assets if isinstance(a,dict) and a.get("name")==name]
    if len(matches)!=1:raise UpdateError("Instalador x64 ausente ou ambíguo na publicação.")
    asset=matches[0]
    expected=f"https://github.com/{repo}/releases/download/{tag}/{name}"
    if asset.get("browser_download_url")!=expected or asset.get("state")!="uploaded":
        raise UpdateError("Endereço ou estado do instalador inválido.")
    digest=asset.get("digest")
    if not isinstance(digest,str) or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}",digest):
        raise UpdateError("GitHub não forneceu o SHA-256 do instalador. Aguarde a publicação completa.")
    size=asset.get("size")
    if type(size) is not int or not 2<=size<=MAX_INSTALLER:
        raise UpdateError("Tamanho do instalador inválido.")
    notes=data.get("body") if isinstance(data.get("body"),str) else ""
    return Release(version,tag,name,expected,digest[7:].lower(),size,notes[:6000])

class RestrictedRedirect(HTTPRedirectHandler):
    def __init__(self,hosts):self.hosts=hosts
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not secure_host(newurl,self.hosts):raise UpdateError("Redirecionamento de atualização não permitido.")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def open_https(url,hosts,accept,timeout=15):
    if not secure_host(url,hosts):raise UpdateError("Endereço HTTPS de atualização inválido.")
    req=Request(url,headers={"User-Agent":USER_AGENT,"Accept":accept,"Accept-Encoding":"identity"})
    return build_opener(RestrictedRedirect(hosts)).open(req,timeout=timeout)

def check_latest(repo=UPDATE_REPOSITORY,opener=open_https):
    if not valid_repo(repo):raise UpdateError("Atualizações não configuradas neste executável.")
    url=f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        with opener(url,{"api.github.com"},"application/vnd.github+json") as r:
            payload=r.read(MAX_METADATA+1)
            if len(payload)>MAX_METADATA:raise UpdateError("Resposta de atualização grande demais.")
            return parse_release(json.loads(payload),repo)
    except HTTPError as ex:
        if ex.code==404:raise UpdateError("Repositório público ou versão estável ainda não publicada.") from ex
        if ex.code in (403,429):raise UpdateError("GitHub limitou a consulta. Tente novamente mais tarde.") from ex
        raise UpdateError(f"GitHub retornou HTTP {ex.code}.") from ex

def verify_file(path,release):
    path=Path(path)
    if path.name!=release.name or not path.is_file() or path.stat().st_size!=release.size:
        raise UpdateError("Arquivo incompleto ou nome inesperado.")
    with path.open("rb") as f:
        if f.read(2)!=b"MZ":raise UpdateError("O arquivo não é um executável Windows.")
        f.seek(0)
        digest=hashlib.file_digest(f,"sha256").hexdigest()
    if not hmac.compare_digest(digest,release.digest):raise UpdateError("SHA-256 divergente. Instalação bloqueada.")

def download_release(release,root,progress=lambda a,b:None,opener=open_https,cancel=None):
    if release.version<=APP_VERSION:raise UpdateError("Atualização antiga ou igual à instalada.")
    root=Path(root)/"updates";root.mkdir(parents=True,exist_ok=True)
    # Reaproveita um download concluído em uma sessão anterior após nova verificação.
    for path in root.glob("download-*/"+release.name):
        if path.is_symlink() or path.parent.is_symlink() or path.resolve().parent.parent != root.resolve():
            continue
        try:
            verify_file(path,release)
        except (OSError,UpdateError):
            continue
        progress(release.size,release.size)
        return path
    if shutil.disk_usage(root).free<release.size+32*1024*1024:raise UpdateError("Espaço insuficiente para baixar a atualização.")
    folder=Path(tempfile.mkdtemp(prefix="download-",dir=root));dest=folder/release.name;temp=folder/"installer.part"
    total=0;last=0.;start=time.monotonic();digest=hashlib.sha256()
    try:
        with opener(release.url,RELEASE_HOSTS,"application/octet-stream",timeout=30) as r,temp.open("xb") as f:
            if not secure_host(r.geturl(),RELEASE_HOSTS):raise UpdateError("Origem final inesperada.")
            length=r.headers.get("Content-Length")
            if length is not None and int(length)!=release.size:raise UpdateError("Tamanho anunciado diverge do GitHub.")
            while True:
                if cancel is not None and cancel.is_set():raise UpdateError("Download cancelado.")
                if time.monotonic()-start>1800:raise UpdateError("Tempo máximo do download excedido.")
                chunk=r.read(256*1024)
                if not chunk:break
                total+=len(chunk)
                if total>release.size:raise UpdateError("Arquivo maior que o tamanho anunciado.")
                digest.update(chunk);f.write(chunk)
                now=time.monotonic()
                if now-last>=.15:progress(total,release.size);last=now
            f.flush();os.fsync(f.fileno())
        if total!=release.size or not hmac.compare_digest(digest.hexdigest(),release.digest):
            raise UpdateError("Download incompleto ou SHA-256 divergente.")
        temp.replace(dest);verify_file(dest,release);progress(total,release.size)
        return dest
    except BaseException:
        shutil.rmtree(folder,ignore_errors=True)
        raise

def backup_user_data(root):
    """Cópia consistente de SQLite em WAL e arquivos de usuário; não toca os originais."""
    root=Path(root);base=root/"backups";base.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix=time.strftime("pre-update-%Y%m%d-%H%M%S-"),dir=base))
    try:
        for name in BACKUP_DATABASES:
            db=root/name
            if not db.is_file():continue
            # URI codificada por pathlib, compatível com espaços e Unicode.
            start=time.monotonic()
            def deadline(status,remaining,total):
                if time.monotonic()-start>120:raise UpdateError("Tempo máximo do backup excedido.")
            with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as src, closing(sqlite3.connect(folder/db.name,timeout=5)) as dst:
                src.backup(dst,pages=256,progress=deadline,sleep=.05)
                if dst.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise UpdateError("Backup SQLite não passou na verificação.")
        for name in BACKUP_NAMES[1:]:
            source=root/name
            if source.is_file():shutil.copy2(source,folder/name)
        (folder/"backup-ok.txt").write_text("Backup pré-atualização concluído.\n",encoding="utf-8")
        return folder
    except BaseException:
        shutil.rmtree(folder,ignore_errors=True)
        raise

def installed_executable(executable=None):
    """Identifica a instalação Inno existente; não confunde o EXE portátil com ela."""
    if sys.platform!="win32" or not getattr(sys,"frozen",False):return False
    try:
        import winreg
        key=r"Software\Microsoft\Windows\CurrentVersion\Uninstall"+chr(92)+APP_ID+"_is1"
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_READ|view) as h:
                    loc,_=winreg.QueryValueEx(h,"InstallLocation")
                if os.path.normcase(str((Path(loc)/"AlbionMarketAnalyzer.exe").resolve()))==os.path.normcase(str(Path(executable or sys.executable).resolve())):return True
            except OSError:pass
    except (ImportError,OSError,ValueError):pass
    return False

def installer_running():
    """An installer's mutex prevents a second AMA window launching another Setup."""
    if sys.platform!="win32":return False
    try:
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.OpenMutexW.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR]
        kernel.OpenMutexW.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenMutexW(0x100000,False,SETUP_MUTEX)
        if handle:
            kernel.CloseHandle(handle)
            return True
        return ctypes.get_last_error()==5
    except (OSError,AttributeError):return False

def wait_capture_shutdown(capture,timeout=18):
    """Wait for capture first and its price writer second, before the backup."""
    deadline=time.monotonic()+timeout
    for label,thread in (("captura",getattr(capture,"thread",None)),
                         ("gravação dos preços",getattr(capture,"offer_writer",None))):
        if thread is not None and thread.is_alive():
            thread.join(max(0.,deadline-time.monotonic()))
        if thread is not None and thread.is_alive():
            raise UpdateError("A "+label+" ainda está encerrando. Tente novamente.")

def launch_installer(path,release,installed,on_exit=False):
    if sys.platform!="win32" or not getattr(sys,"frozen",False):raise UpdateError("Instalação automática disponível no EXE do Windows.")
    if release.version<=APP_VERSION:raise UpdateError("Instalação de versão antiga ou igual bloqueada.")
    if installer_running():raise UpdateError("Outra atualização do AMA está em andamento.")
    verify_file(path,release)
    args=[str(Path(path).resolve()),"/NORESTART","/NOFORCECLOSEAPPLICATIONS","/NORESTARTAPPLICATIONS"]
    if installed:args+=["/SILENT","/SP-","/AMAUPDATE=2" if on_exit else "/AMAUPDATE=1"]
    # Sem shell, sem privilégios adicionais e respeitando a opção de atualização.
    # PyInstaller: o novo programa não deve herdar o diretório temporário do bootloader.
    env=os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"]="1"
    frozen_dir=getattr(sys,"_MEIPASS",None)
    if frozen_dir and "PATH" in env:
        # Remove only paths inside the frozen program's private temp directory.
        base=os.path.normcase(os.path.abspath(frozen_dir))
        def outside(p):
            try:return os.path.commonpath([base,os.path.normcase(os.path.abspath(p))])!=base
            except ValueError:return True
        env["PATH"]=os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if outside(p))
    import ctypes
    # O instalador é externo: não deve herdar DLLs privadas do PyInstaller.
    kernel=ctypes.windll.kernel32
    if not kernel.SetDllDirectoryW(None):raise UpdateError("Não foi possível preparar o ambiente do instalador.")
    try:
        return subprocess.Popen(args,env=env,close_fds=True)
    finally:
        frozen_dir=getattr(sys,"_MEIPASS",None)
        if frozen_dir:kernel.SetDllDirectoryW(str(frozen_dir))
