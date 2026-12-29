"""Centraliza a versão do instalador e os dados da publicação."""
from pathlib import Path
import sys,hashlib
from ama_update_config import APP_VERSION,UPDATE_REPOSITORY

def main():
    if (not isinstance(APP_VERSION,tuple) or len(APP_VERSION)!=4 or
        any(type(x) is not int or not 0<=x<=65535 for x in APP_VERSION)):
        raise ValueError("APP_VERSION precisa conter quatro números de 0 a 65535.")
    version=".".join(map(str,APP_VERSION));label=".".join(map(str,APP_VERSION[:3]))+" Auto "+str(APP_VERSION[3])
    name=f"AlbionMarketAnalyzer_Auto{APP_VERSION[3]}_Setup_x64"
    root=Path(__file__).resolve().parent
    if len(sys.argv)>1 and sys.argv[1]=="--finalizar":
        setup=root/"dist"/(name+".exe")
        with setup.open("rb") as f: digest=hashlib.file_digest(f,"sha256").hexdigest()
        (root/"dist"/"SHA256SUMS.txt").write_text(f"{digest}  {setup.name}\n",encoding="ascii")
        return
    (root/"ama_build_version.iss").write_text(
        f'#define AppVersion "{label}"\n#define AppVersionNumber "{version}"\n#define SetupBaseName "{name}"\n',encoding="ascii")
    (root/"build-setup-name.txt").write_text(name+".exe\n",encoding="ascii")
    (root/"ama_version_info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={APP_VERSION!r}, prodvers={APP_VERSION!r}, mask=0x3f, flags=0x0,
    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904b0',[
    StringStruct('FileDescription','Albion Market Analyzer'),
    StringStruct('FileVersion','{version}'),
    StringStruct('ProductName','Albion Market Analyzer'),
    StringStruct('ProductVersion','{version}'),
    StringStruct('OriginalFilename','AlbionMarketAnalyzer.exe')])]),
    VarFileInfo([VarStruct('Translation',[1033,1200])])]
)
""",encoding="ascii")

if __name__=="__main__":main()
