"""Real Windows OCR on generated Chinese caption fixtures; no desktop capture or network."""
import argparse
import json
from pathlib import Path
import queue
import re
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"prototype"))
from PIL import Image,ImageDraw,ImageFont
from ocr_capture import SubtitleCapture,extract_subtitle
from ocr_engine import WindowsOcrEngine
from story_store import StoryStore

SENTENCES=[
    "漂泊者，风中的流息传来了新的消息。", "我们先找到线索，再决定接下来去哪里。",
    "不用着急，我会先听你把话说完。", "这朵花似乎与那个组织有关。",
    "刚才那段经历，让你想到了什么？", "只凭眼前的线索，还不能确认他的动机。",
    "我们先回城里，再一起整理调查记录。", "如果你愿意，可以告诉我最在意的那件事。",
    "不要只因为一次误会，就匆忙做出判断。", "夜色渐深，远处的灯火仍然明亮。",
    "我不知道后面会发生什么，我们先看眼前。", "选择不同，也不一定意味着彼此站在对立面。",
    "这条记录来自研究员留下的手记。", "看见过去的影像，并不代表能改变过去。",
    "我们需要确认信标有没有受到损坏。", "先停下来休息一会儿，也没有关系。",
    "你说的她，是指刚刚出现的那位角色吗？", "这场雨与平时见到的雨有些不同。",
    "我会认真听，也会有自己的判断。", "今天就先走到这里，明天再继续吧。"
]


def normalized(text):
    return re.sub(r"[^\u3400-\u9fffA-Za-z0-9]","",text)


def distance(a,b):
    previous=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        current=[i]
        for j,y in enumerate(b,1):current.append(min(current[-1]+1,previous[j]+1,previous[j-1]+(x!=y)))
        previous=current
    return previous[-1]


def fixture(text,index=0):
    image=Image.new("RGB",(1100,170),"#161c25" if index%2 else "#333333")
    draw=ImageDraw.Draw(image)
    font=ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc",28 if index%2 else 32)
    draw.text((24,15),"秧秧",font=font,fill="#bce4ef")
    draw.text((24,75),text,font=font,fill="white")
    return image


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stream",action="store_true",help="Also run the real OCR engine through a timed caption replay")
    args=parser.parse_args()
    results=[]
    with tempfile.TemporaryDirectory(prefix="real-ocr-check-",dir=ROOT/"prototype") as folder:
        base=Path(folder);engine=WindowsOcrEngine(base/"frames")
        try:
            for i,text in enumerate(SENTENCES):
                started=time.monotonic()
                raw=engine.recognize(fixture(text,i))
                item=extract_subtitle(raw,["秧秧"])
                truth=normalized("秧秧"+text)
                actual=normalized(item["speaker"]+item["text"])
                results.append({"expected":text,"recognized":item["text"],"speaker":item["speaker"],
                                "errors":distance(truth,actual),"characters":len(truth),"seconds":round(time.monotonic()-started,3)})
        finally:engine.close()
        report={"scope":"Generated Chinese captions, not actual Wuthering Waves gameplay", "engine":"Windows.Media.Ocr zh-Hans-CN",
                "cases":len(results),"character_accuracy":round(1-sum(r["errors"] for r in results)/sum(r["characters"] for r in results),4),
                "results":results,"temporary_frames_remaining":len(list(base.rglob("*.png"))),"network_calls":0}
        if args.stream:
            frames=[fixture(text,i) for i,text in enumerate(SENTENCES[:6])]
            events=queue.Queue();started=time.monotonic()
            class Replay:
                def bounds(self,_):return (0,0,1100,170)
                def identity(self,_):return (1,1)
                def foreground(self,_):return True
                def grab(self,*_):return frames[min(int((time.monotonic()-started)/2.5),len(frames)-1)]
            controller=SubtitleCapture(events.put,base/"stream",Replay())
            store=StoryStore(base/"story.sqlite3")
            try:
                controller.start(1,(0,0,1,1),.4,["秧秧"])
                while time.monotonic()-started<15.5:
                    try:event=events.get(timeout=.2)
                    except queue.Empty:continue
                    if event["kind"]=="subtitle" and event["generation"]==controller.generation:
                        store.append_subtitle(event["raw"],event["text"],event["speaker"],None)
                    if event["kind"]=="error":raise RuntimeError(event["text"])
            finally:controller.stop()
            captured=store.recent_subtitles()
            report["timed_replay"]={"display_seconds_per_caption":2.5,"expected_captions":6,"cached_captions":len(captured),
                                    "counters":controller.counters,"progress_unchanged":store.completed_id=="","network_calls":0}
    out=ROOT/"prototype/data/checks/ocr-real.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="results"},ensure_ascii=False,indent=2))
    return 0 if report["character_accuracy"]>=.9 and (not args.stream or report["timed_replay"]["cached_captions"]>=6) else 1


if __name__=="__main__":raise SystemExit(main())
