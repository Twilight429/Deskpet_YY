"""Exercise imported story -> prompt -> selected LLM without touching player state."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"prototype"))
from connection_settings import ConnectionSettings
from llm_client import create_chat_model, LLMError
from plain_dialogue import ChatSession, prepare, commit
from story_store import StoryStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",help="Send three actual chat requests to the configured service")
    args=parser.parse_args()
    cloud=ConnectionSettings(ROOT/"prototype/data/connections.json")
    persona=ConnectionSettings(ROOT/"prototype/data/persona-connection.json",persona=True)
    if args.live and not cloud.values["online_enabled"]:
        print("Skipped: dialogue is disabled in saved settings.")
        return 2
    if args.live and cloud.values.get("provider")!="compatible" and not cloud.api_key():
        print("Skipped: no available configured credential. No request sent.")
        return 2
    client=create_chat_model(cloud,persona) if args.live else None
    checks=[("秋水为什么要和我交换情报？只用一句简短中文回答。","evidence"),
            ("我今天有点难过。先听我说，不要猜原因。","empathy"),
            ("她为什么这样？","clarify")]
    results=[]
    with tempfile.TemporaryDirectory(prefix="pipeline-check-",dir=ROOT/"prototype") as folder:
        store=StoryStore(Path(folder)/"story.sqlite3")
        store.import_pack(ROOT/"prototype/story_resources/pilots/rewinding_raindrops.json")
        store.set_completed("chapter1-act5")
        for question,expected in checks:
            session=ChatSession(store)
            context=store.context(question)
            assert context["retrieval_mode"]==expected
            turn=prepare(session,question)
            started=time.monotonic()
            try:
                reply=client.complete_text(turn.messages) if client else "明确标记的模拟回复，仅检查上下文流程。"
                assert commit(session,turn,reply)
                results.append({"mode":expected,"source_ids":[m["id"] for m in context["materials"]],
                                "reply":reply,"seconds":round(time.monotonic()-started,3),"status":"received"})
            except LLMError as error:
                results.append({"mode":expected,"status":"service_error","message":str(error)})
    report={"pipeline":"story_retrieval_to_model","live":args.live,"provider":cloud.values.get("provider") if args.live else "mock",
            "model":client.model if client else "mock","note":"Checks request flow and evidence selection. Human review is required for factual answer quality.","results":results}
    out=ROOT/"prototype/data/checks"/("story-pipeline-live.json" if args.live else "story-pipeline-mock.json")
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if all(r["status"]=="received" for r in results) else 1


if __name__=="__main__":
    raise SystemExit(main())
