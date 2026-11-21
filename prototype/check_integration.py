"""Verify plain LLM text -> real local TTS; optional actual speaker playback."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import queue
import time

from connection_settings import ConnectionSettings
from deepseek_client import DeepSeekClient
from llm_client import create_chat_model
from plain_dialogue import ChatSession, prepare, commit
from speech_bridge import SpeechBridge

ROOT=Path(__file__).resolve().parent


class MockResponse(io.BytesIO):
    def __enter__(self):return self
    def __exit__(self,*args):self.close()


class MockOpener:
    def open(self,request,timeout):
        text="累了就先歇一会儿吧。"
        return MockResponse(json.dumps({"choices":[{"finish_reason":"stop","message":{"content":text}}]}).encode())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--speech",action="store_true")
    parser.add_argument("--play",action="store_true")
    args=parser.parse_args()
    if args.play and not args.speech:parser.error("--play requires --speech")
    session=ChatSession()
    turn=prepare(session,"她是个好女孩。请自然回应，只说一句简短中文，不超过二十个字。")
    settings=ConnectionSettings(ROOT/"data"/"connections.json")
    if args.live:
        if settings.values.get("provider")!="compatible" and not settings.api_key():
            print("Live check skipped: no saved or environment credential available. No request sent.",flush=True)
            return 2
        persona=ConnectionSettings(ROOT/"data"/"persona-connection.json",persona=True)
        client=create_chat_model(settings,persona)
        mode="live_"+settings.values.get("provider","deepseek")
    else:
        client=DeepSeekClient("mock-not-a-real-credential",opener=MockOpener())
        mode="mock_api_contract_not_live"
    started=time.monotonic()
    text=client.complete_text(turn.messages)
    if not commit(session,turn,text):raise RuntimeError("Turn became stale")
    report={"checked_at":datetime.now(timezone.utc).isoformat(),"pipeline":"llm_text_to_tts",
            "story_retrieval":False,"role_json_schema":False,"long_term_memory":False,
            "llm_test":mode,"model":client.model,"reply_text":text,
            "llm_seconds":round(time.monotonic()-started,3),"speech_test":"not_run","playback":"not_run"}
    print("LLM text received; no role-format validation applied.",flush=True)
    if args.speech:
        events=queue.Queue()
        bridge=SpeechBridge(events.put)
        try:
            # Pass exactly the LLM response to TTS, without a replacement line.
            job=bridge.submit(text,settings.values["voice_speed"],settings.values["voice_steps"])
            deadline=time.monotonic()+480
            last_status=None
            while time.monotonic()<deadline:
                try:event=events.get(timeout=1)
                except queue.Empty:continue
                if event.get("id")!=job:continue
                if event["kind"]=="status":
                    if event["text"]!=last_status:print(event["text"],flush=True);last_status=event["text"]
                elif event["kind"]=="done":
                    import numpy as np
                    import soundfile as sf
                    samples,sr=sf.read(event["path"])
                    if sr!=48000 or len(samples)<sr/4 or not np.isfinite(samples).all() or np.abs(samples).max()==0:
                        raise RuntimeError("Invalid TTS audio")
                    if Path(event["path"]).with_suffix(".json").exists():
                        raise RuntimeError("Speech should not persist text sidecars")
                    report.update(speech_test="real_local_gpt_sovits_passed",audio_path=event["path"],
                                  sample_rate=sr,audio_seconds=len(samples)/sr,elapsed=event["elapsed"])
                    if args.play:
                        import winsound
                        winsound.PlaySound(event["path"],winsound.SND_FILENAME)
                        report["playback"]="windows_playback_completed"
                    break
                elif event["kind"] in ("error","cancelled"):
                    raise RuntimeError(event.get("text","Speech cancelled"))
            else:raise TimeoutError("Speech integration check timed out")
        finally:bridge.close()
    folder=ROOT/"data"/"checks"
    folder.mkdir(parents=True,exist_ok=True)
    name="plain-integration-live.json" if args.live else "plain-integration-mock.json"
    (folder/name).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    return 0


if __name__=="__main__":raise SystemExit(main())
