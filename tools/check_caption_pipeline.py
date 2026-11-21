"""Generated caption -> real Windows OCR -> retrieval -> optional live LLM/TTS.

Uses isolated story/progress data. Never captures a game or uses freshly fetched
wiki text. --live sends one chat request; --speech loads the local voice model.
"""
import argparse
import json
from pathlib import Path
import queue
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from check_ocr_engine import fixture
from connection_settings import ConnectionSettings
from llm_client import create_chat_model
from ocr_capture import SubtitleCapture
from plain_dialogue import ChatSession,prepare,commit
from speech_bridge import SpeechBridge
from story_store import StoryStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--speech',action='store_true')
    args=parser.parse_args()
    cloud=ConnectionSettings(ROOT/'prototype/data/connections.json')
    persona=ConnectionSettings(ROOT/'prototype/data/persona-connection.json',persona=True)
    if args.live and not cloud.values['online_enabled']:raise SystemExit('Saved online dialogue is disabled; no request sent.')
    if args.live and cloud.values.get('provider')!='compatible' and not cloud.api_key():raise SystemExit('No available configured credential; no request sent.')
    report={'input':'Generated caption image, not gameplay','live_llm':args.live,'speech':'not_run','playback':'not_run'}
    with tempfile.TemporaryDirectory(prefix='caption-pipeline-check-',dir=ROOT/'prototype') as folder:
        base=Path(folder);store=StoryStore(base/'story.sqlite3')
        pack=ROOT/'prototype/story_resources/pilots/rewinding_raindrops.json'
        store.import_pack(pack);store.set_completed('chapter1-act5');anchor=store.completed_id
        frame=fixture('秋水想用情报换取我们协助回收信标。')
        class Replay:
            def bounds(self,_):return (0,0,1100,170)
            def identity(self,_):return (1,1)
            def foreground(self,_):return True
            def grab(self,*_):return frame
        events=queue.Queue();controller=SubtitleCapture(events.put,base/'frames',Replay())
        started=time.monotonic();subtitle=None
        try:
            controller.start(1,(0,0,1,1),.4,['秧秧'])
            while time.monotonic()-started<15:
                try:event=events.get(timeout=.2)
                except queue.Empty:continue
                if event['kind']=='error':raise RuntimeError(event['text'])
                if event['kind']=='subtitle' and event['generation']==controller.generation:
                    store.append_subtitle(event['raw'],event['text'],event['speaker'],event['confidence']);subtitle=event;break
            if subtitle is None:raise RuntimeError('No stable caption received')
        finally:controller.close()
        assert store.completed_id==anchor
        question='他为什么想这样交换？请用一句简短中文解释，不超过三十个字。'
        context=store.context(question)
        assert context['retrieval_mode']=='evidence'
        assert 'rain-deal' in [m['id'] for m in context['materials']]
        locked=StoryStore(base/'locked.sqlite3');locked.import_pack(pack);locked.set_completed('chapter1-act4')
        locked.append_subtitle(subtitle['raw'],subtitle['text'],subtitle['speaker'])
        assert 'rain-deal' not in [m['id'] for m in locked.context(question)['materials']]
        report.update(ocr_seconds=round(time.monotonic()-started,3),ocr_text=subtitle['text'],ocr_counters=controller.counters,
                      source_ids=[m['id'] for m in context['materials']],locked_material_excluded=True,ocr_did_not_unlock=True,
                      temporary_frames_remaining=len(list(base.rglob('*.png'))))
        session=ChatSession(store);turn=prepare(session,question);started=time.monotonic()
        client=create_chat_model(cloud,persona) if args.live else None
        reply=client.complete_text(turn.messages) if client else '明确标记的模拟回复，用于检查流程。'
        assert commit(session,turn,reply)
        report.update(model=client.model if client else 'mock',reply=reply,llm_seconds=round(time.monotonic()-started,3),
                      reply_characters=len(reply),requested_max_characters=30,reply_within_requested_length=len(reply)<=30,
                      factual_review='Requires human review; passing this flow is not a factual-accuracy evaluation')
        if args.speech:
            events=queue.Queue();bridge=SpeechBridge(events.put);started=time.monotonic()
            try:
                job=bridge.submit(reply,cloud.values['voice_speed'],cloud.values['voice_steps'])
                deadline=time.monotonic()+480
                while time.monotonic()<deadline:
                    try:event=events.get(timeout=1)
                    except queue.Empty:continue
                    if event.get('id')!=job:continue
                    if event['kind']=='status':print(event['text'],flush=True)
                    if event['kind'] in ('error','cancelled'):raise RuntimeError(event.get('text','Speech cancelled'))
                    if event['kind']=='done':
                        import numpy as np
                        import soundfile as sf
                        samples,sr=sf.read(event['path'])
                        assert sr==48000 and len(samples)>=sr/4 and np.isfinite(samples).all() and np.max(np.abs(samples))>0
                        report.update(speech='real_local_gpt_sovits',audio_path=event['path'],audio_seconds=round(len(samples)/sr,3),
                                      sample_rate=sr,tts_seconds=round(time.monotonic()-started,3),tts_input_matches_reply=True)
                        break
                else:raise TimeoutError('Speech check timed out')
            finally:bridge.close()
    output=ROOT/'prototype/data/checks'/('caption-pipeline-live.json' if args.live else 'caption-pipeline-mock.json')
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
