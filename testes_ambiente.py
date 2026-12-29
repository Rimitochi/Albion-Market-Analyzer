import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

import ambiente_ama as ama


class Editor(unittest.TestCase):
    def test_scapy_ausente(self):
        with patch.object(ama.importlib, "import_module", side_effect=[
                Mock(), Mock(), ModuleNotFoundError("No module named 'scapy'")]):
            self.assertEqual(ama.missing_modules(), ["scapy.all: No module named 'scapy'"])

    def test_ambiente_pronto(self):
        with patch.object(ama,"missing_modules",return_value=[]), patch.object(ama,"prepare") as prepare:
            ama.start_if_needed("main.py")
            prepare.assert_not_called()

    def test_nao_reinstala(self):
        with patch.object(subprocess,"run",return_value=Mock(returncode=0)) as run:
            self.assertTrue(ama.prepare(Path(sys.executable),lambda:self.fail("nova instalação")))
            self.assertEqual(run.call_count,1)

    def test_instalacao_isolada(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess,"run") as run:
            py=Path(tmp)/"editor"/"Scripts"/"python.exe"
            self.assertFalse(ama.prepare(py,lambda:False))
            run.assert_not_called()
            self.assertTrue(ama.prepare(py,lambda:True))
            commands=[call.args[0] for call in run.call_args_list]
            self.assertEqual(commands[0],[sys.executable,"-m","venv",str(py.parent.parent)])
            self.assertEqual(commands[1][:4],[str(py),"-m","pip","install"])
            self.assertIn("scapy>=2.6.1,<3",commands[1])
            self.assertEqual(commands[2],[str(py),"-c",ama.PROBE])

    def test_sem_recursao_ou_exe(self):
        with patch.object(ama,"missing_modules") as check:
            with patch.dict(os.environ,AMA_EDITOR_CHILD="1"):
                ama.start_if_needed("main.py")
            with patch.object(sys,"frozen",True,create=True):
                ama.start_if_needed("main.py")
            check.assert_not_called()

    @unittest.skipUnless(os.getenv("GITHUB_ACTIONS")=="true" and sys.platform=="win32",
                         "Validação de instalação em máquina Windows temporária")
    def test_instalacao_windows_real(self):
        import json
        with tempfile.TemporaryDirectory(prefix="AMA Editor ") as tmp:
            py=Path(tmp)/"ambiente"/"Scripts"/"python.exe"
            self.assertTrue(ama.prepare(py,lambda:True))
            self.assertTrue(ama.prepare(py,lambda:self.fail("Tentou instalar novamente")))
            report=Path(tmp)/"diagnostico.json"
            subprocess.run([str(py), "main.py", "--verificar-bibliotecas", str(report)],
                           check=True,timeout=90)
            data=json.loads(report.read_text(encoding="utf-8"))
            self.assertTrue(data["ok"],data)
            print("Scapy verificado no ambiente do editor:",data["checks"]["Scapy"])
