"""Build a pack of authored summaries with references to verified local scenes."""
import argparse
import gzip
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from build_yakita_reviewed_pack import chapter_sha, reviewed_answer_facets, sha
from collect_yakita_story import ORIGIN, load_inputs, validate
from story_ingestion_scope import ingestion_kind, load_scope, task_kinds


def read_json(path):
    return Path(path).read_text(encoding="utf-8")


def scene_corroboration(entry):
    reference = entry.get("corroboration")
    if entry.get("status") != "scene_corroborated" or not isinstance(reference, dict):
        return None
    source_url = reference.get("url")
    if not isinstance(source_url, str):
        return None
    url = urlsplit(source_url)
    if url.scheme != "https" or not url.hostname:
        return None
    for key in ("revision", "locator", "limit"):
        if not isinstance(reference.get(key), str) or not reference[key].strip():
            return None
    return {key: reference[key] for key in ("url", "revision", "locator", "limit")}


def visual_scene_references(detail, detail_sha, chapter_field, selections):
    """Pin a reviewed recording to a scene that has no dialogue text."""
    chapters = detail[chapter_field]
    story_id = str(detail["id"])
    view_suffix = "" if chapter_field == "displayChapters" else f"-{chapter_field}"
    references = []
    seen = set()
    for selection in selections:
        chapter_index = selection.get("chapter_index")
        corroboration = scene_corroboration({"status": "scene_corroborated",
                                             "corroboration": selection.get("corroboration")})
        if (type(chapter_index) is not int or not 0 <= chapter_index < len(chapters)
                or chapter_index in seen or corroboration is None):
            raise ValueError("Invalid reviewed visual scene")
        chapter = chapters[chapter_index]
        fingerprint = chapter_sha(chapter)
        if selection.get("chapter_sha256") != fingerprint or any(
                line.get("text", "").strip() for line in chapter["dialogues"]):
            raise ValueError(f"Visual scene does not match the pinned chapter: {chapter_index}")
        seen.add(chapter_index)
        references.append({
            "story_id": story_id, "quest_id": str(detail["questId"]),
            "reviewed_reference_id": f"yakita-{story_id}{view_suffix}-c{chapter_index}-visual",
            "chapter_field": chapter_field, "chapter_index": chapter_index,
            "chapter_sha256": fingerprint, "detail_sha256": detail_sha,
            "visual_scene": True, "body_indices": [], "independent_scene_corroboration": [corroboration],
        })
    return references


def orphan_scene_references(detail, detail_sha, selections):
    """Pin independently checked lines that the archive did not attach to a chapter."""
    if not selections:
        return []
    supplements = detail.get("orphanLandingSupplements") or {}
    groups = supplements.get("reviewGroups", [])
    references = []
    seen = set()
    for selection in selections:
        flow = selection["primary_flow_key"]
        text_keys = selection["text_keys"]
        corroboration = scene_corroboration({"status": "scene_corroborated",
                                             "corroboration": selection.get("corroboration")})
        matches = [group for group in groups if group.get("primaryFlowKey") == flow]
        if (len(matches) != 1 or not corroboration or not isinstance(text_keys, list)
                or not text_keys or any(not isinstance(key, str) or not key for key in text_keys)):
            raise ValueError(f"Invalid reviewed orphan scene: {flow}")
        hashes = {}
        for key in text_keys:
            lines = [line for line in matches[0]["sampleItems"] if line.get("textKey") == key
                     and flow in line.get("flowKeys", []) and line.get("content", "").strip()]
            if len(lines) != 1 or (flow, key) in seen:
                raise ValueError(f"Missing or duplicate reviewed orphan line: {flow}, {key}")
            hashes[key] = sha(lines[0]["content"].encode("utf-8"))
            seen.add((flow, key))
        references.append({"story_id": str(detail["id"]), "quest_id": str(detail["questId"]),
                           "detail_sha256": detail_sha, "orphan_flow_key": flow,
                           "orphan_text_sha256": hashes, "independent_scene_corroboration": [corroboration]})
    return references


def handbook_line_key(line):
    flow = line.get("flow") or {}
    return (line.get("textKey"), line.get("text"), line.get("speaker"),
            flow.get("flowListName"), flow.get("flowId"), flow.get("stateId"))


