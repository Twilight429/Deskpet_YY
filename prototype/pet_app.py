"""Native pet: direct LLM text conversations and local GPT-SoVITS speech."""
from __future__ import annotations

import ctypes
import math
import os
import queue
import threading
import winsound
import wave
import uuid
import atexit
import hashlib
from ctypes import wintypes
from pathlib import Path
import random
import sys
import time
import tkinter as tk
from tkinter import ttk, messagebox

from connection_settings import ConnectionSettings, MODELS
from deepseek_client import DeepSeekClient, DeepSeekError
from plain_dialogue import ChatSession, prepare, commit
from speech_bridge import SpeechBridge, CACHE as SPEECH_CACHE

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
PAPER, CARD, INK, MUTED, TEAL, LINE = "#f7f7f1", "#ffffff", "#2c4348", "#859396", "#36596a", "#dce4df"
KEY = "#ff00ff"
FONT = "Microsoft YaHei UI"


class ScrollPane(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=PAPER)
        self.canvas = tk.Canvas(self, bg=PAPER, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=PAPER)
        self.item = self.canvas.create_window(0, 0, anchor="nw", window=self.body)
        self.body.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.item, width=e.width))
        self.canvas.bind("<MouseWheel>", self.wheel)

    def wheel(self, event):
        self.canvas.yview_scroll(-int(event.delta/120), "units")
        return "break"

    def bind_children(self):
        def bind(widget):
            widget.bind("<MouseWheel>", self.wheel)
            for child in widget.winfo_children(): bind(child)
        bind(self.body)


class PetApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("秧秧 · 桌面同行")
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.configure(bg=KEY)
        self.root.wm_attributes("-topmost", True)
        if sys.platform == "win32":
            self.root.wm_attributes("-transparentcolor", KEY)
        self.root.tk.call("tk", "scaling", 1.333333)
        self.engine = ChatSession()
        self.connections = ConnectionSettings(ROOT / "data" / "connections.json")
        self.events=queue.Queue()
        self.voice=SpeechBridge(lambda event:self.events.put(("voice",event)))
        self.request_id=0;self.network_cancel=threading.Event();self.pending_turn=None
        self.voice_job=None;self.last_audio=None;self.last_spoken_text="";self.closed=False
        self.dialogue_status="DeepSeek 已配置" if self.connections.api_key() else "请先在设置中连接 DeepSeek"
        self.has_connection=bool(self.connections.api_key())
        self.chat_notice=""
        self.voice_status="语音尚未加载" if self.voice.available else "未找到本机语音环境"
        self.pet_size = 200
        self.images = {}
        self.panel = None
        self.dialog = None
        self.current_page = "chat"
        self.topmost = True
        self.animating = True
        self.expression = "idle"
        self.expression_until = 0
        self.next_blink = time.monotonic()+random.uniform(3, 6)
        self.last_touch = time.monotonic()
        self.drag_start = None
        self.dragged = False
        self.bubble_text = "这一程，我在。"
        self.bubble_until = time.monotonic()+9
        self.draft = ""
        self.busy = False
        self.style = ttk.Style(self.root)
        self.style.theme_use("clam")
        self.style.configure("TCombobox", fieldbackground=CARD, background=CARD, foreground=INK, padding=7)
        self.style.configure("Vertical.TScrollbar", background="#d5e0df", troughcolor=PAPER, arrowcolor=MUTED, bordercolor=PAPER)
        self.canvas = tk.Canvas(self.root, bg=KEY, bd=0, highlightthickness=0, cursor="hand2")
        self.canvas.pack(fill="both", expand=True)
        self.load_images()
        self.rebuild_pet()
        width, height = self.pet_size+40, self.pet_height+91
        self.root.geometry(f"{width}x{height}+{self.root.winfo_screenwidth()-width-55}+{self.root.winfo_screenheight()-height-65}")
        self.canvas.bind("<ButtonPress-1>", self.drag_begin)
        self.canvas.bind("<B1-Motion>", self.drag_move)
        self.canvas.bind("<ButtonRelease-1>", self.drag_end)
        self.canvas.bind("<Button-3>", self.context_menu)
        self.root.bind("<Escape>", lambda _: self.hide_panel())
        self.root.bind("<Alt-F4>", lambda _: self.quit())
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.deiconify()
        self.tick()
        self.root.after(120,self.poll_events)

    def status_text(self):
        return self.dialogue_status+"\n"+self.voice_status

    def refresh_status(self):
        if hasattr(self,"chat_status") and self.chat_status.winfo_exists():
            text = "正在想一想……" if self.busy else self.chat_notice
            if self.voice_job:
                text = "正在朗读……" if "朗读" in self.voice_status or "重播" in self.voice_status else "正在准备声音……"
            if not self.has_connection and self.connections.values["online_enabled"]:
                text = "在设置中连接后，就可以聊天了。"
            self.chat_status.configure(text=text)
        if hasattr(self,"settings_status") and self.settings_status.winfo_exists():
            self.settings_status.configure(text=self.status_text())
        if hasattr(self,"send_button") and self.send_button.winfo_exists():
            self.send_button.configure(text="取消" if self.busy else "发送")
        if hasattr(self,"stop_voice_button") and self.stop_voice_button.winfo_exists():
            if self.voice_job:self.stop_voice_button.pack(side="right")
            else:self.stop_voice_button.pack_forget()

    def stop_voice(self):
        self.voice_job=None;self.voice.cancel();winsound.PlaySound(None,0)
        self.voice_status="朗读已停止";self.refresh_status()

    def invalidate_turn(self):
        self.request_id+=1;self.network_cancel.set();self.pending_turn=None;self.busy=False
        self.stop_voice()
        self.last_audio=None;self.last_spoken_text=""
        self.dialogue_status="上下文已更新，可继续交谈"

    def cancel_reply(self):
        self.invalidate_turn();self.dialogue_status="本次回复已取消";self.chat_notice="本次回复已取消";self.refresh_status()
        if self.panel and self.panel.winfo_exists() and self.current_page=="chat":self.render_page("chat")

    def speak(self,text=None):
        manual=text is None
        if manual and self.last_audio and Path(self.last_audio).is_file():
            self.stop_voice()
            with wave.open(self.last_audio,"rb") as audio:duration=audio.getnframes()/audio.getframerate()
            self.voice_job="cached-"+uuid.uuid4().hex;job=self.voice_job
            winsound.PlaySound(self.last_audio,winsound.SND_FILENAME|winsound.SND_ASYNC)
            self.voice_status="正在重播回复";self.refresh_status()
            self.root.after(int(duration*1000)+150,lambda:self.voice_finished(job))
            return
        text=text or self.last_spoken_text
        if not text:raise ValueError("先收到一条回复，再点击朗读。")
        if not manual and not self.connections.values["voice_enabled"]:return
        self.stop_voice()
        self.voice_status="语音准备中 · 首次加载需要等待"
        self.voice_job=self.voice.submit(text,self.connections.values["voice_speed"],self.connections.values["voice_steps"])
        self.refresh_status()

    def warmup_voice(self):
        self.stop_voice();self.voice_status="正在预加载本机语音"
        self.voice_job=self.voice.submit();self.refresh_status()

    def accept_reply(self,turn,text,kind=None):
        if not commit(self.engine,turn,text):return
        self.last_spoken_text=text.strip();self.last_audio=None
        self.dialogue_status="已收到 DeepSeek 回复"
        self.bubble(self.last_spoken_text,10);self.emotion("wave",2)
        if self.panel and self.panel.winfo_exists() and self.current_page=="chat":self.render_page("chat")
        if self.connections.values["voice_enabled"]:
            try:self.speak(self.last_spoken_text)
            except ValueError as error:
                self.voice_status=str(error);self.chat_notice="朗读暂不可用，可在设置中检查。";self.refresh_status()

    def start_reply(self,text):
        if self.busy:return
        self.chat_notice=""
        turn=prepare(self.engine,text)
        if not self.connections.values["online_enabled"]:
            self.chat_notice="在线对话已关闭，请在设置中开启。"
            self.refresh_status()
            return
        key=self.connections.api_key()
        if not key:self.connection_dialog();return
        self.stop_voice();self.request_id+=1;request=self.request_id
        self.network_cancel=threading.Event();cancel=self.network_cancel
        self.pending_turn=turn;self.busy=True;self.dialogue_status="秧秧正在想一想……"
        client=DeepSeekClient(key,self.connections.values["model"])
        self.refresh_status()
        def work():
            try:self.events.put(("reply",request,turn,client.complete_text(turn.messages,cancel),None))
            except InterruptedError:self.events.put(("cancelled",request))
            except DeepSeekError as error:self.events.put(("network_error",request,str(error)))
            except Exception:self.events.put(("network_error",request,"对话服务未能完成，稍后再试吧。"))
        threading.Thread(target=work,daemon=True,name="pet-deepseek").start()
        if self.panel and self.current_page=="chat":self.render_page("chat")

    def poll_events(self):
        if self.closed:return
        while True:
            try:event=self.events.get_nowait()
            except queue.Empty:break
            if event[0]=="voice":
                value=event[1]
                if value.get("id")!=self.voice_job:continue
                if value["kind"]=="status":self.voice_status=value["text"]
                elif value["kind"]=="done":
                    if value.get("path"):
                        self.last_audio=value["path"]
                        try:
                            winsound.PlaySound(self.last_audio,winsound.SND_FILENAME|winsound.SND_ASYNC)
                            self.voice_status=f"正在朗读 · {value['seconds']:.1f} 秒";job=self.voice_job
                            self.root.after(int(value["seconds"]*1000)+150,lambda j=job:self.voice_finished(j))
                        except RuntimeError:
                            self.voice_status="音频已生成，播放失败；可在设置中打开语音缓存。"
                            self.voice_job=None;self.chat_notice="播放失败，可在设置中重播。"
                    else:self.voice_status="本机语音已就绪";self.voice_job=None
                elif value["kind"]=="error":
                    self.voice_status=value["text"];self.voice_job=None;self.chat_notice="朗读暂不可用，可在设置中检查。"
                elif value["kind"]=="cancelled":self.voice_status="本次语音已取消";self.voice_job=None
            elif event[0] in ("reply","network_error","cancelled"):
                if event[1]!=self.request_id:continue
                failed_turn=self.pending_turn
                self.busy=False;self.pending_turn=None
                if event[0]=="reply":
                    _,_,turn,raw,kind=event
                    if turn.revision!=self.engine.revision:continue
                    self.accept_reply(turn,raw)
                elif event[0]=="network_error":
                    self.dialogue_status=event[2];self.chat_notice=event[2];self.bubble("这段话暂时没有送达，稍后再试吧。")
                    if failed_turn and hasattr(self,"entry") and self.entry.winfo_exists() and not self.entry.get():self.entry.insert(0,failed_turn.text)
                    if self.panel and self.current_page=="chat":self.render_page("chat")
                else:self.dialogue_status="本次回复已取消"
            elif event[0]=="connection_test":
                _,request,ok,text=event
                if request!=self.request_id:continue
                self.busy=False;self.dialogue_status=text;self.bubble(text)
                if hasattr(self,"connection_result") and self.connection_result.winfo_exists():self.connection_result.configure(text=text)
                if hasattr(self,"test_connection_button") and self.test_connection_button.winfo_exists():self.test_connection_button.configure(state="normal")
            self.refresh_status()
        self.root.after(120,self.poll_events)

    def voice_finished(self,job):
        if self.closed or job!=self.voice_job:return
        self.voice_job=None;self.voice_status="本次朗读完成";self.refresh_status()

    def load_images(self):
        """Tk alone suffices; Pillow enables high quality generated sprite scaling."""
        try:
            from PIL import Image, ImageTk
            for name in ("idle", "blink", "wave", "sleep", "surprise"):
                path = ASSETS / f"yangyang_{name}.png"
                if not path.exists():
                    path = ASSETS / "yangyang_idle.png"
                if path.exists():
                    im = Image.open(path).convert("RGBA")
                    im.thumbnail((self.pet_size, round(self.pet_size*1.12)), Image.Resampling.LANCZOS)
                    # Win32 color-key windows do not support partial image alpha;
                    # use a crisp coverage mask so edges do not blend with magenta.
                    if sys.platform=="win32":im.putalpha(im.getchannel("A").point(lambda a:255 if a>=128 else 0))
                    self.images[name] = ImageTk.PhotoImage(im, master=self.root)
                else:
                    raise FileNotFoundError("缺少宠物基础图片，请保持 assets 文件夹完整。")
        except ImportError:
            # Standard Tk scaling preserves the same artwork without extra packages.
            for name in ("idle", "blink", "wave", "sleep", "surprise"):
                path = ASSETS / f"yangyang_{name}.png"
                if not path.exists():path = ASSETS / "yangyang_idle.png"
                original = tk.PhotoImage(file=str(path))
                scale = max(1, math.ceil(max(original.width()/self.pet_size, original.height()/(self.pet_size*1.12))))
                self.images[name] = original.subsample(scale,scale)
        self.pet_height = max(i.height() for i in self.images.values())

    def rounded(self, canvas, x1, y1, x2, y2, radius, **kw):
        return canvas.create_polygon(x1+radius,y1,x2-radius,y1,x2,y1,x2,y1+radius,x2,y2-radius,x2,y2,x2-radius,y2,x1+radius,y2,x1,y2,x1,y2-radius,x1,y1+radius,x1,y1, smooth=True, splinesteps=20, **kw)

    def rebuild_pet(self):
        c = self.canvas; c.delete("all"); w=self.pet_size+40; h=self.pet_height+91
        self.root.geometry(f"{w}x{h}")
        self.bubble_shape = self.rounded(c, 12, 7, w-12, 46, 14, fill="#fffef7", outline="#cbdadd", width=1, tags="bubble")
        c.create_polygon(w/2-7,45,w/2,52,w/2+7,45,fill="#fffef7",outline="", tags="bubble")
        self.bubble_label = c.create_text(w/2,27,text=self.bubble_text,font=(FONT,9),fill="#557483",width=w-45,tags="bubble")
        self.pet_item = c.create_image(w/2,58,anchor="n",image=self.images["idle"],tags="pet")
        self.rounded(c,w/2-75,h-27,w/2+75,h-3,10,fill="#f4f8f4",outline="#bdced1")
        c.create_text(w/2,h-15,text="秧秧  ·  点击说说话",font=(FONT,8),fill="#526e77")

    def tick(self):
        now=time.monotonic()
        if self.animating:
            if now < self.expression_until:
                name=self.expression
            elif now-self.last_touch>90:
                name="sleep"
            elif self.next_blink <= now < self.next_blink+.16:
                name="blink"
            else:
                name="idle"
                if now >= self.next_blink+.16:
                    self.next_blink=now+random.uniform(3.3,6.5)
            bob=math.sin(now*2.1)*2
        else:
            name="idle";bob=0
        self.canvas.itemconfigure(self.pet_item,image=self.images[name])
        self.canvas.coords(self.pet_item,(self.pet_size+40)/2+ (math.sin(now*7)*1.5 if name=="wave" else 0),58+bob)
        self.canvas.itemconfigure("bubble",state="normal" if now<self.bubble_until else "hidden")
        self.root.after(45,self.tick)

    def bubble(self,text,seconds=9):
        self.bubble_text = text if len(text)<=27 else text[:26]+"…"
        self.bubble_until=time.monotonic()+seconds
        self.canvas.itemconfigure(self.bubble_label,text=self.bubble_text)

    def emotion(self,name="wave",duration=1.7):
        self.last_touch=time.monotonic();self.expression=name;self.expression_until=self.last_touch+duration

    def drag_begin(self,e):
        self.drag_start=(e.x_root,e.y_root,self.root.winfo_x(),self.root.winfo_y());self.dragged=False;self.last_touch=time.monotonic()

    def drag_move(self,e):
        if not self.drag_start:return
        sx,sy,x,y=self.drag_start;dx=e.x_root-sx;dy=e.y_root-sy
        if abs(dx)+abs(dy)>5:self.dragged=True
        if self.dragged:
            nx=max(0,min(self.root.winfo_screenwidth()-self.root.winfo_width(),x+dx))
            ny=max(0,min(self.root.winfo_screenheight()-self.root.winfo_height()-35,y+dy))
            self.root.geometry(f"+{nx}+{ny}")

    def drag_end(self,e):
        if not self.dragged:
            self.emotion();self.bubble("我在，想聊些什么？")
            if self.panel and self.panel.winfo_exists() and self.panel.state()!="withdrawn":self.hide_panel()
            else:self.open_panel("chat")
        self.drag_start=None

    def context_menu(self,e):
        self.last_touch=time.monotonic()
        menu=tk.Menu(self.root,tearoff=False,font=(FONT,10),bg=CARD,fg=INK,activebackground="#e4eff2",bd=1)
        menu.add_command(label="聊天",command=lambda:self.open_panel("chat"))
        menu.add_command(label="设置",command=lambda:self.open_panel("settings"))
        menu.add_separator()
        menu.add_command(label="退出",command=self.quit)
        try:menu.tk_popup(e.x_root,e.y_root)
        finally:menu.grab_release()

    def resize_pet(self,size):
        self.pet_size=size;self.load_images();self.rebuild_pet()
        self.root.update_idletasks()
        x=min(self.root.winfo_x(),self.root.winfo_screenwidth()-self.root.winfo_width())
        y=min(self.root.winfo_y(),self.root.winfo_screenheight()-self.root.winfo_height()-40)
        self.root.geometry(f"+{max(0,x)}+{max(0,y)}")

    def toggle_topmost(self):
        self.topmost=not self.topmost;self.root.wm_attributes("-topmost",self.topmost)
        if self.panel:self.panel.wm_attributes("-topmost",self.topmost)

    def toggle_animation(self):self.animating=not self.animating

    def button(self,parent,text,command,primary=False,small=False):
        return tk.Button(parent,text=text,command=lambda:self.safe(command),bg=TEAL if primary else "#edf1ef",fg="#ffffff" if primary else "#536d73",activebackground="#dce8e8",activeforeground=INK,font=(FONT,8 if small else 9),relief="flat",bd=0,padx=12,pady=7,cursor="hand2",highlightthickness=0)

    def label(self,parent,text,size=10,color=INK,**kw):
        return tk.Label(parent,text=text,font=(FONT,size),bg=parent.cget("bg"),fg=color,anchor="w",justify="left",**kw)

    def safe(self,fn):
        try:return fn()
        except (ValueError,OSError) as e:
            parent=self.dialog if self.dialog and self.dialog.winfo_exists() else self.panel or self.root
            messagebox.showinfo("小秧秧",str(e),parent=parent)

    def move_bind(self,widget,window):
        def start(e):window._move=(e.x_root,e.y_root,window.winfo_x(),window.winfo_y())
        def move(e):
            if not hasattr(window,"_move"):return
            sx,sy,x,y=window._move;nx=max(0,min(window.winfo_screenwidth()-window.winfo_width(),x+e.x_root-sx));ny=max(0,min(window.winfo_screenheight()-window.winfo_height()-35,y+e.y_root-sy));window.geometry(f"+{nx}+{ny}")
        widget.bind("<ButtonPress-1>",start);widget.bind("<B1-Motion>",move)

    def open_panel(self,page="chat"):
        self.last_touch=time.monotonic()
        if self.panel is None or not self.panel.winfo_exists():
            self.panel=tk.Toplevel(self.root)
            self.panel.title("秧秧")
            self.panel.overrideredirect(True)
            self.panel.configure(bg=LINE)
            self.panel.attributes("-topmost",self.topmost)
            self.panel.bind("<Escape>",lambda _:self.hide_panel())
            self.panel.bind("<Alt-F4>",lambda _:self.hide_panel())
            border=tk.Frame(self.panel,bg=PAPER)
            border.pack(fill="both",expand=True,padx=1,pady=1)
            header=tk.Frame(border,bg=PAPER,height=52)
            header.pack(fill="x")
            header.pack_propagate(False)
            self.panel_title=self.label(header,"秧秧",12,TEAL)
            self.panel_title.pack(side="left",padx=17)
            self.move_bind(header,self.panel)
            self.move_bind(self.panel_title,self.panel)
            close=tk.Button(header,text="×",command=self.hide_panel,bg=PAPER,fg=MUTED,font=(FONT,17),relief="flat",bd=0,cursor="hand2")
            close.pack(side="right",padx=(3,13))
            self.page_button=self.button(header,"设置",lambda:self.render_page("chat" if self.current_page=="settings" else "settings"),small=True)
            self.page_button.pack(side="right")
            tk.Frame(border,bg=LINE,height=1).pack(fill="x")
            self.content=tk.Frame(border,bg=PAPER)
            self.content.pack(fill="both",expand=True,padx=16,pady=12)
        sw,sh=self.root.winfo_screenwidth(),self.root.winfo_screenheight()
        pw,ph=400,min(560,sh-75)
        x=self.root.winfo_x()-pw-12
        if x<8:x=min(sw-pw-8,self.root.winfo_x()+self.root.winfo_width()+10)
        y=max(8,min(sh-ph-45,self.root.winfo_y()+self.root.winfo_height()-ph))
        self.panel.geometry(f"{pw}x{ph}+{max(8,x)}+{y}")
        self.panel.deiconify()
        self.panel.lift()
        self.render_page(page)

    def hide_panel(self):
        if self.panel and self.panel.winfo_exists():
            if hasattr(self,"entry") and self.entry.winfo_exists():self.draft=self.entry.get()
            self.panel.withdraw()

    def render_page(self,page):
        page="settings" if page=="settings" else "chat"
        if hasattr(self,"entry") and self.entry.winfo_exists():self.draft=self.entry.get()
        self.current_page=page
        for child in self.content.winfo_children():child.destroy()
        self.panel_title.configure(text="设置" if page=="settings" else "秧秧")
        self.page_button.configure(text="返回聊天" if page=="settings" else "设置")
        if page=="settings":self.render_settings()
        else:self.render_chat()

    def render_chat(self):
        footer=tk.Frame(self.content,bg=PAPER)
        footer.pack(side="bottom",fill="x")
        status_row=tk.Frame(footer,bg=PAPER)
        status_row.pack(fill="x",pady=(0,5))
        self.chat_status=self.label(status_row,"",8,MUTED,wraplength=255)
        self.chat_status.pack(side="left")
        self.stop_voice_button=self.button(status_row,"停止朗读",self.stop_voice,small=True)
        composer=tk.Frame(footer,bg=CARD,highlightbackground=LINE,highlightthickness=1)
        composer.pack(fill="x")
        self.entry=tk.Entry(composer,font=(FONT,10),bg=CARD,fg=INK,relief="flat",bd=0)
        self.entry.pack(side="left",fill="x",expand=True,padx=10,pady=12)
        self.entry.insert(0,self.draft)
        self.entry.bind("<Return>",lambda _:self.safe(self.send))
        self.send_button=self.button(composer,"发送",lambda:self.cancel_reply() if self.busy else self.send(),primary=True)
        self.send_button.pack(side="right",padx=4,pady=4)
        transcript=tk.Frame(self.content,bg=PAPER)
        transcript.pack(fill="both",expand=True,pady=(0,8))
        scrollbar=ttk.Scrollbar(transcript,orient="vertical")
        self.chat=tk.Text(transcript,wrap="word",bg=PAPER,fg=INK,relief="flat",bd=0,font=(FONT,10),spacing1=5,spacing3=8,padx=2,cursor="arrow",height=5,yscrollcommand=scrollbar.set)
        scrollbar.configure(command=self.chat.yview)
        scrollbar.pack(side="right",fill="y")
        self.chat.pack(side="left",fill="both",expand=True)
        for tag,config in {"name":{"foreground":TEAL,"font":(FONT,9,"bold")},"body":{"foreground":INK,"lmargin1":4,"lmargin2":4,"spacing3":17},"user":{"foreground":"#647d82","justify":"right","spacing3":17},"meta":{"foreground":MUTED,"font":(FONT,8),"spacing3":10}}.items():
            self.chat.tag_configure(tag,**config)
        if not self.engine.history:
            self.chat.insert("end","秧秧\n","name")
            self.chat.insert("end","我在，想聊些什么？\n","body")
        for item in self.engine.history:
            if item["role"]=="user":self.chat.insert("end",item["text"]+"\n","user")
            else:
                self.chat.insert("end","秧秧\n","name")
                self.chat.insert("end",item["text"]+"\n","body")
        if self.pending_turn:
            self.chat.insert("end",self.pending_turn.text+"\n","user")
            self.chat.insert("end","正在想一想……\n","meta")
        self.chat.configure(state="disabled")
        self.chat.see("end")
        self.refresh_status()
        self.root.after(80,lambda entry=self.entry:entry.focus_set() if entry.winfo_exists() else None)

    def send(self):
        if self.busy:return
        text=self.entry.get().strip()
        if not text:return
        prepare(self.engine,text)
        if not self.connections.values["online_enabled"]:
            self.chat_notice="在线对话已关闭，请在设置中开启。";self.refresh_status();return
        if not self.connections.api_key():self.connection_dialog();return
        self.draft="";self.entry.delete(0,"end")
        self.start_reply(text)

    def reset_chat(self):
        if messagebox.askyesno("新对话","清空当前聊天，开始一段新对话？",parent=self.panel):
            self.invalidate_turn()
            self.engine.reset_chat()
            self.draft=""
            if hasattr(self,"entry") and self.entry.winfo_exists():self.entry.delete(0,"end")
            self.render_page("chat")

    def heading(self,parent,title,sub=None):
        self.label(parent,title,12,TEAL).pack(anchor="w",pady=(2,8))
        if sub:self.label(parent,sub,8,MUTED,wraplength=320).pack(anchor="w",pady=(0,10))

    def render_settings(self):
        pane=ScrollPane(self.content)
        pane.pack(fill="both",expand=True)
        p=pane.body
        self.heading(p,"对话连接")
        self.label(p,"API Key · 留空保留当前连接",8,MUTED).pack(anchor="w")
        self.api_key_entry=tk.Entry(p,show="•",font=(FONT,10),bg=CARD,fg=INK,relief="solid",bd=1)
        self.api_key_entry.pack(fill="x",ipady=6,pady=(5,6),padx=(0,8))
        self.remember_key_var=tk.BooleanVar(value=bool(self.connections.encrypted_key))
        tk.Checkbutton(p,text="加密保存密钥",variable=self.remember_key_var,bg=PAPER,fg=MUTED,activebackground=PAPER,selectcolor=PAPER,font=(FONT,9),highlightthickness=0).pack(anchor="w")
        row=tk.Frame(p,bg=PAPER)
        row.pack(fill="x",pady=(6,0),padx=(0,8))
        self.model_var=tk.StringVar(value=self.connections.values["model"])
        ttk.Combobox(row,textvariable=self.model_var,values=MODELS,state="readonly",font=(FONT,9),width=17).pack(side="left",fill="x",expand=True,padx=(0,6))
        self.button(row,"保存",self.save_connection,small=True).pack(side="right")
        self.test_connection_button=self.button(row,"测试",self.test_connection,small=True)
        self.test_connection_button.pack(side="right",padx=(0,5))
        self.connection_result=self.label(p,self.connection_notice(),8,MUTED,wraplength=320)
        self.connection_result.pack(anchor="w",pady=(5,12))
        self.heading(p,"声音")
        self.voice_var=tk.BooleanVar(value=self.connections.values["voice_enabled"])
        tk.Checkbutton(p,text="自动朗读回复",variable=self.voice_var,command=lambda:self.safe(self.toggle_voice),bg=PAPER,fg=INK,activebackground=PAPER,selectcolor=PAPER,font=(FONT,9),highlightthickness=0).pack(anchor="w")
        row=tk.Frame(p,bg=PAPER)
        row.pack(fill="x",padx=(0,8))
        self.label(row,"语速",9,MUTED).pack(side="left",padx=(0,10))
        self.voice_speed=tk.DoubleVar(value=self.connections.values["voice_speed"])
        tk.Scale(row,from_=.7,to=1.3,resolution=.05,variable=self.voice_speed,orient="horizontal",bg=PAPER,highlightthickness=0,command=self.set_voice_speed).pack(side="left",fill="x",expand=True)
        self.heading(p,"桌宠")
        row=tk.Frame(p,bg=PAPER)
        row.pack(fill="x",pady=(0,5))
        self.label(row,"大小",9,MUTED).pack(side="left",padx=(0,10))
        self.size_var=tk.StringVar(value={160:"小",200:"中",240:"大"}[self.pet_size])
        size=ttk.Combobox(row,textvariable=self.size_var,values=["小","中","大"],state="readonly",width=5,font=(FONT,9))
        size.pack(side="left")
        size.bind("<<ComboboxSelected>>",lambda _:self.resize_pet({"小":160,"中":200,"大":240}[self.size_var.get()]))
        self.topmost_var=tk.BooleanVar(value=self.topmost)
        tk.Checkbutton(row,text="置顶",variable=self.topmost_var,command=self.toggle_topmost,bg=PAPER,fg=INK,activebackground=PAPER,selectcolor=PAPER,font=(FONT,9),highlightthickness=0).pack(side="left",padx=(10,0))
        self.animation_var=tk.BooleanVar(value=self.animating)
        tk.Checkbutton(row,text="动画",variable=self.animation_var,command=self.toggle_animation,bg=PAPER,fg=INK,activebackground=PAPER,selectcolor=PAPER,font=(FONT,9),highlightthickness=0).pack(side="left")
        more=tk.Frame(p,bg=PAPER)
        self.more_options=more
        def toggle_more():
            if more.winfo_manager():
                more.pack_forget()
                self.more_button.configure(text="更多设置 ▸")
            else:
                more.pack(fill="x",pady=(6,0))
                self.more_button.configure(text="更多设置 ▾")
                pane.bind_children()
            pane.canvas.update_idletasks()
            pane.canvas.configure(scrollregion=pane.canvas.bbox("all"))
        self.more_button=self.button(p,"更多设置 ▸",toggle_more,small=True)
        self.more_button.pack(anchor="w",pady=(8,0))
        self.online_var=tk.BooleanVar(value=self.connections.values["online_enabled"])
        tk.Checkbutton(more,text="使用在线对话",variable=self.online_var,command=lambda:self.safe(self.toggle_online),bg=PAPER,fg=INK,activebackground=PAPER,selectcolor=PAPER,font=(FONT,9),highlightthickness=0).pack(anchor="w")
        self.label(more,"朗读质量",9,MUTED).pack(anchor="w",pady=(8,5))
        self.voice_steps=tk.StringVar(value=str(self.connections.values["voice_steps"]))
        steps=ttk.Combobox(more,textvariable=self.voice_steps,values=["8","16","32"],width=7,state="readonly",font=(FONT,9))
        steps.pack(anchor="w")
        steps.bind("<<ComboboxSelected>>",lambda _:self.set_voice_steps())
        row=tk.Frame(more,bg=PAPER)
        row.pack(fill="x",pady=8)
        self.button(row,"预加载声音",self.warmup_voice,small=True).pack(side="left",padx=(0,5))
        self.button(row,"重播回复",self.speak,small=True).pack(side="left")
        self.label(more,"聊天仅保留在本次运行中。在线对话会发送当前消息与最近六轮对话；声音在本机生成。",8,MUTED,wraplength=320).pack(anchor="w",pady=(5,10))
        row=tk.Frame(more,bg=PAPER)
        row.pack(fill="x",pady=(0,8))
        self.button(row,"新对话",self.reset_chat,small=True).pack(side="left",padx=(0,5))
        self.button(more,"清除保存的密钥",self.forget_api_key,small=True).pack(anchor="w",pady=(0,8))
        self.button(more,"打开语音缓存",self.open_speech_cache,small=True).pack(anchor="w",pady=(0,8))
        self.settings_status=self.label(more,self.status_text(),8,MUTED,wraplength=320)
        self.settings_status.pack(anchor="w",pady=(0,10))
        self.label(more,"当前仅验证对话与语音，剧情与长期记忆未接入。",8,MUTED,wraplength=320).pack(anchor="w",pady=(0,10))
        self.button(more,"退出桌宠",self.quit,small=True).pack(anchor="w",pady=(0,8))
        pane.bind_children()

    def connection_notice(self):
        if self.connections.load_error:return self.connections.load_error
        return "已配置 · "+self.connections.values["model"] if self.connections.api_key() else "填写 DeepSeek 密钥后保存，即可开始聊天。"

    def apply_connection(self):
        new=self.api_key_entry.get().strip()
        if new:
            self.connections.set_key(new,self.remember_key_var.get())
            self.api_key_entry.delete(0,"end")
        elif self.connections.encrypted_key and not self.remember_key_var.get():
            current=self.connections.api_key()
            if current:self.connections.set_key(current,False)
            else:self.connections.forget_key()
        self.connections.values["model"]=self.model_var.get()
        self.connections.values["online_enabled"]=True
        self.connections.save()
        self.online_var.set(True)
        self.has_connection=bool(self.connections.api_key())

    def save_connection(self):
        self.apply_connection()
        self.invalidate_turn()
        self.dialogue_status="DeepSeek 已配置" if self.connections.api_key() else "请先在设置中连接 DeepSeek"
        self.connection_result.configure(text="已保存。" if self.connections.api_key() else "请填写 API Key。")
        self.test_connection_button.configure(state="normal")
        self.refresh_status()

    def test_connection(self):
        self.apply_connection()
        token=self.connections.api_key()
        if not token:raise ValueError("请先填写 API Key。")
        self.invalidate_turn()
        self.request_id+=1
        request=self.request_id
        self.busy=True
        self.connection_result.configure(text="正在测试连接……")
        self.test_connection_button.configure(state="disabled")
        client=DeepSeekClient(token,self.connections.values["model"])
        def work():
            try:
                client.test_connection()
                event=("connection_test",request,True,"连接成功 · "+client.model)
            except DeepSeekError as error:event=("connection_test",request,False,str(error))
            except Exception:event=("connection_test",request,False,"连接测试未完成，请检查网络。")
            self.events.put(event)
        threading.Thread(target=work,daemon=True,name="deepseek-test").start()

    def toggle_online(self):
        self.invalidate_turn();self.connections.values["online_enabled"]=self.online_var.get();self.connections.save()
        self.dialogue_status="DeepSeek 对话已开启" if self.online_var.get() else "在线对话已关闭"
        self.refresh_status()

    def toggle_voice(self):
        self.connections.values["voice_enabled"]=self.voice_var.get();self.connections.save()
        if not self.voice_var.get():self.stop_voice()

    def set_voice_speed(self,value):
        self.connections.values["voice_speed"]=round(float(value),2);self.connections.save()

    def set_voice_steps(self):
        self.connections.values["voice_steps"]=int(self.voice_steps.get());self.connections.save()

    def open_speech_cache(self):
        SPEECH_CACHE.mkdir(parents=True,exist_ok=True);os.startfile(SPEECH_CACHE)

    def connection_dialog(self):
        self.open_panel("settings")
        self.api_key_entry.focus_set()

    def forget_api_key(self):
        parent=self.dialog if self.dialog and self.dialog.winfo_exists() else self.panel
        if not messagebox.askyesno("清除 API Key","清除本机加密保存与当前会话输入的密钥？环境变量不会改动。",parent=parent):return
        self.invalidate_turn();self.connections.forget_key();self.dialogue_status="密钥来源："+self.connections.key_source()
        self.has_connection=bool(self.connections.api_key());self.remember_key_var.set(False)
        if hasattr(self,"connection_result") and self.connection_result.winfo_exists():self.connection_result.configure(text=self.dialogue_status)


    def quit(self):
        self.closed=True;self.network_cancel.set();self.voice.close();winsound.PlaySound(None,0)
        self.root.destroy()

    def run(self):self.root.mainloop()


