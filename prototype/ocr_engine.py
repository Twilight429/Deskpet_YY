"""Real Windows.Media.Ocr engine in an owned, persistent helper process."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import uuid


class OcrError(RuntimeError):
    pass


def prepare_image(image,preprocessing='none'):
    from PIL import Image,ImageOps
    if preprocessing not in ('none','game_subtitles'):raise ValueError('未知 OCR 画面模式。')
    frame=image.convert('RGB')
    if preprocessing=='game_subtitles':
        # Bright caption glyphs with dark outlines on an animated background.
        # This preset is explicit and can be disabled for other game UI styles.
        mask=frame.convert('L').point(lambda value:255 if value>=170 else 0)
        frame=ImageOps.invert(mask).resize((frame.width*2,frame.height*2),Image.Resampling.LANCZOS).convert('RGB')
    frame.thumbnail((2600,2600))
    return frame


class WindowsOcrEngine:
    def __init__(self, cache_dir,preprocessing='none'):
        self.cache_dir=Path(cache_dir)
        self.proc=None
        self.reader=None
        self.messages=queue.Queue()
        self.lock=threading.Lock()
        self.lifecycle_lock=threading.Lock()
        self.language=None
        self.preprocessing=preprocessing

    def _read(self, proc, messages):
        try:
            for line in proc.stdout:
                try:messages.put(json.loads(line))
                except (ValueError,UnicodeError):pass
        except OSError:
            pass
        finally:
            messages.put({"kind":"error","detail":"OCR helper exited."})

    def _receive(self, timeout):
        try:
            message=self.messages.get(timeout=timeout)
        except queue.Empty:
            self.close()
            raise OcrError("中文 OCR 响应超时，请重新启动采集。") from None
        if message.get("kind")=="error":
            raise OcrError("Windows 中文 OCR 不可用，请检查中文识别语言包或重试。")
        return message

    def start(self):
        proc=self.proc
        if proc and proc.poll() is None:
            return
        if os.name!="nt":raise OcrError("自动 OCR 当前需要 Windows。")
        shell=Path(os.environ.get("WINDIR",r"C:\Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
        self.close()
        with self.lifecycle_lock:
            self.messages=queue.Queue()
            self.proc=subprocess.Popen([str(shell),"-NoLogo","-NoProfile","-NonInteractive","-File",
                str(Path(__file__).with_name("windows_ocr_worker.ps1"))],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                encoding="utf-8",text=True,bufsize=1,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.reader=threading.Thread(target=self._read,args=(self.proc,self.messages),daemon=True,name="ocr-results")
            self.reader.start()
        ready=self._receive(20)
        if ready.get("kind")!="ready":raise OcrError("OCR 初始化失败。")
        self.language=ready["language"]

    def recognize(self, image):
        with self.lock:
            self.start()
            proc=self.proc
            if proc is None:raise OcrError("OCR 已停止。")
            self.cache_dir.mkdir(parents=True,exist_ok=True)
            job=uuid.uuid4().hex
            path=self.cache_dir/(job+".png")
            try:
                # Windows OCR has an image size limit; preserve aspect ratio.
                frame=prepare_image(image,self.preprocessing)
                frame.save(path)
                proc.stdin.write(json.dumps({"id":job,"path":str(path.resolve())})+"\n")
                proc.stdin.flush()
                result=self._receive(12)
                if result.get("id")!=job:raise OcrError("OCR 响应失效，请重新采集。")
                return result
            except (OSError,ValueError) as error:
                raise OcrError("无法完成本机字幕识别。") from error
            finally:
                path.unlink(missing_ok=True)

    def close(self):
        with self.lifecycle_lock:
            proc,reader=self.proc,self.reader
            self.proc=self.reader=None
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except (OSError,subprocess.TimeoutExpired):
                    pass
            except OSError:
                pass
        if reader is not None:
            reader.join(timeout=1)
        # Leave stdout with the reader if the pipe has not received EOF yet.
        streams=(proc.stdin,) if reader is not None and reader.is_alive() else (proc.stdin,proc.stdout)
        for stream in streams:
            if stream is not None:
                try:stream.close()
                except OSError:pass