def plot_handbook_paths(detail, *, allow_linear=False):
    """Find quest-owned handbook lines confirmed by the completed view or a proven linear state."""
    quest_id = detail["questId"]
    path_pattern = re.compile(rf"PlotHandBook:{quest_id}/Data/\d+/Flow -> [^:\r\n]+:/\d+/TalkItems/\d+/TidTalk")
    completed = {handbook_line_key(line) for chapter in detail.get("completedPlotChapters", [])
                 for line in chapter["dialogues"]}
    paths = set()
    for chapter in detail["taskChapters"]:
        order = chapter.get("orderEvidence") or {}
        if (chapter.get("rebuildV2Source") != "PlotHandBookOrdered" or chapter.get("orderConfidence") != "high"
                or not any(item.get("type") == "plot-handbook-order" and item.get("strength") == "hard"
                           for item in order.get("items", []))):
            continue
        linear = {(item.get("flowListName"), item.get("flowId"), item.get("stateId"))
                  for item in order.get("items", [])
                  if item.get("type") == "flow-state-linear-order" and item.get("strength") == "hard-within-flow"}
        for line in chapter["dialogues"]:
            path = line.get("sourcePath") or ""
            key = handbook_line_key(line)
            linear_path = (allow_linear and key[3:] in linear
                           and " -> " + "_".join(map(str, key[3:])) + ":/" in path)
            if (key[0] and key[1] and key[3] and key[4] is not None and key[5] is not None
                    and path_pattern.fullmatch(path) and (key in completed or linear_path)
                    and line.get("textSource") == "rebuild_v2_flowstate"):
                paths.add((key, path))
    return paths


def phone_message_line_key(line):
    path = line.get("sourcePath") or ""
    override = line.get("manualOverrideLine") or {}
    scoped_finish = re.fullmatch(r"PhoneMsgByQuestNode:/Data/Slots/\d+/Node/Children/\d+/(FinishActions/.+)", path)
    if scoped_finish and override.get("origin") == "preview-detail":
        original_path = "PhoneMsgByQuestNode:/Data/" + scoped_finish[1]
        if override.get("sourcePath") == original_path:
            path = original_path
    return (handbook_line_key(line), path, line.get("textSource"),
            line.get("talkId"), line.get("talkIndex"), line.get("speakerId"))


def quest_phone_message_paths(detail):
    """Map phone dialogue to a quest node using its title key and exact completed-view text."""
    quest = str(detail["questId"])
    path_pattern = re.compile(
        r"PhoneMsgByQuestNode:/Data/(?:Condition|(?:EnterActions|FinishActions)/\d+/Params/InteractType/"
        r"PhoneRecordActionConfig)/PhoneMessageId -> PhoneMsg/[1-9]\d*/FlowParam -> "
        r"(?P<state>[^:\r\n]+):/(?P<action>\d+)/TalkItems/(?P<item>\d+)/TidTalk"
    )
    completed = {handbook_line_key(line)
                 for chapter in detail.get("completedPlotChapters", []) for line in chapter["dialogues"]}
    nodes_by_title = {}
    for node in detail["taskNodes"]:
        if node.get("titleKey"):
            nodes_by_title.setdefault(node["titleKey"], []).append(node)
    paths = {}
    for chapter in detail["taskChapters"]:
        title_key = chapter.get("titleKey") or ""
        if not title_key.startswith(f"Quest_{quest}_ChildQuestTip_"):
            continue
        nodes = nodes_by_title.get(title_key, ())
        if len(nodes) != 1:
            continue
        node = nodes[0]
        if (node["key"] != f'{quest}_{node["nodeId"]}'
                or chapter.get("nodeId", node["nodeId"]) != node["nodeId"]):
            continue
        for line in chapter["dialogues"]:
            path = line.get("sourcePath") or ""
            match = path_pattern.fullmatch(path)
            key = handbook_line_key(line)
            phone_key = phone_message_line_key(line)
            # The completed view obscures the player's name in some phone threads.
            is_rover = line.get("speakerId") == 701052 and key[2] == "【飞讯】漂泊者"
            completed_key = (key[0], key[1], "【飞讯】???", *key[3:]) if is_rover else key
            if (not match or not key[0] or not key[1] or not key[3]
                    or type(key[4]) is not int or type(key[5]) is not int
                    or line.get("textSource") != "rebuild_v2_flowstate"
                    or match["state"] != "_".join(str(part) for part in key[3:])
                    or int(match["item"]) != line.get("talkIndex")
                    or (key not in completed and completed_key not in completed)):
                continue
            for flow in chapter["flows"]:
                if (flow.get("flowListName"), flow.get("flowId"), flow.get("stateId")) != key[3:]:
                    continue
                for graph in flow.get("talkBranchGraphs", ()):
                    if (graph.get("stateKey") != match["state"]
                            or graph.get("showTalkActionIndex") != int(match["action"])):
                        continue
                    if any(item["index"] == line["talkIndex"] and item.get("talkId") == line.get("talkId")
                           and item.get("textKey") == key[0] and item.get("speakerId") == line.get("speakerId")
                           for item in graph["talkItems"]):
                        paths.setdefault(phone_key, set()).add(node["key"])
    return {key: next(iter(nodes)) for key, nodes in paths.items() if len(nodes) == 1}


