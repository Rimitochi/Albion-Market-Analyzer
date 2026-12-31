import queue
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from configurar_ci import configurar
from ama_update_ui import UpdatePanel

class Canal(unittest.TestCase):
    def test_numeracao(self):
        for n in (1,2,10,100):
            config = configurar("Usuario/Albion", n)
            self.assertIn(str((5,1,7,n+14)),config)
            self.assertIn("'Usuario/Albion'",config)

    def test_invalido(self):
        for repo,n in [("Usuario",1),("A/B",0),("A/B",65522)]:
            with self.assertRaises(ValueError):
                configurar(repo,n)

    def setUp(self):
        self.p = p = UpdatePanel.__new__(UpdatePanel)
        p.app=SimpleNamespace(after=Mock())
        p.file=True
        p.busy=False
        p.release=Mock(label="Auto 16")
        p.auto=Mock()
        p.auto.get.return_value=True
        p.install=Mock(side_effect=lambda **kw:setattr(p,"busy",True))
        p.automatic=True
        p.results=queue.Queue()
        for key in ["nav","status","action_btn","cancel_btn","check_btn","set_notes","download"]:
            setattr(p,key,Mock())

    @patch("ama_updater.installed_executable",return_value=True)
    def test_baixa(self,installed):
        self.p.results.put(("done","check",self.p.release))
        self.p.poll()
        self.p.download.assert_called_once()

    @patch("ama_updater.installed_executable",return_value=True)
    def test_ao_fechar(self,installed):
        self.assertTrue(self.p.on_close())
        self.p.install.assert_called_once_with(on_exit=True)

    @patch("ama_updater.installer_running",return_value=True)
    def test_instalador_ja_aberto(self,running):
        self.assertFalse(self.p.on_close())
        self.p.install.assert_not_called()

    @patch("ama_updater.installed_executable",return_value=True)
    def test_aguarda(self,installed):
        self.p.app.running=True
        self.assertFalse(self.p.on_close())
        self.p.app.running=False
        self.p.auto.get.return_value=False
        self.assertFalse(self.p.on_close())
        self.p.auto.get.return_value=True
        installed.return_value=False
        self.assertFalse(self.p.on_close())
        self.p.install.assert_not_called()
