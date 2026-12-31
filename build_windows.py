"""Compila e testa em um runner Windows descartável."""
import json
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import sys
import time
from ama_update_config import UPDATE_REPOSITORY, APP_VERSION

def run(*cmd):
    subprocess.run(cmd, check=True, timeout=900)

def test_update_lock(setup, installed):
    """Simula o executável ocupado durante uma atualização ao fechar."""
    log = Path("dist/ama-lock.log").resolve()
    log.unlink(missing_ok=True)
    cmd = [setup.resolve(), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
           "/SP-", "/AMAUPDATE=2", "/NOFORCECLOSEAPPLICATIONS",
           "/NORESTARTAPPLICATIONS", f"/LOG={log}"]
    def logged(marker):
        try:
            return marker in log.read_bytes().replace(bytes([0]), b"")
        except OSError:
            return False

    with installed.open("rb") as lock, subprocess.Popen(cmd) as proc:
        try:
            deadline = time.monotonic() + 45
            while not logged(b"AMA_WAIT_BEGIN"):
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("O instalador não registrou a espera pelo EXE ocupado.")
                time.sleep(.2)
            time.sleep(1)
            if proc.poll() is not None or logged(b"AMA_WAIT_END"):
                raise RuntimeError("O instalador avançou com o EXE bloqueado.")
        finally:
            lock.close()
        if proc.wait(timeout=300) or not logged(b"AMA_WAIT_END"):
            raise RuntimeError("A atualização não terminou após a liberação do EXE.")

def test_update_closes_only_target(setup, installed):
    """Exercise the real installer on multiple non-interactive locked images.

    The runner is disposable. Two sleeping test programs under the AMA install
    path act as unresponsive AMA processes. An identically named image in
    another directory must remain untouched. The Setup restores the real EXE.
    """
    log=Path("dist/ama-processes.log").resolve()
    log.unlink(missing_ok=True)
    import hashlib
    with installed.open("rb") as f:original_digest=hashlib.file_digest(f,"sha256").hexdigest()
    procs=[]
    with tempfile.TemporaryDirectory(prefix="AMA-other-") as tmp:
        other=Path(tmp)/installed.name
        # Compile a minimal, silent sleeping process rather than depending on
        # external processes or network access in an integration test.
        source="public static class AmaLockFixture { public static void Main() { System.Threading.Thread.Sleep(System.Threading.Timeout.Infinite); } }"
        ps=Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        quoted=lambda value:"'"+str(value).replace("'","''")+"'"
        command="$ErrorActionPreference='Stop'; Add-Type -TypeDefinition "+quoted(source)+" -OutputAssembly "+quoted(other)+" -OutputType ConsoleApplication"
        run(ps,"-NoLogo","-NoProfile","-NonInteractive","-Command",command)
        shutil.copyfile(other,installed)
        def start(path):
            proc=subprocess.Popen([str(path)],creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            procs.append(proc);return proc
        try:
            target_a=start(installed);target_b=start(installed);unrelated=start(other)
            time.sleep(.8)
            if any(p.poll() is not None for p in procs):
                raise RuntimeError("Os processos de teste não permaneceram ativos.")
            run(setup.resolve(),"/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/SP-",
                "/AMAUPDATE=2","/NOFORCECLOSEAPPLICATIONS","/NORESTARTAPPLICATIONS",f"/LOG={log}")
            if target_a.poll() is None or target_b.poll() is None:
                raise RuntimeError("O Setup deixou processos da instalação abertos.")
            if unrelated.poll() is not None:
                raise RuntimeError("O Setup encerrou um processo de outro diretório.")
            with installed.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=original_digest:
                    raise RuntimeError("O instalador não restaurou o EXE original.")
            content=log.read_bytes().replace(bytes([0]),b"")
            if b"AMA_CLOSE_EXIT 0" not in content or b"AMA_WAIT_END" not in content:
                raise RuntimeError("A instalação não confirmou o encerramento dos processos.")
        except Exception:
            if log.exists():print(log.read_bytes().replace(bytes([0]),b"").decode("utf-8","replace")[-12000:])
            raise
        finally:
            for proc in procs:
                if proc.poll() is None:proc.terminate()
                proc.wait(timeout=15)

if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true" or not UPDATE_REPOSITORY:
        sys.exit("Execute no GitHub Actions.")
    py = sys.executable
    run(py, "preparar_build.py")
    run(py, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--noupx", "--name", "AlbionMarketAnalyzer", "--icon", "AMA.ico",
        "--version-file", "ama_version_info.txt", "--add-data", "AMA.ico:.",
        "--add-data", "avalon_catalog.json:.", "--add-data", "AVALON_ATLAS_LICENSE.txt:.",
        "--collect-all", "scapy", "--collect-data", "certifi", "main.py")
    iscc = Path(os.environ["ProgramFiles(x86)"])/"Inno Setup 6"/"ISCC.exe"
    run(iscc, "AlbionMarketAnalyzer.iss")
    setup = Path("dist")/Path("build-setup-name.txt").read_text().strip()
    exe = "AlbionMarketAnalyzer.exe"
    run(py, "verify_pe.py", Path("dist")/exe, setup)
    run(setup.resolve(), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-")
    installed = Path(os.environ["LOCALAPPDATA"])/"Programs"/"Albion Market Analyzer"/exe
    test_update_lock(setup, installed)
    test_update_closes_only_target(setup, installed)
    report = Path("dist/verificacao.json").resolve()
    run(installed, "--verificar-bibliotecas", report)
    data = json.loads(report.read_text(encoding="utf8"))
    print(data)
    if not data["ok"] or not data["checks"]["Avalon"]["ok"] or UPDATE_REPOSITORY not in data["checks"]["Atualizador"]["detail"]:
        sys.exit("O instalador não passou no teste do canal.")
    run(py, "preparar_build.py", "--finalizar")
