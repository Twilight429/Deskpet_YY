"""Exercise the real capture/OCR/cache path on this script's own caption window.

Never targets a game or another application. Does not call any network/model/TTS.
"""
import ctypes
import json
from pathlib import Path
import queue
import sys
import tempfile
import time
import tkinter as tk

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from ocr_capture import SubtitleCapture,WindowsCapture
from story_store import StoryStore


def main():
    if sys.platform!='win32':raise SystemExit('Windows only')
    try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError,OSError):pass
    with tempfile.TemporaryDirectory(prefix='capture-check-',dir=ROOT/'prototype') as folder:
        base=Path(folder);root=tk.Tk();root.title('OCR 自检 · 合成字幕');root.geometry('1020x210+80+80')
        root.configure(bg='#202733');root.attributes('-topmost',True)
        canvas=tk.Canvas(root,bg='#202733',highlightthickness=0);canvas.pack(fill='both',expand=True)
        canvas.create_text(24,30,anchor='w',text='秧秧',font=('Microsoft YaHei',20),fill='#bce4ef')
        sentences=['我们先找到线索，再决定接下来去哪里。','不用着急，我会先听你把话说完。','先停下来休息一会儿，也没有关系。']
        text=canvas.create_text(24,105,anchor='w',text=sentences[0],font=('Microsoft YaHei',22),fill='white')
        root.update();root.lift();root.focus_force();root.update()
        capture=WindowsCapture();hwnd=capture.user.GetAncestor(root.winfo_id(),2)
        events=queue.Queue();store=StoryStore(base/'story.sqlite3')
        controller=SubtitleCapture(events.put,base/'frames',capture=capture)
        try:
            controller.start(hwnd,(0,0,1,1),.4,['秧秧'])
            started=time.monotonic();index=0;errors=[]
            while time.monotonic()-started<9:
                next_index=min(2,int((time.monotonic()-started)/3))
                if next_index!=index:canvas.itemconfigure(text,text=sentences[next_index]);index=next_index
                root.update()
                while not events.empty():
                    event=events.get_nowait()
                    if event['kind']=='subtitle':store.append_subtitle(event['raw'],event['text'],event['speaker'],event['confidence'])
                    if event['kind']=='error':errors.append(event['text'])
                time.sleep(.03)
            controller.stop()
            captions=store.recent_subtitles()
            report={'scope':'Own synthetic Tk caption window; not actual gameplay','expected_captions':3,
                    'cached_captions':len(captions),'captions':captions,'counters':controller.counters,
                    'errors':errors,'temporary_frames_remaining':len(list((base/'frames').glob('*.png'))),
                    'network_calls':0,'progress_unchanged':store.completed_id==''}
            output=ROOT/'prototype'/'data'/'checks'/'ocr-window.json';output.parent.mkdir(parents=True,exist_ok=True)
            output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(report,ensure_ascii=False))
            if errors or len(captions)!=3:raise SystemExit(1)
        finally:
            controller.close();root.destroy()


if __name__=='__main__':main()
