"""Interface de atualização. Consultas, downloads e backups fora da thread Tk."""
import queue
import shutil
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import ama_updater as updater
from ama_update_config import APP_VERSION, UPDATE_REPOSITORY

class UpdatePanel:
    def __init__(self,app,side,root):
        self.app=app;self.root=Path(root);self.release=None;self.file=None
        self.busy=False;self.notice=None;self.results=queue.Queue();self.cancel=threading.Event()
        self.stage="";self.install_dialog=None
        self.page=ttk.Frame(app.host,padding=14);app.pages["Atualizações"]=self.page
        self.nav=ttk.Button(side,text="Atualizações",style="Nav.TButton",command=self.show)
        self.nav.pack(fill="x",pady=2,before=app.catnav);app.navbuttons["Atualizações"]=self.nav
        ttk.Label(self.page,text="Atualizações do programa",style="Title.TLabel").pack(anchor="w",pady=(0,12))
        self.version=tk.StringVar(value="Versão instalada: "+".".join(map(str,APP_VERSION[:3]))+" Auto "+str(APP_VERSION[3]))
        ttk.Label(self.page,textvariable=self.version).pack(anchor="w",pady=3)
        ttk.Label(self.page,text="Canal: "+(UPDATE_REPOSITORY or "não configurado neste executável"),wraplength=900).pack(anchor="w",pady=3)
        self.on_exit=False
        self.disabled_path=self.root/"atualizacao_manual.flag"
        self.auto=tk.BooleanVar(value=not self.disabled_path.exists())
        ttk.Checkbutton(self.page,text="Baixar automaticamente e instalar ao fechar o programa",
            variable=self.auto,command=self.save_mode).pack(anchor="w",pady=4)
        bar=ttk.Frame(self.page);bar.pack(fill="x",pady=12)
        self.check_btn=ttk.Button(bar,text="Verificar atualizações",command=lambda:self.check(False));self.check_btn.pack(side="left")
        self.action_btn=ttk.Button(bar,text="Baixar atualização",command=self.download,state="disabled");self.action_btn.pack(side="left",padx=6)
        self.cancel_btn=ttk.Button(bar,text="Cancelar download",command=self.cancel.set,state="disabled");self.cancel_btn.pack(side="left",padx=6)
        self.discard_btn=ttk.Button(bar,text="Descartar download",command=self.discard,state="disabled");self.discard_btn.pack(side="left",padx=6)
        self.status=tk.StringVar(value="Aguardando verificação." if updater.valid_repo(UPDATE_REPOSITORY) else "Use o instalador publicado pelo GitHub Actions para ativar as atualizações.")
        ttk.Label(self.page,textvariable=self.status,wraplength=960).pack(fill="x",pady=5)
        self.progress=ttk.Progressbar(self.page,mode="determinate",maximum=100,length=400);self.progress.pack(fill="x",pady=(2,12))
        ttk.Label(self.page,text="Novidades da versão").pack(anchor="w")
        self.notes=tk.Text(self.page,height=12,wrap="word",bg="#f0d8b2",fg="#392719",padx=10,pady=8,state="disabled")
        self.notes.pack(fill="both",expand=True,pady=5)
        ttk.Label(self.page,text="O programa consulta o GitHub; nenhum dado de compras, baús ou configurações é enviado. No modo automático, feche o AMA após o download e aguarde o instalador terminar.",wraplength=960).pack(fill="x",pady=5)
        self.app.after(180,self.poll)
        if updater.valid_repo(UPDATE_REPOSITORY):
            self.app.after(3000,lambda:self.check(True))
            self.app.after(30*60*1000,self.periodic)
        else:self.check_btn.configure(state="disabled")

    def show(self): self.app.show_page("Atualizações")
    def periodic(self):
        if not self.busy and not self.file:self.check(True)
        self.app.after(30*60*1000,self.periodic)

    def set_notes(self,text):
        self.notes.configure(state="normal");self.notes.delete("1.0","end");self.notes.insert("1.0",text);self.notes.configure(state="disabled")

    def work(self,stage,func):
        self.busy=True;self.stage=stage
        self.check_btn.configure(state="disabled");self.action_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal" if stage=="download" else "disabled");self.discard_btn.configure(state="disabled")
        def worker():
            try:self.results.put(("done",stage,func()))
            except Exception as ex:self.results.put(("error",stage,str(ex)[:300] or type(ex).__name__))
        threading.Thread(target=worker,daemon=True,name="ama-update-"+stage).start()

    def check(self,automatic=False):
        if self.busy or not updater.valid_repo(UPDATE_REPOSITORY):return
        if self.file:
            self.status.set("Uma atualização já está baixada. Instale-a ou descarte-a antes de verificar novamente.")
            return
        self.automatic=automatic;self.status.set("Consultando versões publicadas…")
        self.work("check",updater.check_latest)

    def download(self):
        if self.busy or not self.release:return
        self.cancel.clear();self.progress["value"]=0
        self.status.set("Baixando instalador e verificando SHA-256…")
        release=self.release
        self.work("download",lambda:updater.download_release(release,self.root,lambda a,b:self.results.put(("progress",a,b)),cancel=self.cancel))

    def discard(self):
        if self.busy or not self.file:return
        try:shutil.rmtree(self.file.parent)
        except OSError as ex:
            self.status.set("Não foi possível descartar: "+str(ex)[:160]);return
        self.file=None;self.progress["value"]=0;self.discard_btn.configure(state="disabled")
        self.action_btn.configure(text="Baixar atualização",command=self.download,state="normal")
        self.status.set("Download descartado. Nenhuma alteração feita na instalação.")

    def save_mode(self):
        try:
            if self.auto.get():
                self.disabled_path.unlink(missing_ok=True)
            else:
                self.disabled_path.touch()
        except OSError:
            self.auto.set(self.disabled_path.exists() is False)
            self.status.set("Não foi possível salvar a preferência de atualização.")
            return
        self.status.set("Modo automático ativo." if self.auto.get() else "Modo manual ativo.")

    def has_tasks(self):
        return any(getattr(self.app,k,False) for k in ("running","local_running","depth_running","auto_query_busy","auto_chest_busy","_capture_control_busy")) or getattr(self.app,"quantity_editor",None) is not None

    def on_close(self):
        if (updater.installer_running() or self.busy or not self.file or not self.release or not self.auto.get()
                or self.has_tasks() or not updater.installed_executable()):
            return False
        self.install(on_exit=True)
        return self.busy

    def install(self,on_exit=False):
        if self.busy or not self.file or not self.release:return
        if updater.installer_running():
            self.status.set("Já existe uma instalação do AMA em andamento.");return
        if sys.platform!="win32" or not getattr(sys,"frozen",False):
            self.status.set("Instale pelo EXE empacotado no Windows. O modo Python não executa o instalador.");return
        app=self.app
        if self.has_tasks():
            messagebox.showinfo("Atualização","Aguarde as consultas e edições em andamento antes de instalar.",parent=app);return
        self.installed=updater.installed_executable()
        prompt=("O AMA será fechado, fará um backup dos dados e instalará a atualização. "
                +("O programa será reaberto ao terminar." if self.installed else "Este EXE é portátil; o instalador abrirá a janela de instalação. Use o novo atalho depois."))
        if not on_exit and not messagebox.askyesno("Instalar "+self.release.label,prompt,parent=app):return
        if self.has_tasks():
            self.status.set("Uma consulta iniciou enquanto a confirmação estava aberta. Tente novamente após terminar.");return
        self.on_exit=on_exit
        app._update_installing=True
        self.capture_was_running=bool(app.capture.thread and app.capture.thread.is_alive())
        app.capture.stop()
        self.install_dialog=tk.Toplevel(app);self.install_dialog.title("Preparando atualização");self.install_dialog.transient(app)
        self.install_dialog.protocol("WM_DELETE_WINDOW",lambda:None)
        ttk.Label(self.install_dialog,text="Encerrando a captura e salvando backup do banco…",padding=20,wraplength=380).pack()
        spinner=ttk.Progressbar(self.install_dialog,mode="indeterminate");spinner.pack(fill="x",padx=20,pady=(0,20));spinner.start(15)
        self.install_dialog.grab_set()
        self.status.set("Criando backup…")
        def prepare():
            updater.wait_capture_shutdown(app.capture)
            updater.verify_file(self.file,self.release)
            return updater.backup_user_data(self.root)
        self.work("backup",prepare)

    def resume_after_failure(self):
        self.app._update_installing=False
        if self.install_dialog is not None:
            self.install_dialog.destroy();self.install_dialog=None
        if self.capture_was_running:
            def restart():
                old=self.app.capture.thread
                if old and old.is_alive() and self.app.capture.stop_event.is_set():
                    self.app.after(1000,restart);return
                self.app.capture.start()
            restart()

    def poll(self):
        try:
            for _ in range(50):
                row=self.results.get_nowait()
                if row[0]=="progress":
                    _,a,b=row;self.progress["value"]=100*a/b;self.status.set(f"Baixando: {a/1048576:.1f} de {b/1048576:.1f} MB")
                    continue
                result,stage,value=row;self.busy=False
                self.check_btn.configure(state="normal");self.cancel_btn.configure(state="disabled")
                if result=="error":
                    self.status.set(("Verificação indisponível: " if stage=="check" else "Atualização não concluída: ")+value)
                    if stage=="backup":self.resume_after_failure()
                    if self.file:self.action_btn.configure(text="Instalar agora",command=self.install,state="normal");self.discard_btn.configure(state="normal")
                    elif self.release:self.action_btn.configure(text="Baixar atualização",command=self.download,state="normal")
                    continue
                if stage=="check":
                    self.release=value;self.set_notes(value.notes or "Sem notas de versão.") if value else self.set_notes("")
                    if value:
                        self.nav.configure(text="Atualizações • nova")
                        self.status.set("Disponível: "+value.label)
                        self.action_btn.configure(text="Baixar atualização",command=self.download,state="normal")
                        if self.automatic and self.auto.get() and updater.installed_executable():
                            self.download()
                        elif self.automatic and self.notice!=value.version:
                            self.notice=value.version
                            if messagebox.askyesno("Atualização disponível",value.label+" está disponível. Abrir a tela de atualizações?",parent=self.app):self.show()
                    else:
                        self.status.set("Você já está na versão mais recente.");self.nav.configure(text="Atualizações")
                        self.action_btn.configure(state="disabled")
                elif stage=="download":
                    self.file=value;self.progress["value"]=100;self.discard_btn.configure(state="normal")
                    self.status.set("SHA-256 confirmado. A instalação começará ao fechar o AMA." if self.auto.get() and updater.installed_executable() else "SHA-256 confirmado. Clique em Instalar agora.")
                    self.action_btn.configure(text="Instalar agora",command=self.install,state="normal")
                elif stage=="backup":
                    # A interface está modal e os workers de mercado estão ociosos.
                    try:
                        updater.launch_installer(self.file,self.release,self.installed,self.on_exit)
                    except Exception as ex:
                        self.resume_after_failure();self.status.set("Não foi possível abrir o instalador: "+str(ex)[:250]);self.action_btn.configure(state="normal");self.discard_btn.configure(state="normal")
                    else:
                        self.file=None;self.app._update_installing=False;self.app.close();return
        except queue.Empty:pass
        self.app.after(180,self.poll)
