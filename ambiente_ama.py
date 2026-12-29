"""Inicialização local pelo editor. O instalador já contém as bibliotecas."""
import importlib
import os
from pathlib import Path
import subprocess
import sys

PACKAGES = ("requests>=2.32.5,<3", "Pillow>=11.3,<13", "scapy>=2.6.1,<3")
PROBE = ("import requests, tkinter; from PIL import Image, ImageTk; "
         "from scapy.all import sniff, UDP, IP, IPv6, conf, get_working_ifaces")


def missing_modules():
    errors = []
    for name in ("requests", "PIL.ImageTk", "scapy.all"):
        try:
            importlib.import_module(name)
        except (ImportError, OSError) as exc:
            errors.append(f"{name}: {exc}")
    return errors


def python_path():
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
    folder = local/"AlbionMarketAnalyzer"/"editor"/sys.implementation.cache_tag
    return folder/("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare(py, confirm):
    if py.is_file():
        try:
            result = subprocess.run([str(py), "-c", PROBE], timeout=45)
            if result.returncode == 0:
                return True
        except (OSError, subprocess.TimeoutExpired):
            pass
    if not confirm():
        return False
    print("Preparando o Python do AMA. Aguarde a instalação das bibliotecas…", flush=True)
    folder = py.parent.parent
    subprocess.run([sys.executable, "-m", "venv", str(folder)], check=True, timeout=120)
    subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-input", "--only-binary=:all:", *PACKAGES], check=True, timeout=300)
    subprocess.run([str(py), "-c", PROBE], check=True, timeout=60)
    return True


def start_if_needed(script):
    if getattr(sys, "frozen", False) or os.environ.get("AMA_EDITOR_CHILD") == "1":
        return
    errors = missing_modules()
    if not errors:
        return
    from tkinter import messagebox
    py = python_path()
    details = "\n".join(errors)
    def confirm():
        return messagebox.askyesno("Preparar Albion Market Analyzer",
            f"O Python selecionado pelo editor não carregou:\n{details}\n\n"
            "Criar ou reparar o ambiente do AMA e instalar Scapy, Requests e Pillow? "
            "Isso requer internet. O Python global não será alterado.\n\n"
            f"Ambiente: {py.parent.parent}")
    try:
        ready = prepare(py, confirm)
    except (OSError, subprocess.SubprocessError) as exc:
        messagebox.showerror("Falha ao preparar o AMA",
            f"{details}\n\n{exc}\nConfira a conexão e o terminal do editor. "
            "Use uma instalação do Python com Tk, venv e pip.")
        ready = False
    if not ready:
        if any(e.startswith("requests:") for e in errors):
            raise SystemExit(1)
        return
    env = dict(os.environ, AMA_EDITOR_CHILD="1")
    env.pop("PYTHONHOME", None)
    print(f"Abrindo o AMA com {py}", flush=True)
    raise SystemExit(subprocess.call([str(py), str(Path(script).resolve()), *sys.argv[1:]], env=env))