def level_play_line_key(line):
    return (handbook_line_key(line), line.get("sourcePath"), line.get("textSource"),
            line.get("talkId"), line.get("talkIndex"), line.get("speakerId"))


def quest_level_play_lines(detail):
    """Locate linear dialogue independently linked to this quest and present in the completed view."""
    quest = detail["questId"]
    nodes = {node["nodeId"]: node for node in detail["taskNodes"]
             if node.get("key") == f'{quest}_{node["nodeId"]}'}
    completed = {handbook_line_key(line) for chapter in detail.get("completedPlotChapters", ())
                 for line in chapter["dialogues"]}
    path_pattern = re.compile(
        r"LevelPlayNodeData:/Data/(?:EnterActions|FinishActions)/\d+/Params -> "
        r"([^:\r\n]+):/\d+/TalkItems/(\d+)/TidTalk"
    )
    found = {}
    for chapter in detail["taskChapters"]:
        if (chapter.get("rebuildV2Source") != "level-play" or chapter.get("ambiguous") is not False
                or chapter.get("candidateQuestIds") != [quest]):
            continue
        level_id = chapter.get("levelPlayId")
        node_id = chapter.get("nodeId")
        if type(level_id) is not int or type(node_id) is not int:
            continue
        if not {"QuestData.Children", "QuestNodeData.EnableLevelPlay"}.issubset(chapter.get("linkSources", ())):
            continue
        if not any(link.get("source") == "QuestData.Children"
                   and re.fullmatch(rf"l_\d+_{level_id}", link.get("token") or "")
                   for link in chapter.get("linkOrders", ())):
            continue
        anchors = set()
        for anchor in chapter.get("anchors", ()):
            node = nodes.get(anchor.get("nodeId"))
            if (anchor.get("source") == "QuestNodeData.EnableLevelPlay" and node
                    and anchor.get("titleKey") in ("", node.get("titleKey"))):
                anchors.add(node["key"])
        if not anchors:
            continue
        linear = {(row.get("flowListName"), row.get("flowId"), row.get("stateId"))
                  for row in (chapter.get("orderEvidence") or {}).get("items", ())
                  if row.get("type") == "flow-state-linear-order" and row.get("strength") == "hard-within-flow"}
        location = (level_id, node_id, tuple(sorted(anchors)))
        for line in chapter["dialogues"]:
            key = handbook_line_key(line)
            match = path_pattern.fullmatch(line.get("sourcePath") or "")
            if (match and line.get("textSource") == "rebuild_v2_flowstate" and key[0] and key[1]
                    and key in completed and key[3:] in linear and match[1] == "_".join(map(str, key[3:]))
                    and int(match[2]) == line.get("talkIndex")):
                found.setdefault(level_play_line_key(line), set()).add(location)
    result = {}
    for key, locations in found.items():
        if len(locations) == 1:
            level_id, node_id, anchors = next(iter(locations))
            result[key] = {"level_play_id": level_id, "node_id": node_id, "quest_nodes": list(anchors)}
    return result