if __name__ == "__main__":
    if sys.platform=="win32" and "--ui-smoke" not in sys.argv:
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR]
        kernel.CreateMutexW.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        identity=hashlib.sha256(str(ROOT).lower().encode("utf-8")).hexdigest()[:16]
        instance_mutex=kernel.CreateMutexW(None,False,"Local\\EchoCompanion-"+identity)
        if instance_mutex and ctypes.get_last_error()==183:
            kernel.CloseHandle(instance_mutex)
            ctypes.windll.user32.MessageBoxW(None,"小秧秧已经在运行，点击桌面上的小秧秧即可打开对话。","桌面同行",0x40)
            raise SystemExit(0)
        if instance_mutex:atexit.register(lambda:kernel.CloseHandle(instance_mutex))
    if sys.platform == "win32":
        try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError,OSError):pass
    try:
        app = PetApp()
        if "--inspect" in sys.argv:
            # A normal native title bar lets desktop inspection tools target the panel.
            # Ordinary launches keep the compact, undecorated companion bubble.
            app.open_panel("chat")
            app.panel.overrideredirect(False)
        if "--configure" in sys.argv:
            app.open_panel("settings")
            app.panel.overrideredirect(False)
        if "--ui-smoke" in sys.argv:
            # Smoke checks use temporary settings and never call a real model.
            import tempfile
            smoke_storage = tempfile.TemporaryDirectory(prefix="pet-ui-check-",dir=ROOT)
            app.engine = ChatSession()
            app.connections=ConnectionSettings(Path(smoke_storage.name)/"connections.json")
            app.connections.values["voice_enabled"]=False
            app.has_connection=False
            app.open_panel("chat")
            app.entry.insert(0,"尚未发送的草稿")
            app.page_button.invoke();app.root.update()
            assert app.current_page=="settings" and app.dialog is None
            assert not app.more_options.winfo_manager()
            app.more_button.invoke();app.root.update()
            app.more_button.invoke();app.root.update()
            app.page_button.invoke();app.root.update()
            assert app.entry.get()=="尚未发送的草稿"
            app.send();app.root.update()
            assert app.current_page=="settings" and not app.engine.history
            app.page_button.invoke();app.root.update()
            assert app.entry.get()=="尚未发送的草稿"
            app.connections.values["online_enabled"]=False
            app.send();app.root.update()
            assert not app.engine.history and app.entry.get()=="尚未发送的草稿"
            app.entry.delete(0,"end");app.draft=""
            turn=prepare(app.engine,"她是个好女孩")
            app.accept_reply(turn,"是呀，你一定看见了她身上值得珍惜的地方。")
            app.root.update()
            assert len(app.engine.history)==2 and not app.entry.get()
            app.pending_turn=prepare(app.engine,"取消这次请求")
            app.busy=True
            app.render_page("chat");app.root.update()
            app.send_button.invoke();app.root.update()
            assert not app.busy and app.pending_turn is None
            app.voice_job="ui-smoke-audio"
            app.refresh_status();app.root.update()
            assert app.stop_voice_button.winfo_manager()=="pack"
            app.voice_finished("ui-smoke-audio");app.root.update()
            assert not app.stop_voice_button.winfo_manager()
            for size in (160,240,200):app.resize_pet(size);app.root.update()
            app.quit()
            smoke_storage.cleanup()
            print("UI smoke passed: two pages, draft preservation, missing-key setup, paused connection, plain-text reply, cancel, voice completion, collapsed options, three pet sizes.")
        else:
            app.run()
    except Exception as exc:
        import traceback
        if "--ui-smoke" in sys.argv:raise
        (ROOT / "startup-error.log").write_text(traceback.format_exc(),encoding="utf-8")
        if sys.platform=="win32":ctypes.windll.user32.MessageBoxW(None,f"小秧秧暂时没能启动：{exc}\n\n详细信息已保存到 startup-error.log。","启动提示",0x10)
        else:raise
