"""Capturas explícitas de tela e OCR local do Windows. Nunca envia teclas ao jogo."""
import base64
import json
import queue
import threading
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PIL import ImageGrab, ImageOps

IS_WINDOWS=sys.platform=='win32'
_FOREGROUND_CACHE=(None,0.,False)

# WinRT OCR instalado no Windows. Todas as imagens ficam no computador.
OCR_SCRIPT=r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.FileAccessMode,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapAlphaMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function AwaitResult($op, $type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null,@($op))
  $task.Wait()
  $task.Result
}
$file = AwaitResult ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:AMA_OCR_IMAGE)) ([Windows.Storage.StorageFile])
$stream = AwaitResult ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
  $decoder = AwaitResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = AwaitResult ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,[Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  if ($null -eq $engine) {
    $available = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    foreach ($lang in $available) {
      $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
      if ($null -ne $engine) { break }
    }
  }
  if ($null -eq $engine) { throw 'AMA_OCR_NO_LANGUAGE' }
  $result = AwaitResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  [Console]::Write($result.Text)
} finally {
  $stream.Dispose()
}
"""

def recognize(image):
    if not IS_WINDOWS:
        raise RuntimeError('OCR de tela disponível no Windows. Digite o nome manualmente.')
    with tempfile.TemporaryDirectory(prefix='ama-ocr-') as folder:
        path=Path(folder)/'ocr.png'
        # Amplia texto pequeno sem ultrapassar o limite do OCR do Windows.
        gray=ImageOps.grayscale(image)
        factor=min(2,2400/max(gray.size))
        gray=gray.resize((max(1,int(gray.width*factor)),max(1,int(gray.height*factor))))
        ImageOps.autocontrast(gray).save(path)
        env={**os.environ,'AMA_OCR_IMAGE':str(path)}
        encoded=base64.b64encode(OCR_SCRIPT.replace('[Console]::Write($result.Text)','[Console]::Write(($result.Lines | ForEach-Object { $_.Text }) -join [Environment]::NewLine)').encode('utf-16-le')).decode('ascii')
        powershell=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        try:
            result=subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-STA','-EncodedCommand',encoded],
                                  capture_output=True,env=env,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise RuntimeError('OCR do Windows indisponível. Digite o nome manualmente.') from exc
        if result.returncode:
            if b'AMA_OCR_NO_LANGUAGE' in result.stderr:
                raise RuntimeError('O Windows não possui idioma de OCR instalado; digite o nome.')
            raise RuntimeError('OCR do Windows indisponível. Confira o idioma de OCR ou digite o nome.')
        return result.stdout.decode('utf-8',errors='replace').strip()

def _ocr_input(image,path):
    gray=ImageOps.grayscale(image)
    factor=min(2,2400/max(gray.size))
    gray=gray.resize((max(1,int(gray.width*factor)),max(1,int(gray.height*factor))))
    ImageOps.autocontrast(gray).save(path)
    return gray.width/image.width,gray.height/image.height

# Keep the expensive WinRT engine alive only while the Avalon window is in use.
_init,_operation=OCR_SCRIPT.split('$file = AwaitResult',1)
_operation=('$file = AwaitResult'+_operation).replace('$env:AMA_OCR_IMAGE','$path')
_engine="""  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  if ($null -eq $engine) {
    $available = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    foreach ($lang in $available) {
      $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
      if ($null -ne $engine) { break }
    }
  }
  if ($null -eq $engine) { throw 'AMA_OCR_NO_LANGUAGE' }
"""
_operation=_operation.replace(_engine,'').replace('  $stream.Dispose()','  if ($null -ne $bitmap) { $bitmap.Dispose() }\n  $stream.Dispose()').replace('[Console]::Write($result.Text)',r"""
  $lines = @()
  foreach ($line in $result.Lines) {
    $words = @()
    foreach ($word in $line.Words) {
      $r = $word.BoundingRect
      $words += @{text=$word.Text; x=$r.X; y=$r.Y; w=$r.Width; h=$r.Height}
    }
    $lines += @{text=$line.Text; words=$words}
  }
  return @{text=(($result.Lines | ForEach-Object { $_.Text }) -join [Environment]::NewLine); lines=$lines}
