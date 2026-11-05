"""Private stdio JSON worker. GPU inference lives outside Tk and the API client."""
from __future__ import annotations
import contextlib
import json
import queue
import faulthandler
import os
import time
from pathlib import Path
import sys
import threading
import traceback

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"v4"))
from tts_backend import YangyangTTS


def main():
    out=sys.stdout;write_lock=threading.Lock();job_lock=threading.Lock();engine=YangyangTTS()
    logs=ROOT/"data"/"logs";logs.mkdir(parents=True,exist_ok=True)
    log=(logs/"speech_worker.log").open("a",encoding="utf-8",buffering=1)
    faulthandler.enable(file=log)
    cache=ROOT/"data"/"speech"
    active={"id":None}
    commands=queue.Queue()
    def emit(job,kind,**fields):
        with write_lock:out.write(json.dumps({"id":job,"kind":kind,**fields},ensure_ascii=False)+"\n");out.flush()
    def work(job):
        ident=job["id"]
        terminal={"kind":"error","text":"语音合成未完成。"}
        try:
            faulthandler.dump_traceback_later(120,repeat=False,file=log)
            with contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
                report=lambda s:emit(ident,"status",text=s)
                if job["action"]=="warmup":
                    engine.load(report);terminal={"kind":"done","ready":True}
                else:
                    result=engine.synthesize(job["text"],float(job.get("speed",1)),int(job.get("steps",16)),
                        progress=report,output_dir=cache,save_metadata=False)
                    terminal={"kind":"done","path":result.path,"seconds":result.seconds,"elapsed":result.elapsed,"device":result.device}
        except InterruptedError:terminal={"kind":"cancelled"}
        except Exception as error:
            traceback.print_exc(file=log)
            terminal={"kind":"error","text":"语音合成暂时不可用，文字回复已保留。详情见本地语音日志。"}
        finally:faulthandler.cancel_dump_traceback_later();active["id"]=None;job_lock.release()
        emit(ident,**terminal)
    def dispatch(line):
        try:
            job=json.loads(line.decode("utf-8"))
            if not isinstance(job,dict):return True
            if job.get("action")=="cancel":
                if job.get("id")==active["id"]:engine.cancel()
                return True
            if job.get("action")=="shutdown":engine.cancel();commands.put(None);return False
            if job.get("action") not in ("speak","warmup") or not isinstance(job.get("id"),str):return True
            if not job_lock.acquire(False):emit(job["id"],"error",text="语音正在处理中，请稍后再试。");return True
            active["id"]=job["id"];commands.put(job)
        except (ValueError,TypeError,KeyError):pass
        return True
    def read_commands():
        # A blocking TextIO stdin read can hold a Windows CRT stream lock while
        # NumPy initializes native modules. Nonblocking pipe reads avoid that
        # startup deadlock and still let cancellation arrive during inference.
        fd=sys.stdin.fileno();os.set_blocking(fd,False);buffer=b""
        while True:
            try:
                chunk=os.read(fd,4096)
                if not chunk:break
                buffer+=chunk
            except BlockingIOError:
                time.sleep(.03);continue
            except OSError:
                break
            while b"\n" in buffer:
                line,buffer=buffer.split(b"\n",1)
                if not dispatch(line):return
        engine.cancel();commands.put(None)
    # Import PyTorch and perform inference on this process's main thread.
    # Only stdin cancellation is handled by a listener thread; Tk stays elsewhere.
    threading.Thread(target=read_commands,daemon=True,name="speech-commands").start()
    while True:
        job=commands.get()
        if job is None:return
        work(job)


if __name__=="__main__":main()
