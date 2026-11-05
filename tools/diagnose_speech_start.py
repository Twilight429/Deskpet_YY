"""Bounded local diagnostics for numerical-library subprocess startup."""
import json
import os
from pathlib import Path
import subprocess
import time

PYTHON=Path(__file__).resolve().parents[1]/"v4/runtime/python-env/Scripts/python.exe"
for reader in (False,True):
    script="import sys; print('starting',flush=True); "
    if reader:
        script+="import threading; threading.Thread(target=lambda:sys.stdin.readline(),daemon=True).start(); "
    script+="import numpy; print('numpy-ready',flush=True)"
    startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
    proc=subprocess.Popen([str(PYTHON),"-u","-c",script],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        text=True,encoding="utf-8",startupinfo=startup,creationflags=subprocess.CREATE_NO_WINDOW)
    started=time.monotonic()
    while proc.poll() is None and time.monotonic()-started<16:time.sleep(.1)
    timed_out=proc.poll() is None
    if timed_out:proc.terminate()
    stdout,stderr=proc.communicate(timeout=5)
    print(json.dumps({"reader_thread":reader,"timeout":timed_out,"seconds":round(time.monotonic()-started,1),"stdout":stdout,"stderr":stderr[:400]}),flush=True)