""")
SESSION_SCRIPT=_init+"""
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
"""+_engine+"""
function ReadImage($path) {
"""+_operation+"""
}
while ($null -ne ($line = [Console]::ReadLine())) {
  try {
    $path = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($line))
    $data = ReadImage $path
    [Console]::WriteLine((ConvertTo-Json -Depth 7 -Compress -InputObject $data))
  } catch {
    [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{error='OCR indisponivel'}))
  }
}
"""

class OCRSession:
    """Um worker local reutilizável, sem chamadas de rede e sem fila ilimitada."""
    def __init__(self):
        self.process=None
        self.lock=threading.Lock()
        self.closed=False

    def _start(self):
        ps=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        encoded=base64.b64encode(SESSION_SCRIPT.encode('utf-16-le')).decode('ascii')
        proc=subprocess.Popen([str(ps),'-NoProfile','-NonInteractive','-STA','-EncodedCommand',encoded],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            text=True,encoding='utf-8',errors='replace',bufsize=1,creationflags=subprocess.CREATE_NO_WINDOW)
        results=queue.Queue()
        self.process=proc;self.results=results
        def reader():
            try:
                for line in proc.stdout:results.put(line)
            finally:
                results.put(None)
                try:proc.stdout.close();proc.wait(timeout=2)
                except (OSError,subprocess.TimeoutExpired):pass
        threading.Thread(target=reader,daemon=True).start()

    def read(self,image):
        return self.read_details(image)["text"]

    def read_details(self,image):
        if not IS_WINDOWS:raise RuntimeError('OCR disponível apenas no Windows.')
        with self.lock:
            if self.closed:raise RuntimeError('Sessão de OCR encerrada.')
            try:
                if self.process is None or self.process.poll() is not None:self._start()
                if self.closed:
                    self.close();raise RuntimeError('Sessão encerrada.')
                with tempfile.TemporaryDirectory(prefix='ama-ocr-') as folder:
                    path=Path(folder)/'ocr.png'
                    sx,sy=_ocr_input(image,path)
                    self.process.stdin.write(base64.b64encode(str(path).encode('utf-8')).decode('ascii')+'\n')
                    self.process.stdin.flush()
                    result=self.results.get(timeout=20)
                    if result is None:raise RuntimeError('OCR sem resposta.')
                    data=json.loads(result)
                    if 'error' in data:raise RuntimeError('OCR indisponível.')
                    for line in data.get('lines',[]):
                        for word in line.get('words',[]):
                            for k,scale in (('x',sx),('w',sx),('y',sy),('h',sy)):word[k]=float(word[k])/scale
                    return {'text':str(data.get('text') or '').strip(),'lines':data.get('lines',[])}
            except Exception as exc:
                self.stop()
                raise RuntimeError('OCR do Windows indisponível. Confira o idioma instalado.') from exc

    def stop(self):
        p=self.process
        self.process=None
        if p is not None:
            try:p.terminate()
            except OSError:pass
            try:p.stdin.close()
            except OSError:pass

    def close(self):
        self.closed=True;self.stop()

def cursor_state():
    if not IS_WINDOWS:return None
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32
    point=w.POINT()
    if not u.GetCursorPos(c.byref(point)):return None
    return point.x,point.y,bool(u.GetAsyncKeyState(1)&0x8001)

def foreground_game():
    """Apenas confere a janela visível pelo título e nome do executável."""
    if not IS_WINDOWS:
        return None
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32
    k=c.windll.kernel32
    u.GetForegroundWindow.restype=w.HWND
    u.GetWindowTextW.argtypes=[w.HWND,w.LPWSTR,c.c_int]
    u.GetWindowThreadProcessId.argtypes=[w.HWND,c.POINTER(w.DWORD)]
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]
    k.OpenProcess.restype=w.HANDLE
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)]
    k.CloseHandle.argtypes=[w.HANDLE]
    hwnd=u.GetForegroundWindow()
    if not hwnd:
        return None
    title=c.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd,title,len(title))
    if 'albion online' not in title.value.lower():
        return None
    pid=w.DWORD()
    u.GetWindowThreadProcessId(hwnd,c.byref(pid))
    global _FOREGROUND_CACHE
    key=(hwnd,pid.value);now=time.monotonic()
    previous,expires,ok=_FOREGROUND_CACHE
    if key==previous and now<expires:return hwnd if ok else None
    handle=k.OpenProcess(0x1000,False,pid)
    if not handle:
        return None
    try:
        path=c.create_unicode_buffer(1024);length=w.DWORD(len(path))
        if not k.QueryFullProcessImageNameW(handle,0,path,c.byref(length)):
            return None
        exe=Path(path.value).name.lower().replace('-','').replace('_','')
        ok=exe in ('albiononline.exe','albiononlineclient.exe')
        _FOREGROUND_CACHE=(key,now+2.,ok)
        return hwnd if ok else None
    finally:
        k.CloseHandle(handle)

def read_keys():
    if not IS_WINDOWS:
        return False,False
    import ctypes
    state=ctypes.windll.user32.GetAsyncKeyState
    down=lambda key:bool(state(key)&0x8000)
    return bool(state(0x4e)&0x8001),down(0x11) and down(0x10) and bool(state(0x4d)&0x8001)

def capture(hwnd,tooltip=False,with_cursor=False):
    if not IS_WINDOWS or hwnd!=foreground_game():
        raise RuntimeError('A janela do Albion perdeu o foco; captura descartada.')
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32
    u.GetClientRect.argtypes=[w.HWND,c.POINTER(w.RECT)]
    u.ClientToScreen.argtypes=[w.HWND,c.POINTER(w.POINT)]
    set_dpi=getattr(u,'SetThreadDpiAwarenessContext',None)
    previous=None
    if set_dpi:
        set_dpi.argtypes=[c.c_void_p];set_dpi.restype=c.c_void_p
        previous=set_dpi(c.c_void_p(-4))
    try:
        return capture_region(u,hwnd,tooltip,with_cursor)
    finally:
        if previous:set_dpi(previous)

def capture_region(u,hwnd,tooltip,with_cursor=False):
    import ctypes as c
    from ctypes import wintypes as w
    r=w.RECT(); p=w.POINT(0,0)
    if not u.GetClientRect(hwnd,c.byref(r)) or not u.ClientToScreen(hwnd,c.byref(p)):
        raise RuntimeError('Não foi possível localizar a área visível do Albion.')
    left,top,right,bottom=p.x,p.y,p.x+r.right,p.y+r.bottom
    if tooltip or with_cursor:
        mouse=w.POINT()
        if not u.GetCursorPos(c.byref(mouse)):
            raise RuntimeError('Não foi possível localizar o cursor.')
        cursor=mouse.x-left,mouse.y-top
        if tooltip and not with_cursor:
            left,top,right,bottom=max(left,mouse.x-430),max(top,mouse.y-200),min(right,mouse.x+430),min(bottom,mouse.y+200)
    if right<=left or bottom<=top:
        raise RuntimeError('Região de captura inválida.')
    image=ImageGrab.grab(bbox=(left,top,right,bottom),all_screens=True)
    if hwnd!=foreground_game():
        raise RuntimeError('A janela mudou durante a captura; imagem descartada.')
    if all(high<5 for low,high in image.convert('RGB').getextrema()):
        raise RuntimeError('Captura escura; experimente o modo janela sem bordas.')
    return (image,cursor) if with_cursor else image

def place_secondary(widget_hwnd,game_hwnd):
    """Move a janela normal do catálogo para outro monitor, sem foco ou topmost."""
    if not IS_WINDOWS:return False
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32
    u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
    u.MonitorFromWindow.argtypes=[w.HWND,w.DWORD];u.MonitorFromWindow.restype=w.HANDLE
    u.GetWindowRect.argtypes=[w.HWND,c.POINTER(w.RECT)]
    u.SetWindowPos.argtypes=[w.HWND,w.HWND,c.c_int,c.c_int,c.c_int,c.c_int,w.UINT]
    hwnd=u.GetAncestor(widget_hwnd,2) or widget_hwnd
    current=u.MonitorFromWindow(hwnd,2);game=u.MonitorFromWindow(game_hwnd,2)
    if current!=game:return True
    class MonitorInfo(c.Structure):
        _fields_=[('cbSize',w.DWORD),('rcMonitor',w.RECT),('rcWork',w.RECT),('dwFlags',w.DWORD)]
    u.GetMonitorInfoW.argtypes=[w.HANDLE,c.POINTER(MonitorInfo)]
    monitors=[]
    callback_type=c.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,c.POINTER(w.RECT),w.LPARAM)
    @callback_type
    def cb(handle,_dc,_rect,_data):
        if handle!=game:
            info=MonitorInfo();info.cbSize=c.sizeof(info)
            if u.GetMonitorInfoW(handle,c.byref(info)):
                r=info.rcWork;monitors.append((r.left,r.top,r.right,r.bottom))
        return True
    u.EnumDisplayMonitors.argtypes=[w.HDC,c.POINTER(w.RECT),callback_type,w.LPARAM]
    if not u.EnumDisplayMonitors(None,None,cb,0) or not monitors:return False
    left,top,right,bottom=monitors[0]
    rect=w.RECT()
    if not u.GetWindowRect(hwnd,c.byref(rect)):return False
    width=min(rect.right-rect.left,right-left);height=min(rect.bottom-rect.top,bottom-top)
    # SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOOWNERZORDER: não retira o foco.
    return bool(u.SetWindowPos(hwnd,None,left,top,width,height,0x10|0x4|0x200))

def preview_position(game_hwnd):
    """Posição da prévia de desktop no canto esquerdo da janela do jogo."""
    if not IS_WINDOWS or game_hwnd!=foreground_game():return None
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32;u.GetWindowRect.argtypes=[w.HWND,c.POINTER(w.RECT)]
    rect=w.RECT()
    if not u.GetWindowRect(game_hwnd,c.byref(rect)):return None
    h=rect.bottom-rect.top;w=rect.right-rect.left
    top=min(120,max(12,h//8))
    # Allow vertical room for the resource spot chips as well as name/chests.
    width=max(224,min(420,w//4,int(max(224,h-top-20)/1.25)))
    return rect.left+12,rect.top+top,width

def prepare_preview(widget_hwnd):
    """Marca somente nossa janela desktop como não ativável antes de exibi-la."""
    if not IS_WINDOWS:return False
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32
    u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
    hwnd=u.GetAncestor(widget_hwnd,2) or widget_hwnd
    get_style=u.GetWindowLongPtrW;get_style.argtypes=[w.HWND,c.c_int];get_style.restype=c.c_ssize_t
    set_style=u.SetWindowLongPtrW;set_style.argtypes=[w.HWND,c.c_int,c.c_ssize_t];set_style.restype=c.c_ssize_t
    style=get_style(hwnd,-20)
    set_style(hwnd,-20,style|0x08000000|0x00000080|0x00000020) # NOACTIVATE | TOOLWINDOW | TRANSPARENT
    return bool(get_style(hwnd,-20)&0x08000000)

def position_preview(widget_hwnd,x,y,width,height):
    if not IS_WINDOWS:return False
    import ctypes as c
    from ctypes import wintypes as w
    u=c.windll.user32
    u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
    u.SetWindowPos.argtypes=[w.HWND,w.HWND,c.c_int,c.c_int,c.c_int,c.c_int,w.UINT]
    hwnd=u.GetAncestor(widget_hwnd,2) or widget_hwnd
    return bool(u.SetWindowPos(hwnd,w.HWND(-1),x,y,width,height,0x10|0x40|0x200))
