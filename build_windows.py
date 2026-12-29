"""Compila e testa em um runner Windows descartável."""
import json
import os
from pathlib import Path
import subprocess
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
    report = Path("dist/verificacao.json").resolve()
    run(installed, "--verificar-bibliotecas", report)
    data = json.loads(report.read_text(encoding="utf8"))
    print(data)
    if not data["ok"] or not data["checks"]["Avalon"]["ok"] or UPDATE_REPOSITORY not in data["checks"]["Atualizador"]["detail"]:
        sys.exit("O instalador não passou no teste do canal.")
    run(py, "preparar_build.py", "--finalizar")
