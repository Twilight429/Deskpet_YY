"""Inventory dialogue references in a pinned story audit without inferring completion."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from audit_story_coverage import summary_references
from build_story_summary_bundle import local_scene_anchor, own_nodes
from build_story_summary_pack import plot_handbook_paths, quest_level_play_lines, quest_phone_message_paths, scene_corroboration
from build_yakita_reviewed_pack import chapter_sha


CHAPTER_VIEWS = (
    "displayChapters", "taskChapters", "runtimeChapters", "completedPlotChapters",
)


def dialogue_key(line, field, chapter_index, line_index):
    key = line.get("textKey")
    if key:
        return ("textKey", key, line.get("speaker"), line["text"])
    return ("coordinate", field, chapter_index, line_index)


def published_references(materials, records):
    references = defaultdict(list)
    for material in materials:
        if material.get("reviewed") is not True:
            continue
        story_id = material.get("source_story_id")
        if story_id in records and material.get("source_chapter_sha256"):
            references[story_id].append((material["id"], "excerpt", {
                "detail_sha256": material.get("source_detail_sha256"),
                "chapter_field": material.get("source_chapter_field"),
                "chapter_sha256": material["source_chapter_sha256"],
                "body_indices": material.get("source_dialogue_indices", []),
            }))
        for story_id, evidence in summary_references(material):
            if story_id in records and evidence.get("chapter_sha256"):
                references[story_id].append((material["id"], "summary", evidence))
    return references


def locate_references(chapter_views, references, expected_hash, story_id):
    lookup = defaultdict(list)
    for field, chapters in chapter_views.items():
        for index, chapter in enumerate(chapters):
            lookup[chapter_sha(chapter)].append((field, index, chapter))
    located = {"summary": set(), "excerpt": set(), "visual": set()}
    unresolved = []
    for material_id, kind, evidence in references:
        if evidence["detail_sha256"] != expected_hash:
            unresolved.append([material_id, story_id, "detail hash"])
            continue
        expected_field = evidence.get("chapter_field")
        expected_index = evidence.get("chapter_index")
        matches = [(field, index, chapter) for field, index, chapter in lookup[evidence["chapter_sha256"]]
                   if (not expected_field or expected_field == field)
                   and (expected_index is None or expected_index == index)]
        if not matches:
            unresolved.append([material_id, story_id, "chapter hash or location"])
            continue
        if evidence.get("visual_scene") is True:
            proofs = evidence.get("independent_scene_corroboration", [])
            if (kind != "summary" or not expected_field or type(expected_index) is not int or len(matches) != 1
                    or evidence.get("body_indices") != [] or not isinstance(proofs, list) or len(proofs) != 1
                    or not scene_corroboration({"status": "scene_corroborated", "corroboration": proofs[0]})
                    or any(line.get("text", "").strip() for line in matches[0][2]["dialogues"])):
                unresolved.append([material_id, story_id, "visual scene evidence"])
            else:
                located["visual"].add((expected_field, expected_index))
            continue
        for field, index, chapter in matches:
            lines = chapter["dialogues"]
            for line_index in evidence.get("body_indices", []):
                if type(line_index) is not int or not 0 <= line_index < len(lines):
                    unresolved.append([material_id, story_id, "dialogue index"])
                    continue
                line = lines[line_index]
                if line.get("text", "").strip():
                    located[kind].add(dialogue_key(line, field, index, line_index))
    return located, unresolved


def summarize_view(chapters, field, located, priority_min_lines):
    referenced = located["summary"] | located["excerpt"]
    visuals = [{"chapter_index": index, "title": chapters[index].get("title") or ""}
               for view, index in sorted(located["visual"]) if view == field]
    keys, unreferenced, partial = set(), [], []
    fully_referenced = 0
    for index, chapter in enumerate(chapters):
        keyed_indices = {line_index: dialogue_key(line, field, index, line_index)
                         for line_index, line in enumerate(chapter["dialogues"])
                         if line.get("text", "").strip()}
        chapter_keys = set(keyed_indices.values())
        keys.update(chapter_keys)
        if len(chapter_keys) < priority_min_lines:
            continue
        matched = chapter_keys & referenced
        if len(matched) == len(chapter_keys):
            fully_referenced += 1
            continue
        title = chapter.get("title") or ""
        section = {"chapter_index": index, "title": title, "distinct_dialogue_lines": len(chapter_keys),
                   "label_marks_optional": "可选" in title, "source_label": chapter.get("rebuildV2Source")}
        if matched:
            partial.append({**section, "distinct_lines_with_reference": len(matched),
                            "body_indices_without_reference": [i for i, key in keyed_indices.items() if key not in matched]})
        else:
            unreferenced.append(section)
    return {"distinct_dialogue_lines": len(keys), "referenced_by_summary": len(keys & located["summary"]),
            "referenced_by_excerpt": len(keys & located["excerpt"]), "referenced_by_either": len(keys & referenced),
            "priority_unreferenced_sections": unreferenced, "priority_partially_referenced_sections": partial,
            "priority_fully_referenced_sections": fully_referenced, "visual_referenced_sections": visuals}


def add_local_line_locations(document, gaps):
    """Locate unreferenced dialogue without treating the scene or its branches as reviewed."""
    counts = Counter(fully_located=0, partially_located=0, unlocated=0)
    if not gaps:
        return counts
    nodes = own_nodes(document)
    handbook = plot_handbook_paths(document, allow_linear=True)
    phone_paths = quest_phone_message_paths(document)
    level_play = quest_level_play_lines(document)
    chapters = document.get("displayChapters", [])
    for gap in gaps:
        anchored = defaultdict(list)
        unresolved = []
        dialogues = chapters[gap["chapter_index"]]["dialogues"]
        for index in gap.get("body_indices_without_reference", range(len(dialogues))):
            line = dialogues[index]
            if not line.get("text", "").strip():
                continue
            anchor = local_scene_anchor(line, nodes, handbook, phone_paths, level_play)
            if anchor:
                anchored[anchor["status"]].append(index)
            else:
                unresolved.append(index)
        gap["local_body_indices_by_evidence"] = dict(anchored)
        gap["body_indices_needing_more_evidence"] = unresolved
        if not unresolved:
            counts["fully_located"] += 1
        elif anchored:
            counts["partially_located"] += 1
        else:
            counts["unlocated"] += 1
    return counts


def audit(coverage_path, collection, database, priority_min_lines):
    coverage = json.loads(coverage_path.read_bytes())
    records = {row["story_id"]: row for row in coverage["records"] if row["in_current_ingestion_scope"]}
    database = database.resolve()
    baseline = sha256(database.read_bytes()).hexdigest()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        materials = [json.loads(row[0]) for row in db.execute("SELECT document FROM materials")]
    if len(materials) != coverage["player_materials_total"]:
        raise ValueError("The coverage report material count differs from the selected database")
    references = published_references(materials, records)

    results, unresolved = [], []
    local_locations = Counter(fully_located=0, partially_located=0, unlocated=0)
    partial_local_locations = local_locations.copy()
    for story_id, record in records.items():
        raw = gzip.decompress((collection / (story_id + ".json.gz")).read_bytes())
        digest = sha256(raw).hexdigest()
        document = json.loads(raw)
        if digest != record["detail_sha256"] or str(document["id"]) != story_id:
            raise ValueError(f"Pinned source record disagrees with the coverage report: {story_id}")
        chapter_views = {field: document.get(field) or [] for field in CHAPTER_VIEWS}
        located, skipped = locate_references(chapter_views, references[story_id], digest, story_id)
        unresolved.extend(skipped)
        views = {field: summarize_view(chapters, field, located, priority_min_lines)
                 for field, chapters in chapter_views.items()}
        display = views["displayChapters"]
        local_locations.update(add_local_line_locations(document, display["priority_unreferenced_sections"]))
        partial_local_locations.update(add_local_line_locations(document, display["priority_partially_referenced_sections"]))
        results.append({"story_id": story_id, "name": record["name"], "kind": record["ingestion_kind"],
                        "views": views})

    if baseline != sha256(database.read_bytes()).hexdigest():
        raise ValueError("The story database changed during the audit")
    totals = {}
    for field in CHAPTER_VIEWS:
        view_rows = [row["views"][field] for row in results]
        totals[field] = {key: sum(row[key] for row in view_rows) for key in (
            "distinct_dialogue_lines", "referenced_by_summary", "referenced_by_excerpt", "referenced_by_either",
            "priority_fully_referenced_sections",
        )}
        for key in ("priority_unreferenced_sections", "priority_partially_referenced_sections", "visual_referenced_sections"):
            totals[field][key] = sum(len(row[key]) for row in view_rows)
    return {"scope": "Dialogue and visual references for admitted records in the pinned story snapshot",
            "database_sha256": baseline, "coverage_report": coverage_path.as_posix(),
            "in_scope_records": len(results), "priority_min_lines": priority_min_lines,
            "unresolved_reference_count": len(unresolved), "unresolved_references": unresolved,
            "totals_by_view": totals, "display_gap_local_body_locations": dict(local_locations),
            "display_partial_gap_local_body_locations": dict(partial_local_locations),
            "records": results,
            "limits": ["A dialogue reference alone cannot prove accurate coverage of a plot, scene or branch.",
                       "Local body locations identify candidate lines. They do not confirm chronology or optional triggers.",
                       "Equivalent keyed lines may recur in multiple views of one record. View totals overlap.",
                       "Visual references apply to the pinned scene and do not count as dialogue coverage.",
                       "Unreferenced silent scenes, option-only text, orphan supplements and later versions need separate review."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("coverage", "collection", "story-db", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--priority-min-lines", type=int, default=5)
    args = parser.parse_args()
    if args.priority_min_lines < 1:
        parser.error("--priority-min-lines must be at least 1")
    report = audit(args.coverage, args.collection, args.story_db, args.priority_min_lines)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps({key: report[key] for key in (
        "in_scope_records", "unresolved_reference_count", "totals_by_view", "display_gap_local_body_locations",
        "display_partial_gap_local_body_locations",
    )}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