def build(review_path, scene_review_path, mapping_path, collection, manifest_path, manual_path, catalog_path):
    review_bytes = Path(review_path).read_bytes()
    review = json.loads(review_bytes)
    scene_review = json.loads(read_json(scene_review_path))
    mapping = json.loads(read_json(mapping_path))
    story_id = review["story_id"]
    quest_id = review["quest_id"]
    chapter_field = review["chapter_field"]
    gate = review["gate"]
    folder = Path(collection)

    visible, fingerprint = load_inputs(manifest_path, manual_path)
    manifest_bytes = Path(manifest_path).read_bytes()
    if sha(manifest_bytes) != fingerprint["manifest_sha256"]:
        raise ValueError("Manifest changed during scope validation")
    if (not any(entry["id"] == story_id and entry["questId"] == quest_id for entry in visible)
            or json.loads(read_json(folder / "inputs.json")) != fingerprint):
        raise ValueError("Source identity is missing from the pinned collection")
    scope, scope_sha = load_scope()
    source_kind = task_kinds(json.loads(manifest_bytes))[story_id]
    effective_kind = ingestion_kind(story_id, source_kind, scope)
    if effective_kind != review["task_kind"] or effective_kind not in scope["allowed_task_kinds"]:
        raise ValueError("Task is outside the current ingestion scope")
    if gate not in {task["id"] for task in json.loads(read_json(catalog_path))["quests"]
                    if not task.get("unresolved_requires")}:
        raise ValueError("Summary references an unknown or unresolved task gate")
    if (story_id, quest_id, gate) != (str(mapping["story_id"]), str(mapping["quest_id"]), mapping["gate"]):
        raise ValueError("Summary gate does not match the reviewed task mapping")

    event = next((item for item in map(json.loads, read_json(folder / "events.jsonl").splitlines())
                  if item.get("event") == "success" and item.get("id") == story_id), None)
    if event is None:
        raise ValueError("No verified acquisition event for this story")
    with gzip.open(folder / (story_id + ".json.gz"), "rb") as stream:
        raw = stream.read(32 * 1024 * 1024 + 1)
    detail_sha = sha(raw)
    if (event["bytes"] != len(raw) or len(raw) > 32 * 1024 * 1024
            or event["sha256"] != detail_sha
            or mapping["detail_sha256"] != detail_sha
            or scene_review["detail_sha256"] != detail_sha
            or scene_review["story_id"] != story_id
            or scene_review["chapter_source"] != chapter_field):
        raise ValueError("Scene review and local source have different fingerprints")
    validate(raw, story_id, quest_id)
    detail = json.loads(raw)
    chapters = detail[chapter_field]
    handbook = (plot_handbook_paths(detail, allow_linear=review.get("use_linear_plot_handbook") is True)
                if review.get("use_plot_handbook") is True else set())
    phone_paths = quest_phone_message_paths(detail) if review.get("use_quest_phone_messages") is True else {}
    level_play = quest_level_play_lines(detail) if review.get("use_quest_level_play") is True else {}
    audited = {(entry["chapter_index"], entry["dialogue_index"]): entry for entry in scene_review["entries"]}
    review_sha = sha(review_bytes)
    keys = set()
    materials, questions = [], []
    for item in review["items"]:
        key = item["key"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or key in keys:
            raise ValueError("Invalid or duplicate summary key: " + key)
        keys.add(key)
        facets = reviewed_answer_facets(item)
        evidence = []
        for chapter, start, end in item["spans"]:
            if (any(type(number) is not int for number in (chapter, start, end))
                    or not 0 <= chapter < len(chapters)
                    or not 0 <= start <= end < len(chapters[chapter]["dialogues"])):
                raise ValueError("Invalid source span: " + key)
            indices = list(range(start, end + 1))
            corroborations = []
            handbook_paths = set()
            phone_references = {}
            level_play_references = {}
            for index in indices:
                row = audited.get((chapter, index), {})
                if row.get("status") == "published" or (
                        row.get("status") == "new_approved" and row.get("task_nodes")):
                    continue
                line = chapters[chapter]["dialogues"][index]
                path = row.get("handbook_source_path")
                if (row.get("status") == "handbook_mapped" and path == line.get("sourcePath")
                        and (handbook_line_key(line), path) in handbook):
                    handbook_paths.add(path)
                    continue
                path = row.get("phone_source_path")
                phone_node = phone_paths.get(phone_message_line_key(line))
                if (row.get("status") == "phone_mapped" and path == line.get("sourcePath")
                        and phone_node is not None and phone_node == row.get("phone_task_node")):
                    phone_references[path] = phone_node
                    continue
                path = row.get("level_play_source_path")
                level_location = level_play.get(level_play_line_key(line))
                if (row.get("status") == "level_play_mapped" and path == line.get("sourcePath")
                        and level_location is not None and level_location == row.get("level_play_location")):
                    level_play_references[path] = level_location
                    continue
                corroboration = scene_corroboration(row)
                if corroboration is None:
                    raise ValueError(f"Unverified source span for {key}: chapter {chapter}, index {index}")
                if corroboration not in corroborations:
                    corroborations.append(corroboration)
            view_suffix = "" if chapter_field == "displayChapters" else f"-{chapter_field}"
            reference = {
                "story_id": story_id, "quest_id": quest_id,
                "reviewed_reference_id": f"yakita-{story_id}{view_suffix}-c{chapter}-d{start}-{end}",
                "chapter_field": chapter_field, "chapter_index": chapter,
                "chapter_sha256": chapter_sha(chapters[chapter]),
                "detail_sha256": detail_sha, "body_indices": indices,
            }
            if corroborations:
                reference["independent_scene_corroboration"] = corroborations
            if handbook_paths:
                reference["quest_plot_handbook_paths"] = sorted(handbook_paths)
            if phone_references:
                reference["quest_phone_message_paths"] = dict(sorted(phone_references.items()))
            if level_play_references:
                reference["quest_level_play_paths"] = dict(sorted(level_play_references.items()))
            evidence.append(reference)
        source_url = f"{ORIGIN}/api/story-archive/detail/{story_id}"
        visual_evidence = visual_scene_references(detail, detail_sha, chapter_field, item.get("visual_scenes", ()))
        orphan_evidence = orphan_scene_references(detail, detail_sha, item.get("orphan_spans", ()))
        if not evidence and (visual_evidence or orphan_evidence):
            source_url = (visual_evidence or orphan_evidence)[0]["independent_scene_corroboration"][0]["url"]
        evidence.extend(visual_evidence)
        evidence.extend(orphan_evidence)
        if not evidence or not item["text"].strip() or not item["question"].strip():
            raise ValueError("Missing summary, evidence or question: " + key)
        material_id = f"summary-{gate.removeprefix('chapter1-')}-{key}"
        materials.append({
            "id": material_id, "title": item["title"], "section": review["section"], "text": item["text"],
            "source_url": source_url, "source_revision": "unknown",
            "source_task_kind": effective_kind, "summary_review_sha256": review_sha,
            "categories": ["人物经历", "剧情梗概"], "characters": item["characters"], "terms": item["terms"],
            "quests": [gate], "available_after": gate, "required_tasks": [],
            "kind": "summary", "perspective": "reported", "reviewed": True, "review_method": "ai_assisted",
            "source_evidence": evidence,
        })
        if facets:
            materials[-1]["answer_facets"] = facets
        questions.append([gate, item["question"], [material_id]])
    pack = {"schema_version": 1, "note": "独立撰写的剧情梗概，附本地来源定位。", "materials": materials}
    report = {
        "summary_count": len(materials), "source_spans": sum(len(m["source_evidence"]) for m in materials),
        "story_id": story_id, "gate": gate, "detail_sha256": detail_sha, "scope_sha256": scope_sha,
        "review_sha256": review_sha, "database_modified": False,
    }
    visual_count = sum(e.get("visual_scene") is True for m in materials for e in m["source_evidence"])
    if visual_count:
        report["visual_source_spans"] = visual_count
    return pack, questions, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("review", "scene-review", "mapping", "collection", "manifest", "manual-state", "catalog", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    pack, questions, report = build(
        args.review, args.scene_review, args.mapping, args.collection, args.manifest, args.manual_state, args.catalog)
    args.output.mkdir(parents=True, exist_ok=False)
    for name, content in (("materials.json", pack), ("questions.json", questions), ("report.json", report)):
        (args.output / name).write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
