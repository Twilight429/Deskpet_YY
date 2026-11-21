"""Validate and combine authored summaries across mapped records and chapter views."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
import tempfile

from build_story_summary_pack import (
    build, chapter_sha, handbook_line_key, level_play_line_key, phone_message_line_key, plot_handbook_paths,
    quest_level_play_lines, quest_phone_message_paths, read_json, scene_corroboration, sha,
)
from collect_yakita_story import validate


def write(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def own_nodes(detail):
    nodes = defaultdict(set)
    for node in detail["taskNodes"]:
        for flow in node["flows"]:
            key = (flow["FlowListName"], flow["FlowId"], flow["StateId"])
            nodes[key].add(node["key"])
    return nodes


def local_scene_anchor(line, nodes, handbook, phone_paths, level_play):
    key = handbook_line_key(line)
    anchor = nodes.get(key[3:])
    path = line.get("sourcePath")
    if anchor:
        return {"status": "new_approved", "task_nodes": sorted(anchor)}
    if (key, path) in handbook:
        return {"status": "handbook_mapped", "handbook_source_path": path}
    phone_node = phone_paths.get(phone_message_line_key(line))
    if phone_node:
        return {"status": "phone_mapped", "phone_source_path": path, "phone_task_node": phone_node}
    location = level_play.get(level_play_line_key(line))
    if location:
        return {"status": "level_play_mapped", "level_play_source_path": path, "level_play_location": location}
    return {}


def mapped_scene_rows(detail, field, items, corroborations=(), *, use_plot_handbook=False,
                      use_linear_plot_handbook=False, use_quest_phone_messages=False, use_quest_level_play=False):
    if field not in ("displayChapters", "taskChapters", "runtimeChapters"):
        raise ValueError("Unsupported chapter view: " + field)
    chapters = detail[field]
    nodes = own_nodes(detail)
    handbook = (plot_handbook_paths(detail, allow_linear=use_linear_plot_handbook)
                if use_plot_handbook else set())
    phone_paths = quest_phone_message_paths(detail) if use_quest_phone_messages else {}
    level_play = quest_level_play_lines(detail) if use_quest_level_play else {}
    corroborated = {}
    for reference in corroborations:
        chapter, start, end = reference["span"]
        evidence = scene_corroboration({"status": "scene_corroborated", "corroboration": reference})
        if evidence is None or not 0 <= chapter < len(chapters) or not (
                0 <= start <= end < len(chapters[chapter]["dialogues"])):
            raise ValueError("Invalid independent scene reference")
        for index in range(start, end + 1):
            if (chapter, index) in corroborated:
                raise ValueError(f"Overlapping independent citations in {field}: {chapter}, {index}")
            corroborated[(chapter, index)] = evidence
    coordinates = {(chapter, index) for item in items for chapter, start, end in item["spans"]
                   for index in range(start, end + 1)}
    rows = []
    for chapter, index in sorted(coordinates):
        if not 0 <= chapter < len(chapters) or not 0 <= index < len(chapters[chapter]["dialogues"]):
            raise ValueError(f"Source coordinate outside {field}: {chapter}, {index}")
        line = chapters[chapter]["dialogues"][index]
        text = line.get("text", "")
        anchor = local_scene_anchor(line, nodes, handbook, phone_paths, level_play)
        independent = corroborated.get((chapter, index))
        if not text.strip() or not (anchor or independent):
            raise ValueError(f"No verified scene evidence in {field}: {chapter}, {index}")
        row = {"chapter_index": chapter, "dialogue_index": index,
               "text_sha256": sha(text.encode("utf-8")), "task_nodes": []}
        if independent and anchor.get("status") != "new_approved":
            row.update(status="scene_corroborated", corroboration=independent)
        else:
            row.update(anchor)
        rows.append(row)
    return rows


def alias_detail(collection, coverage, review, parent):
    """Read a pinned split of the same quest without using its order as proof."""
    sid = review['alias_story_id']
    if not isinstance(sid, str) or not sid.isdecimal() or sid == review['story_id']:
        raise ValueError('Invalid split record for this task: ' + str(sid))
    row = coverage.get(sid, {})
    if (row.get('in_current_ingestion_scope') is not True
            or row.get('ingestion_kind') != review['task_kind']
            or row.get('catalog_candidates') not in ([], [review['gate']])):
        raise ValueError('Invalid split record for this task: ' + str(sid))
    with gzip.open(collection / (sid + '.json.gz'), 'rb') as stream:
        raw = stream.read(32 * 1024 * 1024 + 1)
    digest = sha(raw)
    event = next((entry for entry in map(json.loads, read_json(collection / 'events.jsonl').splitlines())
                  if entry.get('event') == 'success' and entry.get('id') == sid), {})
    if (len(raw) > 32 * 1024 * 1024 or len(raw) != event.get('bytes')
            or digest != row.get('detail_sha256') or digest != event.get('sha256')):
        raise ValueError('Split record differs from the verified coverage report: ' + sid)
    validate(raw, sid, row['quest_id'])
    alias = json.loads(raw)
    if (alias.get('virtualStage') is not True or alias.get('sourceQuestId') != parent['questId']
            or alias.get('sourceQuestName') != parent['name']
            or not alias.get('aliasNameKey', '').startswith(f"Quest_{parent['questId']}_QuestAliasName_")
            or not isinstance(alias.get('displayChapters'), list)):
        raise ValueError('Split record has a different parent quest: ' + sid)
    return alias, digest


def alias_references(alias, digest, parent, parent_refs, spans):
    verified = {handbook_line_key(parent[ref['chapter_field']][ref['chapter_index']]['dialogues'][i])
                for ref in parent_refs for i in ref['body_indices']}
    story_id = str(alias['id'])
    chapters = alias['displayChapters']
    references = []
    for chapter, start, end in spans:
        if (any(type(i) is not int for i in (chapter, start, end))
                or not 0 <= chapter < len(chapters)
                or not 0 <= start <= end < len(chapters[chapter]['dialogues'])):
            raise ValueError('Split source span is out of range: ' + story_id)
        indices = list(range(start, end + 1))
        for i in indices:
            key = handbook_line_key(chapters[chapter]['dialogues'][i])
            if not key[0] or not key[1] or not key[3] or key[4] is None or key[5] is None or key not in verified:
                raise ValueError(f'Split scene does not match reviewed parent evidence: {story_id}, {chapter}, {i}')
        references.append({
            'story_id': story_id, 'quest_id': str(alias['questId']),
            'reviewed_reference_id': f'yakita-{story_id}-c{chapter}-d{start}-{end}',
            'chapter_field': 'displayChapters', 'chapter_index': chapter,
            'chapter_sha256': chapter_sha(chapters[chapter]), 'detail_sha256': digest,
            'body_indices': indices, 'verified_parent_story_id': str(parent['id']),
        })
    if not references:
        raise ValueError('Missing split scene references: ' + story_id)
    return references


def build_bundle(args):
    source = json.loads(read_json(args.review))
    report_bytes = args.coverage.read_bytes()
    coverage = {row["story_id"]: row for row in json.loads(report_bytes)["records"]}
    shared = {key: value for key, value in source.items() if key != "records"}
    if not source["records"]:
        raise ValueError("Missing reviewed source records")
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".story-summary-", dir=args.output.parent) as temp:
        output = Path(temp) / "bundle"
        output.mkdir()
        materials, questions, parts = [], [], []
        for index, record in enumerate(source["records"], 1):
            review = {**shared, **record}
            sid = review["story_id"]
            gate = review["gate"]
            field = review["chapter_field"]
            row = coverage.get(sid, {})
            if (row.get("quest_id") != review["quest_id"] or row.get("catalog_candidates") != [gate]
                    or row.get("in_current_ingestion_scope") is not True):
                raise ValueError("Record is not uniquely mapped within current scope: " + sid)
            with gzip.open(args.collection / (sid + ".json.gz"), "rb") as stream:
                raw = stream.read(32 * 1024 * 1024 + 1)
            detail_sha = sha(raw)
            if len(raw) > 32 * 1024 * 1024 or detail_sha != row.get("detail_sha256"):
                raise ValueError("Source body differs from the verified coverage report: " + sid)
            detail = json.loads(raw)
            entries = mapped_scene_rows(detail, field, review["items"], review.get("scene_corroborations", ()),
                                        use_plot_handbook=review.get("use_plot_handbook") is True,
                                        use_linear_plot_handbook=review.get("use_linear_plot_handbook") is True,
                                        use_quest_phone_messages=review.get("use_quest_phone_messages") is True,
                                        use_quest_level_play=review.get("use_quest_level_play") is True)
            part = output / f"part-{index}"
            part.mkdir()
            review_path = write(part / "review.json", review)
            scenes_path = write(part / "scenes.json", {"story_id": sid, "chapter_source": field,
                "detail_sha256": detail_sha, "entries": entries})
            mapping_path = write(part / "mapping.json", {"story_id": sid, "quest_id": review["quest_id"],
                "gate": gate, "detail_sha256": detail_sha, "coverage_file_sha256": sha(report_bytes),
                "direct_predecessors": detail["taskMeta"]["predecessors"]})
            pack, part_questions, report = build(review_path, scenes_path, mapping_path, args.collection,
                args.manifest, args.manual_state, args.catalog)
            if 'alias_story_id' in review:
                alias, alias_digest = alias_detail(args.collection, coverage, review, detail)
                alias_span_count = 0
                for item, material in zip(review['items'], pack['materials'], strict=True):
                    references = alias_references(alias, alias_digest, detail, material['source_evidence'],
                                                  item.get('alias_spans', ()))
                    material['source_evidence'].extend(references)
                    alias_span_count += len(references)
                report.update(alias_story_id=str(alias['id']), alias_source_spans=alias_span_count)
            materials.extend(pack["materials"])
            questions.extend(part_questions)
            parts.append({**report, "chapter_view": field,
                "own_indices": sum(row["status"] == "new_approved" for row in entries),
                "handbook_indices": sum(row["status"] == "handbook_mapped" for row in entries),
                "phone_indices": sum(row["status"] == "phone_mapped" for row in entries),
                "level_play_indices": sum(row["status"] == "level_play_mapped" for row in entries),
                "corroborated_indices": sum(row["status"] == "scene_corroborated" for row in entries)})
        if len(materials) != len({item["id"] for item in materials}):
            raise ValueError("Duplicate summary IDs across source records")
        write(output / "materials.json", {"schema_version": 1, "note": "独立撰写的剧情梗概，附核对过的场景定位。", "materials": materials})
        write(output / "questions.json", questions)
        report = {"scope": "Authored and verified scene ranges", "summary_count": len(materials),
                  "source_spans": sum(part["source_spans"] for part in parts), "part_reports": parts}
        write(output / "report.json", report)
        output.rename(args.output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("review", "coverage", "collection", "manifest", "manual-state", "catalog", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    print(json.dumps(build_bundle(parser.parse_args()), ensure_ascii=False))


if __name__ == "__main__":
    main()
