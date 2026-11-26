"""Native OCR window selection, region framing and capture controls."""
import json
import re
import tkinter as tk
from tkinter import ttk

from ocr_capture import WindowsCapture


def select_region(app, hwnd, on_selected):
    capture=WindowsCapture()
    x,y,width,height=capture.bounds(hwnd)
    overlay=tk.Toplevel(app.root)
    overlay.overrideredirect(True)
    overlay.geometry(f"{width}x{height}{x:+d}{y:+d}")
    overlay.attributes("-topmost",True)
    overlay.attributes("-alpha",.4)
    canvas=tk.Canvas(overlay,bg="black",highlightthickness=0,cursor="crosshair")
    canvas.pack(fill="both",expand=True)
    canvas.create_text(width//2,30,text="拖动框选字幕区域；释放保存，Esc 取消",fill="white",font=("Microsoft YaHei UI",15))
    start=[];rect=[]
    def close(value=None):
        overlay.destroy();on_selected(value)
    def begin(event):
        start[:]=[event.x,event.y]
        if rect:canvas.delete(rect.pop())
        rect.append(canvas.create_rectangle(event.x,event.y,event.x,event.y,outline="#8de8f2",width=3))
    def move(event):
        if start:canvas.coords(rect[0],start[0],start[1],event.x,event.y)
    def finish(event):
        if not start:return
        left,right=sorted([start[0],max(0,min(width,event.x))])
        top,bottom=sorted([start[1],max(0,min(height,event.y))])
        if right-left<20 or bottom-top<15:return
        close((left/width,top/height,right/width,bottom/height))
    canvas.bind("<ButtonPress-1>",begin)
    canvas.bind("<B1-Motion>",move)
    canvas.bind("<ButtonRelease-1>",finish)
    overlay.bind("<Escape>",lambda _:close())
    overlay.protocol("WM_DELETE_WINDOW",close)
    overlay.focus_force()


def open_ocr_window(app):
    capture=WindowsCapture()
    settings_path=app.data_dir/"ocr-settings.json"
    saved={}
    try:
        if settings_path.exists():saved=json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError,ValueError):pass
    if not isinstance(saved,dict):saved={}
    player_path=app.data_dir/'ocr-player.json';player_settings={}
    try:player_settings=json.loads(player_path.read_text(encoding='utf-8'))
    except (OSError,ValueError):pass
    if not isinstance(player_settings,dict):player_settings={}
    win=tk.Toplevel(app.root)
    win.title("字幕采集 · 本机 OCR")
    win.geometry("660x525")
    win.attributes("-topmost",app.topmost)
    body=ttk.Frame(win,padding=14);body.pack(fill="both",expand=True)
    ttk.Label(body,text="选择游戏窗口并框选字幕；切到其他窗口时会等待，不采集其他窗口。",wraplength=570).pack(anchor="w")
    ttk.Label(body,text="关闭此窗口后采集仍会继续；可重新打开本窗口暂停或停止。",wraplength=570).pack(anchor="w")
    row=ttk.Frame(body);row.pack(fill="x",pady=10)
    window_var=tk.StringVar();choices={}
    picker=ttk.Combobox(row,textvariable=window_var,state="readonly")
    picker.pack(side="left",fill="x",expand=True)
    roi=[saved.get("roi",[.1,.68,.9,.96])]
    roi_label=tk.StringVar()
    def show_roi():
        roi_label.set("字幕区域（窗口比例）："+" / ".join(f"{float(v):.2f}" for v in roi[0]))
    try:
        roi[0]=[float(v) for v in roi[0]]
        if len(roi[0])!=4 or not (0<=roi[0][0]<roi[0][2]<=1 and 0<=roi[0][1]<roi[0][3]<=1):raise ValueError()
        show_roi()
    except (ValueError,TypeError):roi[0]=[.1,.68,.9,.96];show_roi()
    def refresh_windows():
        current=window_var.get()
        choices.clear()
        for item in capture.windows():choices[f"{item['title']}  [{item['hwnd']}]"]=item
        picker.configure(values=list(choices))
        if current in choices:window_var.set(current)
        else:
            matching=next((k for k,v in choices.items() if v["title"]==saved.get("title")),"")
            window_var.set(matching)
    ttk.Button(row,text="刷新窗口",command=lambda:app.safe(refresh_windows)).pack(side="left",padx=(7,0))
    refresh_windows()
    ttk.Label(body,textvariable=roi_label).pack(anchor="w",pady=(0,5))
    def pick_region():
        item=choices.get(window_var.get())
        if not item:raise ValueError("请先选择游戏窗口。")
        app.ocr.pause()
        win.withdraw()
        def picked(value):
            if value is not None:roi[0]=value;show_roi()
            if win.winfo_exists():win.deiconify()
        # A cancelled overlay still returns the control window.
        select_region(app,item["hwnd"],picked)
    ttk.Button(body,text="框选字幕区域",command=lambda:app.safe(pick_region)).pack(anchor="w")
    row=ttk.Frame(body);row.pack(fill="x",pady=10)
    ttk.Label(row,text="检查间隔（秒）").pack(side="left")
    interval=tk.StringVar(value=str(saved.get("interval",.75)))
    ttk.Combobox(row,textvariable=interval,values=["0.5","0.75","1.0","1.5"],width=7,state="readonly").pack(side="left",padx=8)
    ttk.Label(row,text='识别模式').pack(side='left',padx=(8,0))
    preprocessing=tk.StringVar(value='原始画面' if saved.get('preprocessing')=='none' else '游戏亮色字幕增强')
    ttk.Combobox(row,textvariable=preprocessing,values=['游戏亮色字幕增强','原始画面'],width=17,state='readonly').pack(side='left',padx=8)
    player_row=ttk.Frame(body);player_row.pack(fill='x',pady=4)
    ttk.Label(player_row,text='游戏昵称').pack(side='left')
    player_name=tk.StringVar(value=player_settings.get('player_name','') if isinstance(player_settings.get('player_name',''),str) else '')
    ttk.Entry(player_row,textvariable=player_name,width=12).pack(side='left',padx=6)
    ttk.Label(player_row,text='误识别别名（逗号分隔）').pack(side='left')
    aliases=player_settings.get('aliases',[])
    aliases=aliases if isinstance(aliases,list) and all(isinstance(value,str) for value in aliases) else []
    player_aliases=tk.StringVar(value=','.join(aliases));ttk.Entry(player_row,textvariable=player_aliases).pack(side='left',fill='x',expand=True)
    status=tk.StringVar(value=app.ocr_status)
    ttk.Label(body,textvariable=status,wraplength=570).pack(anchor="w",pady=5)
    latest=tk.Text(body,height=4,wrap="word",font=("Microsoft YaHei UI",10))
    latest.pack(fill="both",expand=True,pady=5)
    row=ttk.Frame(body);row.pack(fill="x",pady=5)
    def start():
        item=choices.get(window_var.get())
        if not item:raise ValueError("请先选择游戏窗口。")
        seconds=float(interval.get())
        names={"秧秧","漂泊者","白芷","炽霞","秋水","安可","维里奈"}
        names.update(c for m in app.story.all_materials() for c in m["characters"])
        preset='none' if preprocessing.get()=='原始画面' else 'game_subtitles'
        nickname=player_name.get().strip();aliases=[value.strip() for value in re.split('[,，、]',player_aliases.get()) if value.strip()]
        app.ocr.start(item["hwnd"],roi[0],seconds,names,preset,nickname,aliases)
        app.ocr_status="等待所选游戏窗口回到前台"
        settings_path.parent.mkdir(parents=True,exist_ok=True)
        temp=settings_path.with_suffix(".tmp")
        temp.write_text(json.dumps({"title":item["title"],"roi":roi[0],"interval":seconds,'preprocessing':preset},ensure_ascii=False,indent=2),encoding="utf-8")
        temp.replace(settings_path)
        player_temp=player_path.with_suffix('.tmp')
        player_temp.write_text(json.dumps({'player_name':nickname,'aliases':aliases},ensure_ascii=False,indent=2),encoding='utf-8')
        player_temp.replace(player_path)
    def pause():
        app.ocr.pause();app.ocr_status="已暂停采集"
    def resume():
        if not app.ocr.running:raise ValueError("先开始采集，再继续。")
        app.ocr.resume();app.ocr_status="正在继续采集"
    def stop():
        app.ocr.stop();app.ocr_status="字幕采集已停止"
    for name,action in (("开始",start),("暂停",pause),("继续",resume),("停止",stop)):
        ttk.Button(row,text=name,command=lambda fn=action:app.safe(fn),
                   style="Primary.TButton" if name=="开始" else "TButton").pack(side="left",padx=(0,6))
    def clear():
        app.ocr.invalidate_context();app.story.clear_subtitles();app.ocr_last="";app.ocr_status="字幕缓存已清空"
        app.invalidate_turn();app.engine.reset_chat()
    ttk.Button(row,text="清空字幕",command=clear).pack(side="right")
    def correct():
        items=app.story.recent_subtitles(limit=1)
        if not items:raise ValueError("暂无可纠正的近期字幕。")
        item=items[-1];app.ocr.pause();app.ocr_status="已暂停，纠正后可点击继续"
        edit=tk.Toplevel(win);edit.title("纠正最近字幕");edit.geometry("540x270");edit.transient(win);edit.grab_set()
        frame=ttk.Frame(edit,padding=12);frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="保留原始识别文本，只修改用于检索的字幕；采集已暂停。").pack(anchor="w")
        speaker=tk.StringVar(value=item['speaker']);ttk.Entry(frame,textvariable=speaker).pack(fill="x",pady=8)
        text=tk.Text(frame,height=5,wrap="word");text.insert('1.0',item['text']);text.pack(fill="both",expand=True)
        def save():
            app.story.correct_latest_subtitle(text.get('1.0','end').strip(),speaker.get(),item['raw'])
            app.invalidate_turn();app.engine.reset_chat()
            app.ocr_last=(speaker.get()+'：' if speaker.get() else '')+text.get('1.0','end').strip()
            app.ocr_status="字幕已纠正；点击继续恢复采集";edit.destroy()
        ttk.Button(frame,text="保存纠正",command=lambda:app.safe(save)).pack(anchor="e",pady=8)
    ttk.Button(body,text="纠正最近字幕",command=lambda:app.safe(correct)).pack(anchor="w",pady=4)
    timer=[None]
    def update():
        if not win.winfo_exists():return
        status.set(app.ocr_status)
        latest.configure(state="normal");latest.delete("1.0","end");latest.insert("end",app.ocr_last);latest.configure(state="disabled")
        timer[0]=win.after(400,update)
    def close():
        if timer[0]:win.after_cancel(timer[0])
        win.destroy()
    win.protocol("WM_DELETE_WINDOW",close)
    win.bind("<Escape>",lambda _:close())
    update()
    return win
