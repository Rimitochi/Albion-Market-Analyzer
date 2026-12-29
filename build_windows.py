"""Compila e testa em um runner Windows descartável."""
import json
import os
from pathlib import Path
import subprocess
import sys
from ama_update_config import UPDATE_REPOSITORY, APP_VERSION

def run(*cmd):
    subprocess.run(cmd, check=True, timeout=900)

if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true" or not UPDATE_REPOSITORY:
        sys.exit("Execute no GitHub Actions.")
    py = sys.executable
    run(py, "preparar_build.py")
    run(py, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--noupx", "--name", "AlbionMarketAnalyzer", "--icon", "AMA.ico",
        "--version-file", "ama_version_info.txt", "--add-data", "AMA.ico:.",
        "--collect-all", "scapy", "--collect-data", "certifi", "main.py")
    iscc = Path(os.environ["ProgramFiles(x86)"])/"Inno Setup 6"/"ISCC.exe"
    run(iscc, "AlbionMarketAnalyzer.iss")
    setup = Path("dist")/Path("build-setup-name.txt").read_text().strip()
    exe = "AlbionMarketAnalyzer.exe"
    run(py, "verify_pe.py", Path("dist")/exe, setup)
    run(setup.resolve(), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-")
    installed = Path(os.environ["LOCALAPPDATA"])/"Programs"/"Albion Market Analyzer"/exe
    report = Path("dist/verificacao.json").resolve()
    run(installed, "--verificar-bibliotecas", report)
    data = json.loads(report.read_text(encoding="utf8"))
    print(data)
    if not data["ok"] or UPDATE_REPOSITORY not in data["checks"]["Atualizador"]["detail"]:
        sys.exit("O instalador não passou no teste do canal.")
    run(py, "preparar_build.py", "--finalizar")
