"""Persistent local speech subprocess, latest-message queue and cancellation."""
from __future__ import annotations
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import uuid

ROOT=Path(__file__).resolve().parent
PYTHON=ROOT.parent/"v4"/"runtime"/"python-env"/"Scripts"/"python.exe"
CACHE=ROOT/"data"/"speech"


class SpeechBridge:
    def __init__(self,callback):
        self.callback=callback;self.proc=None;self.pending=queue.Queue();self.serial=0;self.active=None
        self.closed=False;self.lock=threading.Lock()
        self.thread=threading.Thread(target=self._loop,daemon=True,name="pet-voice")
        self.thread.start()

    @property
    def available(self):return PYTHON.is_file()

    def cancel(self):
        with self.lock:
            self.serial+=1
            if self.active and self.proc and self.proc.poll() is None:
                self._write({"action":"cancel","id":self.active})

    def submit(self,text=None,speed=1.0,steps=16):
        if not self.available:raise ValueError("未找到 v4 专用语音环境，请先运行独立语音试听室检查安装。")
        if self.closed:raise ValueError("语音组件已关闭。")
        self.cancel()
        with self.lock:
            serial=self.serial
            job={"action":"warmup" if text is None else "speak","id":uuid.uuid4().hex,"speed":speed,"steps":steps}
            if text is not None:job["text"]=text
            self.pending.put((serial,job))
        return job["id"]

    def _write(self,message):
        try:self.proc.stdin.write(json.dumps(message,ensure_ascii=False)+"\n");self.proc.stdin.flush()
        except (BrokenPipeError,OSError,ValueError,AttributeError):pass

    def _ensure_process(self):
        if self.proc and self.proc.poll() is None:return
        env=dict(os.environ);env["PYTHONIOENCODING"]="utf-8";env["PYTHONUTF8"]="1"
        flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
        self.proc=subprocess.Popen([str(PYTHON),"-u",str(ROOT/"speech_worker.py")],cwd=str(ROOT),env=env,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",bufsize=1,creationflags=flags)

    def _loop(self):
        while not self.closed:
            item=self.pending.get()
            if item is None:return
            serial,job=item
            if serial!=self.serial:continue
            try:
                with self.lock:
                    if self.closed or serial!=self.serial:continue
                    self._ensure_process()
                    self.active=job["id"];self._write(job)
                while not self.closed:
                    line=self.proc.stdout.readline()
                    if not line:raise RuntimeError("语音进程已退出，可点击重播再次启动。")
                    try:event=json.loads(line)
                    except (ValueError,TypeError):continue
                    if event.get("id")!=job["id"]:continue
                    if event.get("path"):
                        path=Path(event["path"])
                        if not path.resolve().is_relative_to(CACHE.resolve()) or path.suffix.lower()!=".wav" or not path.is_file():
                            raise RuntimeError("语音结果路径无效，已停止播放。")
                    if serial==self.serial:self.callback(event)
                    if event.get("kind") in ("done","error","cancelled"):break
            except Exception:
                if serial==self.serial and not self.closed:self.callback({"id":job["id"],"kind":"error","text":"语音组件未能完成，文字已保留。可重试朗读或检查 v4 运行环境。"})
            finally:
                with self.lock:self.active=None

    def close(self):
        self.closed=True;self.cancel();self.pending.put(None)
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:self.proc.kill()
