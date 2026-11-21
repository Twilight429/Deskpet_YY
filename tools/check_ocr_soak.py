"""Timed OCR/cache soak on generated captions, without desktop or network reads."""
import argparse
import json
from pathlib import Path
import queue
import socket
import statistics
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from check_ocr_engine import fixture,SENTENCES
from ocr_capture import SubtitleCapture
from ocr_engine import WindowsOcrEngine
from story_store import StoryStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds',type=float,default=600)
    args=parser.parse_args()
    if not 10<=args.seconds<=3600:parser.error('duration must be 10..3600 seconds')
    frames=[fixture(text,i) for i,text in enumerate(SENTENCES)]
    latencies=[];calls={'python_network_attempts':0};events=queue.Queue();accepted=0;errors=[]
    def reject_network(*a,**kw):
        calls['python_network_attempts']+=1
        raise AssertionError('OCR path unexpectedly attempted a network connection')
    class TimedEngine(WindowsOcrEngine):
        def recognize(self,image):
            started=time.monotonic()
            value=super().recognize(image);latencies.append(time.monotonic()-started)
            return value
    with tempfile.TemporaryDirectory(prefix='ocr-soak-check-',dir=ROOT/'prototype') as folder:
        base=Path(folder);store=StoryStore(base/'story.sqlite3');started=time.monotonic();last_report=started
        class Replay:
            def bounds(self,_):return (0,0,1100,170)
            def identity(self,_):return (1,1)
            def foreground(self,_):return True
            def grab(self,*_):return frames[int((time.monotonic()-started)/3)%len(frames)]
        controller=SubtitleCapture(events.put,base/'frames',Replay(),lambda:TimedEngine(base/'frames'))
        try:
            with patch.object(socket.socket,'connect',reject_network),patch.object(socket.socket,'connect_ex',reject_network),patch('socket.create_connection',reject_network):
                controller.start(1,(0,0,1,1),.75,['秧秧'])
                while time.monotonic()-started<args.seconds:
                    try:
                        event=events.get(timeout=.2)
                        if event['kind']=='subtitle' and event['generation']==controller.generation:
                            store.append_subtitle(event['raw'],event['text'],event['speaker'],event['confidence']);accepted+=1
                        if event['kind']=='error':errors.append(event['text']);break
                    except queue.Empty:pass
                    if time.monotonic()-last_report>=30:
                        print(json.dumps({'elapsed_seconds':round(time.monotonic()-started,1),'accepted':accepted,**controller.counters,**calls}),flush=True)
                        last_report=time.monotonic()
        finally:controller.close()
        elapsed=time.monotonic()-started
        with store.connect() as db:rows=db.execute('SELECT COUNT(*) FROM subtitles').fetchone()[0]
        report={'scope':'Real Windows OCR on generated-frame replay, not screen capture or gameplay',
                'duration_seconds':round(elapsed,2),'requested_seconds':args.seconds,'caption_seconds':3,
                'accepted_captions':accepted,'cached_rows':rows,'counters':controller.counters,
                'ocr_mean_seconds':round(statistics.mean(latencies),4) if latencies else None,
                'ocr_p95_seconds':round(sorted(latencies)[min(len(latencies)-1,int(len(latencies)*.95))],4) if latencies else None,
                'temporary_frames_remaining':len(list(base.rglob('*.png'))),'progress_unchanged':store.completed_id=='',
                'errors':errors,**calls,'network_audit_scope':'Python process socket attempts; OCR helper source contains no HTTP/LLM calls'}
    output=ROOT/'prototype/data/checks/ocr-soak.json';output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)
    return 0 if not errors and not calls['python_network_attempts'] and accepted>=int(args.seconds/3)*.9 and rows<=300 and not report['temporary_frames_remaining'] else 1


if __name__=='__main__':raise SystemExit(main())
