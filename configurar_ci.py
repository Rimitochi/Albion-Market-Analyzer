import os
from pathlib import Path
from ama_updater import valid_repo

def configurar(repo, numero):
    auto = 14 + int(numero)
    if not valid_repo(repo) or not 15 <= auto <= 65535:
        raise ValueError("Canal ou número da versão inválido")
    return f'APP_VERSION = (5, 1, 7, {auto})\nUPDATE_REPOSITORY = {repo!r}\n'

if __name__ == "__main__":
    Path("ama_update_config.py").write_text(configurar(os.environ["GITHUB_REPOSITORY"],
        os.environ["GITHUB_RUN_NUMBER"]), encoding="ascii")
