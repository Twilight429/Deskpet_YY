"""Build a local OCR dialogue index from the pinned story archive, without fetching anything."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from build_yakita_reviewed_pack import chapter_sha
from story_ingestion_scope import load_scope

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "prototype"))
from ocr_scene_locator import INDEX_NAME, dialogue_key


def build_index(coverage_file, collection, output):
    report = json.loads(coverage_file.read_bytes())
    policy, fingerprint = load_scope()
    if report.get("ingestion_scope_sha256") != fingerprint:
        raise ValueError("The coverage report does not match the current story scope.")
    scenes = []
    records = 0
    for record in report["records"]:
        if not record.get("in_current_ingestion_scope") or record.get("ingestion_kind") not in policy["allowed_task_kinds"]:
            continue
        story_id = record["story_id"]
        if not story_id.isdecimal():
            raise ValueError("Invalid story ID in the coverage report.")
        with gzip.open(collection / f"{story_id}.json.gz", "rb") as source:
            raw = source.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024 or sha256(raw).hexdigest() != record["detail_sha256"]:
            raise ValueError(f"Local story record differs from the coverage report: {story_id}")
        detail = json.loads(raw)
        if str(detail["id"]) != story_id:
            raise ValueError(f"Unexpected story ID: {story_id}")
        records += 1
        for chapter in detail.get("displayChapters", ()):
            seen = set()
            lines = []
            for index, line in enumerate(chapter["dialogues"]):
                key = dialogue_key(line.get("text") or "")
                if len(key) < 7 or key in seen or (line.get("speaker") or "").endswith("_选项"):
                    continue
                seen.add(key)
                lines.append([index, key])
            if lines:
                scenes.append([story_id, chapter_sha(chapter), chapter.get("title") or "剧情片段", lines])
    if not records or not scenes:
        raise ValueError("No in-scope dialogue found.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, prefix=".ocr-scenes-", delete=False) as temporary:
        path = Path(temporary.name)
    try:
        with gzip.open(path, "wt", encoding="utf-8", newline="\n") as stream:
            json.dump({"schema_version": 1, "scenes": scenes}, stream, ensure_ascii=False, separators=(",", ":"))
        path.replace(output)
    finally:
        path.unlink(missing_ok=True)
    return {"records": records, "scenes": len(scenes), "dialogue_lines": sum(len(scene[3]) for scene in scenes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", type=Path, required=True)
    parser.add_argument("--collection", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "prototype" / "data" / INDEX_NAME)
    args = parser.parse_args()
    print(json.dumps(build_index(args.coverage, args.collection, args.output)))


if __name__ == "__main__":
    main()
