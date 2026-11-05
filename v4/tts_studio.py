"""Native desktop audition window for the user's Yangyang GPT-SoVITS v4 voice."""
from __future__ import annotations

import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import traceback
import winsound

from tts_backend import BASE, DEFAULT_TEXT, YangyangTTS, preflight, reference_audio, reference_text

BG="#f4f6f7"; CARD="#ffffff"; INK="#293f50"; MUTED="#7d8c98"; ACCENT="#355e78"; LINE="#dce4ea"; FONT="Microsoft YaHei UI"


class TTSStudio:
    def __init__(self, root):
        self.root=root; self.engine=YangyangTTS();self.events=queue.Queue();self.busy=False;self.closed=False;self.result=None;self.started=0;self.phase="尚未加载模型";self.worker=None
        root.title("秧秧 · 语音试听室");root.geometry("940x720");root.minsize(800,660);root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.style=ttk.Style(root);self.style.theme_use("clam")
        self.style.configure("TCombobox",padding=5,fieldbackground=CARD,background=CARD)
        self.style.configure("Horizontal.TProgressbar",background="#86a7bc",troughcolor="#e5edf1",bordercolor=BG,lightcolor="#86a7bc",darkcolor="#86a7bc")
        header=tk.Frame(root,bg="#213e53",height=94);header.pack(fill="x");header.pack_propagate(False)
        tk.Label(header,text="秧秧  /  语音试听室",bg="#213e53",fg="#f2f7fa",font=(FONT,21)).pack(anchor="w",padx=27,pady=(15,2))
        tk.Label(header,text="把想说的话，交给熟悉的声音。",bg="#213e53",fg="#adc4d3",font=(FONT,9)).pack(anchor="w",padx=29)
        body=tk.Frame(root,bg=BG);body.pack(fill="both",expand=True,padx=25,pady=22)
        left=tk.Frame(body,bg="#e6edf2",width=205);left.pack(side="left",fill="y",padx=(0,23));left.pack_propagate(False)
        self.portrait=None
        try:
            from PIL import Image,ImageTk
            image=Image.open(BASE.parent/"prototype"/"assets"/"yangyang_idle.png").convert("RGBA");image.thumbnail((185,205),Image.Resampling.LANCZOS)
            self.portrait=ImageTk.PhotoImage(image)
            tk.Label(left,image=self.portrait,bg="#e6edf2").pack(pady=(20,9))
        except (ImportError,OSError):
            tk.Label(left,text="秧",font=(FONT,60),bg="#e6edf2",fg=ACCENT).pack(pady=45)
        tk.Label(left,text="秧秧 · 中文声线",font=(FONT,13),bg="#e6edf2",fg=INK).pack(pady=(2,5))
        tk.Label(left,text="GPT-SoVITS v4\n你的角色权重 + 参考音频",font=(FONT,9),bg="#e6edf2",fg=MUTED,justify="center").pack()
        self.button(left,"试听参考语音",self.play_reference).pack(pady=(19,13),padx=16,fill="x")
        tk.Frame(left,height=1,bg="#d0dce4").pack(fill="x",padx=17,pady=8)
        self.hardware=tk.Label(left,text="推理设备：加载后显示",bg="#e6edf2",fg="#688398",font=(FONT,8),wraplength=170,justify="left");self.hardware.pack(anchor="w",padx=17,pady=6)
        tk.Label(left,text="本地生成，不上传文本或声音。\n生成音频保存在 v4 / outputs。\n\n当前先验证纯中文；不提供\n尚未训练的情绪切换。",font=(FONT,8),bg="#e6edf2",fg=MUTED,wraplength=170,justify="left").pack(anchor="w",padx=17,pady=11)
        self.button(left,"打开音频文件夹",self.open_outputs).pack(side="bottom",fill="x",padx=16,pady=17)
        self.main=tk.Frame(body,bg=BG);self.main.pack(side="left",fill="both",expand=True)
        row=tk.Frame(self.main,bg=BG);row.pack(fill="x")
        self.label(row,"让秧秧说点什么",14).pack(side="left")
        self.counter=self.label(row,"0 / 500",8,MUTED);self.counter.pack(side="right")
        box=tk.Frame(self.main,bg=CARD,highlightbackground=LINE,highlightthickness=1);box.pack(fill="both",expand=True,pady=(12,10))
        self.text=tk.Text(box,bg=CARD,fg=INK,font=(FONT,12),wrap="word",relief="flat",bd=0,padx=15,pady=14,height=6,undo=True,spacing2=4)
        self.text.pack(fill="both",expand=True);self.text.insert("1.0",DEFAULT_TEXT)
        self.text.bind("<<Modified>>",self.update_count)
        presets=tk.Frame(self.main,bg=BG);presets.pack(fill="x",pady=(0,15))
        for label,text in (("日常问候",DEFAULT_TEXT),("轻声陪伴","我在。如果现在不想说太多，也可以先安静地待一会儿。"),("较长测试","风经过的地方，也会留下回声。漂泊者，今天的旅途辛苦了。无论现在想聊些什么，我都会认真听。让我们放慢脚步，歇一会儿再出发吧。")):
            self.button(presets,label,lambda t=text:self.preset(t),small=True).pack(side="left",padx=(0,7))
        settings=tk.Frame(self.main,bg=BG);settings.pack(fill="x",pady=(0,9))
        self.label(settings,"语速",9).grid(row=0,column=0,sticky="w")
        self.speed=tk.DoubleVar(value=1.0);self.speed_label=self.label(settings,"1.00 ×",9,ACCENT);self.speed_label.grid(row=0,column=2,padx=(6,15))
        tk.Scale(settings,from_=.7,to=1.3,resolution=.05,orient="horizontal",variable=self.speed,showvalue=False,bg=BG,fg=INK,troughcolor="#dce6ed",highlightthickness=0,bd=0,length=170,command=lambda v:self.speed_label.config(text=f"{float(v):.2f} ×")).grid(row=0,column=1,sticky="ew",padx=8)
        self.label(settings,"采样步数",9).grid(row=0,column=3)
        self.steps=tk.StringVar(value="16")
        ttk.Combobox(settings,textvariable=self.steps,values=["8","16","32"],state="readonly",width=4,font=(FONT,9)).grid(row=0,column=4,padx=(7,0))
        settings.grid_columnconfigure(1,weight=1)
        self.label(self.main,"16 步用于快速试听，32 步用于对比细节；语速是模型真实参数。",8,MUTED).pack(anchor="w",pady=(0,14))
        actions=tk.Frame(self.main,bg=BG);actions.pack(fill="x")
        self.load_button=self.button(actions,"加载语音模型",self.load_model);self.load_button.pack(side="left")
        self.generate_button=self.button(actions,"生成语音  →",self.generate,primary=True);self.generate_button.pack(side="left",padx=9)
        self.cancel_button=self.button(actions,"取消生成",self.cancel);self.cancel_button.pack(side="right");self.cancel_button.configure(state="disabled")
        self.progress=ttk.Progressbar(self.main,mode="indeterminate");self.progress.pack(fill="x",pady=(15,8))
        self.status=self.label(self.main,"尚未加载模型。可直接点击「生成语音」，首次会先加载。",9,MUTED,wraplength=590);self.status.pack(anchor="w")
        result=tk.Frame(self.main,bg="#eaf0f3");result.pack(fill="x",pady=(15,0))
        self.result_label=tk.Label(result,text="生成后，这里会显示时长、耗时和采样率。",bg="#eaf0f3",fg="#7790a0",font=(FONT,9),wraplength=520,justify="left");self.result_label.pack(anchor="w",padx=13,pady=(12,8))
        playback=tk.Frame(result,bg="#eaf0f3");playback.pack(fill="x",padx=10,pady=(0,11))
        self.play_button=self.button(playback,"▶  播放",self.play);self.play_button.pack(side="left",padx=3);self.play_button.configure(state="disabled")
        self.button(playback,"■  停止播放",lambda:winsound.PlaySound(None,0)).pack(side="left",padx=3)
        self.save_button=self.button(playback,"另存为 WAV",self.save_as);self.save_button.pack(side="right",padx=3);self.save_button.configure(state="disabled")
        self.autoplay=tk.BooleanVar(value=True)
        self.autoplay_control=tk.Checkbutton(self.main,text="生成完成后自动播放",variable=self.autoplay,bg=BG,fg=MUTED,activebackground=BG,font=(FONT,8),highlightthickness=0)
        self.autoplay_control.pack(anchor="w",pady=(8,0))
        self.update_count();self.root.after(100,self.poll)
        try:preflight()
        except (FileNotFoundError,ValueError) as error:self.status.config(text=str(error),fg="#a35b51")

    def label(self,parent,text,size=10,color=INK,**kw):return tk.Label(parent,text=text,bg=parent.cget("bg"),fg=color,font=(FONT,size),anchor="w",justify="left",**kw)

    def button(self,parent,text,command,primary=False,small=False):return tk.Button(parent,text=text,command=lambda:self.safe(command),font=(FONT,8 if small else 10),bg=ACCENT if primary else "#e1e9ee",fg=CARD if primary else "#506f85",activebackground="#d2e2eb",activeforeground=INK,relief="flat",bd=0,padx=12,pady=8,cursor="hand2")

    def safe(self,fn):
        try:return fn()
        except Exception as e:messagebox.showerror("语音试听",str(e),parent=self.root)

    def update_count(self,event=None):
        self.counter.config(text=f"{len(self.text.get('1.0','end-1c'))} / 500")
        self.text.edit_modified(False)

    def preset(self,text):self.text.delete("1.0","end");self.text.insert("1.0",text);self.update_count()

    def set_busy(self,value):
        self.busy=value
        for button in (self.load_button,self.generate_button):button.config(state="disabled" if value else "normal")
        self.cancel_button.config(state="normal" if value else "disabled")
        if value:self.started=time.monotonic();self.progress.start(12)
        else:self.progress.stop()

    def run_job(self,fn):
        if self.busy:return
        self.set_busy(True)
        def work():
            try:self.events.put(("done",fn()))
            except InterruptedError as e:self.events.put(("cancelled",str(e)))
            except Exception as e:
                traceback.print_exc();self.events.put(("error",f"{type(e).__name__}: {e}"))
        self.worker=threading.Thread(target=work,daemon=True,name="yangyang-tts")
        self.worker.start()

    def report(self,message):self.events.put(("status",message))

    def load_model(self):self.run_job(lambda:self.engine.load(self.report))

    def generate(self):
        from tts_backend import validate_text
        text=validate_text(self.text.get("1.0","end-1c"));speed=self.speed.get();steps=int(self.steps.get())
        winsound.PlaySound(None,0)
        self.result=None;self.play_button.config(state="disabled");self.save_button.config(state="disabled")
        self.result_label.config(text="本次语音正在准备，完成后即可试听。")
        self.run_job(lambda:self.engine.synthesize(text,speed,steps,progress=self.report))

    def cancel(self):
        if self.busy:self.engine.cancel();self.phase="正在取消 · 已开始的模型加载需完成后退出";self.cancel_button.config(state="disabled")

    def poll(self):
        if self.closed:return
        while True:
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=="status":self.phase=value
            else:
                self.set_busy(False)
                if kind=="done":
                    self.hardware.config(text="推理设备："+self.engine.device_label)
                    self.phase="模型已就绪，可以生成语音。"
                    if hasattr(value,"path"):
                        self.result=value;self.phase="语音已生成，文件已保存在 outputs。"
                        self.result_label.config(text=f"{value.seconds:.1f} 秒音频  ·  推理 {value.elapsed:.1f} 秒  ·  {value.sample_rate//1000} kHz\n{Path(value.path).name}")
                        self.play_button.config(state="normal");self.save_button.config(state="normal")
                        if self.autoplay.get():self.safe(self.play)
                elif kind=="cancelled":self.phase="本次生成已取消，没有发布音频。"
                else:
                    self.phase="生成未完成。可以重试；详细原因见 logs / tts_studio.log。"
                    messagebox.showerror("语音生成未完成",value+"\n\n完整记录在 v4/logs/tts_studio.log",parent=self.root)
        elapsed=f"  ·  已等待 {int(time.monotonic()-self.started)} 秒" if self.busy else ""
        self.status.config(text=self.phase+elapsed)
        self.root.after(120,self.poll)

    def play(self):
        if self.result and Path(self.result.path).exists():winsound.PlaySound(self.result.path,winsound.SND_FILENAME|winsound.SND_ASYNC)

    def play_reference(self):winsound.PlaySound(str(reference_audio()),winsound.SND_FILENAME|winsound.SND_ASYNC)

    def save_as(self):
        if not self.result:return
        target=filedialog.asksaveasfilename(parent=self.root,title="保存秧秧语音",initialfile=Path(self.result.path).name,defaultextension=".wav",filetypes=[("WAV 音频","*.wav")])
        if target and Path(target).resolve()!=Path(self.result.path).resolve():shutil.copy2(self.result.path,target)

    def open_outputs(self):
        folder=BASE/"outputs";folder.mkdir(exist_ok=True);os.startfile(folder)

    def close(self):
        if self.busy and not messagebox.askyesno("退出试听室","生成尚未完成。退出将停止本次任务，确定退出吗？",parent=self.root):return
        self.closed=True;self.engine.cancel();winsound.PlaySound(None,0);self.root.destroy()
        if self.busy:os._exit(0)


def main():
    try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError,OSError):pass
    logs=BASE/"logs";logs.mkdir(exist_ok=True)
    log=(logs/"tts_studio.log").open("a",encoding="utf-8",buffering=1)
    sys.stdout=log;sys.stderr=log
    print("\n--- TTS studio",datetime.now().isoformat(),"---",flush=True)
    try:
        root=tk.Tk();root.tk.call("tk","scaling",1.333333);app=TTSStudio(root)
        if "--ui-smoke" in sys.argv:
            root.update();root.update_idletasks()
            for widget in (app.generate_button,app.save_button,app.autoplay_control):
                if not widget.winfo_ismapped() or widget.winfo_rooty()+widget.winfo_height()>root.winfo_rooty()+root.winfo_height():
                    raise RuntimeError("试听窗口存在未显示或溢出的主要控件。")
            root.destroy();print("Native TTS UI smoke passed, including control visibility.",flush=True);return
        if "--warmup" in sys.argv:root.after(350,app.load_model)
        root.mainloop()
    except Exception as e:
        traceback.print_exc()
        ctypes.windll.user32.MessageBoxW(None,f"语音试听室未能启动：{e}\n请查看 v4/logs/tts_studio.log","启动提示",0x10)
        raise


if __name__=="__main__":main()
