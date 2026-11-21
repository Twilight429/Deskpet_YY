"""Offline, reproducible retrieval checks; never sends data to an LLM."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "prototype"))
from story_store import StoryStore, grams, normalize

PILOT = ROOT / "prototype" / "story_resources" / "pilots"


def baseline(store, query, subtitles):
    # Frozen 0.3 lexical ranking, before pilot tuning. Keep this independent of search().
    query += " " + " ".join(subtitles[-3:])
    q = normalize(query)
    qgrams = grams(query)
    candidates = []
    for item in store.eligible():
        title = normalize(item["title"])
        tags = item["characters"] + item["terms"]
        text = normalize(item["title"] + item["section"] + item["text"] + "".join(tags + item["categories"]))
        overlap = sum((qgrams & grams(text)).values())
        score = overlap / max(1, sum(qgrams.values()))
        score += 2 * sum(normalize(t) in q for t in tags if len(normalize(t)) > 1)
        if title and (q in title or title in q):
            score += 2
        if overlap > 0 or score >= 2:
            candidates.append({**item, "score": score})
    hits = sorted(candidates, key=lambda m: (-m["score"], m["id"]))[:3]
    return {"mode": "evidence" if hits else "no_evidence", "materials": hits}


def evaluate(baseline_mode=False):
    cases_path = PILOT / "retrieval_cases.json"
    pack_path = PILOT / "rewinding_raindrops.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]
    results = []
    guards = {}
    with tempfile.TemporaryDirectory(prefix="retrieval-check-", dir=ROOT/"prototype") as folder:
        store = StoryStore(Path(folder)/"story.sqlite3")
        store.import_pack(pack_path)
        for case in cases:
            store.set_completed(case["progress"])
            subtitles = case.get("subtitles", [])
            for text in subtitles:
                store.append_subtitle(text)
            result = baseline(store, case["question"], subtitles) if baseline_mode else store.retrieve(case["question"], limit=3)
            actual = [m["id"] for m in result["materials"][:3]]
            expected = case["expected_ids"]
            if case["split"] == "boundary":
                passed = not (set(actual) & set(case["forbidden_ids"]))
            elif expected:
                passed = bool(set(expected) & set(actual))
            else:
                passed = not actual and result["mode"] == case["expected_mode"]
            results.append({**case, "actual_ids": actual, "actual_mode": result["mode"], "passed": passed})
        locked = {m["id"] for m in store.all_materials() if m["available_after"]=="chapter1-act5"}
        store.set_completed("chapter1-act5")
        store.set_completed("chapter1-act4")
        guards["rollback_removes_later_materials"] = not (locked & {m["id"] for m in store.eligible()})
        store.confirm_seen("rain-chun")
        guards["single_fragment_not_whole_task"] = (locked & {m["id"] for m in store.eligible()}) == {"rain-chun"}
        store.import_pack(pack_path)
        guards["replacement_clears_scene_confirmation"] = not (locked & {m["id"] for m in store.eligible()})
        store.append_subtitle("秋水告知漂泊者曾在黑海岸苏醒")
        guards["subtitle_does_not_unlock"] = not (locked & {m["id"] for m in store.eligible()})
    groups = {}
    for name in ("development", "validation", "boundary"):
        group = [r for r in results if r["split"] == name]
        answerable = [r for r in group if r["expected_ids"]]
        groups[name] = {"cases": len(group), "passed": sum(r["passed"] for r in group),
                        "answerable": len(answerable), "recall_at_3": round(sum(r["passed"] for r in answerable)/len(answerable), 4) if answerable else None}
    return {"schema_version": 1, "ranking": "baseline_0.3" if baseline_mode else "pilot_current",
            "scope": "Internal task-specific retrieval acceptance, not an independent general benchmark or persona evaluation.",
            "pack_sha256": hashlib.sha256(pack_path.read_bytes()).hexdigest(),
            "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
            "groups": groups, "passed": sum(r["passed"] for r in results), "cases": len(results),
            "state_guards": guards,
            "failures": [r for r in results if not r["passed"]], "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = evaluate(args.baseline)
    output = args.output or ROOT/"prototype"/"data"/"checks"/("retrieval-baseline.json" if args.baseline else "retrieval-current.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("ranking", "groups", "passed", "cases", "state_guards")}, ensure_ascii=False))
    print("Failures:", ", ".join(r["id"] for r in report["failures"]) or "none")
    return 0 if report["passed"] == report["cases"] and all(report["state_guards"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
