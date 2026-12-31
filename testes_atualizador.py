"""Testes offline: sem baixar ou executar instaladores reais."""
import copy
import hashlib
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from contextlib import closing
from urllib.error import HTTPError
from urllib.request import Request
from unittest.mock import patch
import ama_updater as u

REPO="PietroExemplo/AMA-Releases"
NEXT=(*u.APP_VERSION[:3],u.APP_VERSION[3]+1)
TAG="v"+".".join(map(str,NEXT))
NAME=f"AlbionMarketAnalyzer_Auto{NEXT[3]}_Setup_x64.exe"
PAYLOAD=b"MZ"+b"fixture offline somente teste"*1000

def manifest(data=PAYLOAD):
    return {"draft":False,"prerelease":False,"tag_name":TAG,"body":"Correções",
            "assets":[{"name":NAME,"state":"uploaded","browser_download_url":f"https://github.com/{REPO}/releases/download/{TAG}/{NAME}",
                      "digest":"sha256:"+hashlib.sha256(data).hexdigest(),"size":len(data)}]}

class Response(io.BytesIO):
    def __init__(self,payload,location="https://release-assets.githubusercontent.com/fixture",length=None):
        super().__init__(payload);self.location=location
        self.headers={"Content-Length":str(length)} if length is not None else {}
    def geturl(self):return self.location

class ReleaseTests(unittest.TestCase):
    def test_valid(self):
        r=u.parse_release(manifest(),REPO)
        self.assertEqual(r.version,NEXT);self.assertEqual(r.name,NAME)
        self.assertEqual(r.digest,hashlib.sha256(PAYLOAD).hexdigest())
    def test_no_update_equal_and_older(self):
        for version in (u.APP_VERSION,(0,0,0,1)):
            m=manifest();m["tag_name"]="v"+".".join(map(str,version));self.assertIsNone(u.parse_release(m,REPO))
    def test_numeric_comparison(self):
        self.assertGreater(u.parse_version("v5.1.7.100"),u.parse_version("v5.1.7.99"))
    def test_invalid_versions(self):
        for tag in ("latest","v5.1.7","v5.1.7.14-beta","v5.1.7.0001","v5.1.7.65536","v5.1.7.-1","v5.1.7.1\n",None):
            with self.subTest(tag=tag),self.assertRaises(u.UpdateError):u.parse_version(tag)
    def test_draft_prerelease(self):
        for flag in ("draft","prerelease"):
            m=manifest();m[flag]=True
            with self.assertRaises(u.UpdateError):u.parse_release(m,REPO)
    def test_no_or_duplicate_asset(self):
        for n in (0,2):
            m=manifest();m["assets"]*=n
            with self.assertRaises(u.UpdateError):u.parse_release(m,REPO)
    def test_wrong_asset(self):
        for field,bad in [("digest",None),("digest","sha256:"+"z"*64),("size",True),("size",0),("size",u.MAX_INSTALLER+1),("state","new"),("browser_download_url","https://evil.invalid/installer.exe"),("browser_download_url","http://github.com/"+REPO),("name","portable.exe")]:
            m=manifest();m["assets"][0][field]=bad
            with self.subTest(field=field,bad=bad),self.assertRaises(u.UpdateError):u.parse_release(m,REPO)
    def test_repo_validation(self):
        for repo in ("","https://github.com/foo/bar","x/..","x/a/b","x/a?token=x","x/a\n",None):
            self.assertFalse(u.valid_repo(repo))
        self.assertTrue(u.valid_repo(REPO))
    def test_host_validation(self):
        for url in ("http://github.com/a","https://github.com.evil.invalid/","https://github.com@evil.invalid/foo","https://user@github.com/x","https://github.com:8080/","file:///tmp/x"):
            self.assertFalse(u.secure_host(url,u.RELEASE_HOSTS))
        self.assertTrue(u.secure_host("https://release-assets.githubusercontent.com/a",u.RELEASE_HOSTS))
    def test_redirect_rejected(self):
        handler=u.RestrictedRedirect(u.RELEASE_HOSTS)
        with self.assertRaises(u.UpdateError):
            handler.redirect_request(Request("https://github.com/test"),None,302,"",{},"https://evil.invalid/x")
    def test_check_http_success(self):
        def fake(url,hosts,accept):
            self.assertEqual(url,"https://api.github.com/repos/"+REPO+"/releases/latest")
            self.assertEqual(hosts,{"api.github.com"})
            return Response(json.dumps(manifest()).encode())
        self.assertEqual(u.check_latest(REPO,fake).version,NEXT)
    def test_http_404_and_rate_limit(self):
        for code in (404,403,429,500):
            def fake(*a):raise HTTPError("https://api.github.com",code,"error",{},None)
            with self.assertRaises(u.UpdateError):u.check_latest(REPO,fake)
    def test_1000_manifest_variations(self):
        import random
        rnd=random.Random(14)
        for i in range(1000):
            m=manifest()
            k=rnd.randrange(5)
            if k==0:m["assets"][0]["digest"]="sha256:"+("a"*63)+str(i)
            elif k==1:m["assets"][0]["browser_download_url"]+=f"?redirect={i}"
            elif k==2:m["assets"][0]["size"]=u.MAX_INSTALLER+i+1
            elif k==3:m["assets"][0]["state"]=f"pending{i}"
            else:m["assets"].append(copy.deepcopy(m["assets"][0]))
            # k=0 possui tamanho incorreto para i>=10; para os demais,
            # inserimos explicitamente um caractere não hexadecimal.
            if k==0:m["assets"][0]["digest"]="sha256:"+"g"+format(i,"063x")
            with self.assertRaises(u.UpdateError):u.parse_release(m,REPO)
    def test_oversized_metadata(self):
        with self.assertRaises(u.UpdateError):u.check_latest(REPO,lambda *a:Response(b"x"*(u.MAX_METADATA+1)))

