"""Capturas explícitas de tela e OCR local do Windows. Nunca envia teclas ao jogo."""
import base64
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import ImageGrab, ImageOps

IS_WINDOWS=sys.platform=='win32'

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
        encoded=base64.b64encode(OCR_SCRIPT.encode('utf-16-le')).decode('ascii')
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
    handle=k.OpenProcess(0x1000,False,pid)
    if not handle:
        return None
    try:
        path=c.create_unicode_buffer(1024);length=w.DWORD(len(path))
        if not k.QueryFullProcessImageNameW(handle,0,path,c.byref(length)):
            return None
        exe=Path(path.value).name.lower().replace('-','').replace('_','')
        return hwnd if exe in ('albiononline.exe','albiononlineclient.exe') else None
    finally:
        k.CloseHandle(handle)

def read_keys():
    if not IS_WINDOWS:
        return False,False
    import ctypes
    state=ctypes.windll.user32.GetAsyncKeyState
    down=lambda key:bool(state(key)&0x8000)
    return down(0x4e),down(0x11) and down(0x10) and down(0x4d)

def capture(hwnd,tooltip=False):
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
        return capture_region(u,hwnd,tooltip)
    finally:
        if previous:set_dpi(previous)

def capture_region(u,hwnd,tooltip):
    import ctypes as c
    from ctypes import wintypes as w
    r=w.RECT(); p=w.POINT(0,0)
    if not u.GetClientRect(hwnd,c.byref(r)) or not u.ClientToScreen(hwnd,c.byref(p)):
        raise RuntimeError('Não foi possível localizar a área visível do Albion.')
    left,top,right,bottom=p.x,p.y,p.x+r.right,p.y+r.bottom
    if tooltip:
        mouse=w.POINT()
        if not u.GetCursorPos(c.byref(mouse)):
            raise RuntimeError('Não foi possível localizar o cursor.')
        left,top,right,bottom=max(left,mouse.x-430),max(top,mouse.y-200),min(right,mouse.x+430),min(bottom,mouse.y+200)
    if right<=left or bottom<=top:
        raise RuntimeError('Região de captura inválida.')
    image=ImageGrab.grab(bbox=(left,top,right,bottom),all_screens=True)
    if hwnd!=foreground_game():
        raise RuntimeError('A janela mudou durante a captura; imagem descartada.')
    if all(high<5 for low,high in image.convert('RGB').getextrema()):
        raise RuntimeError('Captura escura; experimente o modo janela sem bordas.')
    return image