class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.release=u.parse_release(manifest(),REPO)
    def download(self,data=PAYLOAD,location="https://release-assets.githubusercontent.com/fixture",length=None,cancel=None,progress=lambda a,b:None):
        return u.download_release(self.release,self.root,progress,opener=lambda *a,**kw:Response(data,location,length),cancel=cancel)
    def assert_no_partial(self):
        dirs=list((self.root/"updates").glob("*")) if (self.root/"updates").exists() else []
        self.assertEqual(dirs,[])
    def test_reutiliza_download_verificado(self):
        path=self.download()
        self.assertEqual(path,u.download_release(self.release,self.root,opener=lambda *a,**kw:self.fail("rede")))
        path.write_bytes(b"MZ")
        self.assertNotEqual(path,self.download())

    def test_valid_download(self):
        progress=[]
        path=self.download(progress=lambda a,b:progress.append((a,b)))
        self.assertEqual(path.read_bytes(),PAYLOAD);self.assertEqual(progress[-1],(len(PAYLOAD),len(PAYLOAD)));u.verify_file(path,self.release)
    def test_wrong_hash_same_size(self):
        with self.assertRaises(u.UpdateError):self.download(data=PAYLOAD[:-1]+b"x")
        self.assert_no_partial()
    def test_truncated_and_oversized(self):
        for data in (PAYLOAD[:-1],PAYLOAD+b"x"):
            with self.assertRaises(u.UpdateError):self.download(data=data)
            self.assert_no_partial()
    def test_untrusted_redirect(self):
        with self.assertRaises(u.UpdateError):self.download(location="https://evil.invalid/x")
        self.assert_no_partial()
    def test_content_length_mismatch(self):
        with self.assertRaises(u.UpdateError):self.download(length=len(PAYLOAD)+1)
        self.assert_no_partial()
    def test_cancel(self):
        cancel=threading.Event();cancel.set()
        with self.assertRaises(u.UpdateError):self.download(cancel=cancel)
        self.assert_no_partial()
    def test_cancel_during_download(self):
        cancel=threading.Event()
        with self.assertRaises(u.UpdateError):self.download(cancel=cancel,progress=lambda a,b:cancel.set())
        self.assert_no_partial()
    def test_post_download_tamper(self):
        path=self.download();path.write_bytes(PAYLOAD[:-1]+b"x")
        with self.assertRaises(u.UpdateError):u.verify_file(path,self.release)
    def test_not_executable(self):
        data=b"ZZinvalid";self.release=u.parse_release(manifest(data),REPO)
        with self.assertRaises(u.UpdateError):self.download(data=data)
        self.assert_no_partial()
    def test_insufficient_space(self):
        with patch("ama_updater.shutil.disk_usage",return_value=type("Disk",(),{"free":0})()):
            with self.assertRaises(u.UpdateError):self.download()
    def test_installer_command_mocked(self):
        import ctypes
        from unittest.mock import MagicMock
        f=self.download();dll=MagicMock();dll.kernel32.SetDllDirectoryW.return_value=1
        with patch.object(u.sys,"platform","win32"),patch.object(u.sys,"frozen",True,create=True),patch.object(ctypes,"windll",dll,create=True),patch("ama_updater.subprocess.Popen") as popen:
            u.launch_installer(f,self.release,True)
            args,kwargs=popen.call_args
            self.assertIn("/SILENT",args[0]);self.assertIn("/AMAUPDATE=1",args[0])
            self.assertIn("/NORESTART",args[0]);self.assertNotIn("/FORCECLOSEAPPLICATIONS",args[0])
            self.assertTrue(kwargs["close_fds"]);self.assertEqual(kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"],"1")
            u.launch_installer(f,self.release,True,on_exit=True)
            self.assertIn("/AMAUPDATE=2",popen.call_args.args[0])
            u.launch_installer(f,self.release,False)
            args,_=popen.call_args
            self.assertNotIn("/SILENT",args[0]);self.assertNotIn("/AMAUPDATE=1",args[0])
    def test_old_release_blocked(self):
        from dataclasses import replace
        self.release=replace(self.release,version=u.APP_VERSION)
        with self.assertRaises(u.UpdateError):self.download()
    def test_large_payload(self):
        data=b"MZ"+b"t"*(3*1024*1024)
        self.release=u.parse_release(manifest(data),REPO)
        self.assertEqual(self.download(data=data).stat().st_size,len(data))

class ShutdownTests(unittest.TestCase):
    def test_capture_writer_finishes_before_backup(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        order=[]
        def worker(name):
            obj=Mock()
            obj.is_alive.side_effect=[True,False]
            obj.join.side_effect=lambda *_:order.append(name)
            return obj
        capture=SimpleNamespace(thread=worker("capture"),offer_writer=worker("writer"))
        u.wait_capture_shutdown(capture)
        self.assertEqual(order,["capture","writer"])

    def test_busy_writer_blocks_unsafe_backup(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        worker=Mock();worker.is_alive.return_value=True
        capture=SimpleNamespace(thread=None,offer_writer=worker)
        with self.assertRaisesRegex(u.UpdateError,"gravação"):
            u.wait_capture_shutdown(capture,timeout=0)

class BackupTests(unittest.TestCase):
    def test_sqlite_wal_and_config(self):
        with tempfile.TemporaryDirectory(prefix="AMA teste ç ") as d:
            root=Path(d);db_path=root/"mercado_v47.sqlite3"
            db=sqlite3.connect(db_path)
            try:
                db.execute("PRAGMA journal_mode=WAL");db.execute("CREATE TABLE compras(id INTEGER)");db.execute("INSERT INTO compras VALUES(123)");db.commit()
                (root/"config_v2.json").write_text('{"colunas":["item"]}',encoding="utf-8")
                (root/"historico_v2.json").write_text('{"compras":1}',encoding="utf-8")
                folder=u.backup_user_data(root)
                with closing(sqlite3.connect(folder/db_path.name)) as b:self.assertEqual(b.execute("SELECT id FROM compras").fetchone(),(123,))
                self.assertEqual((folder/"config_v2.json").read_bytes(),(root/"config_v2.json").read_bytes())
                self.assertEqual((folder/"historico_v2.json").read_bytes(),(root/"historico_v2.json").read_bytes())
                self.assertTrue((folder/"backup-ok.txt").is_file());self.assertEqual(db.execute("SELECT id FROM compras").fetchone(),(123,))
            finally:db.close()
    def test_empty_data(self):
        with tempfile.TemporaryDirectory() as d:self.assertTrue((u.backup_user_data(d)/"backup-ok.txt").is_file())
    def test_corrupt_db_blocks_backup(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"mercado_v47.sqlite3").write_bytes(b"not sqlite")
            with self.assertRaises(sqlite3.DatabaseError):u.backup_user_data(root)
            self.assertEqual(list((root/"backups").iterdir()),[])
    def test_never_execute_on_development(self):
        r=u.parse_release(manifest(),REPO)
        with patch.object(u.sys,"platform","win32"),patch.object(u.sys,"frozen",False,create=True):
            with self.assertRaises(u.UpdateError):u.launch_installer("untrusted.exe",r,False)

if __name__=="__main__":unittest.main()
