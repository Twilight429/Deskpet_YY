"""Observed subtitles can point to reviewed scene notes without granting progress."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from ocr_scene_locator import INDEX_NAME, dialogue_key, is_scene_question
from plain_dialogue import ChatSession, prepare
from story_store import StoryStore
from test_story_store import material


FIRST = "档案里的这封信记下了东边灯塔的位置。"
SECOND = "明晚涨潮以前，我们必须找到失联的人。"
OTHER = "天亮以后请在北面车站集合，别再走散了。"
NEXT = "先把货物搬到铁路旁的仓库里去。"
QUERY = "刚才谁在说话，他们在谈什么？"


class CurrentSceneTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.store = StoryStore(self.base / "story.sqlite3")
        self.index = self.base / INDEX_NAME
        scenes = [
            ["100", "scene-one", "灯塔调查", [[2, dialogue_key(FIRST)], [3, dialogue_key(SECOND)]]],
            ["100", "scene-two", "北面车站", [[0, dialogue_key(OTHER)], [1, dialogue_key(NEXT)]]],
        ]
        with gzip.open(self.index, "wt", encoding="utf-8") as f:
            json.dump({"schema_version": 1, "scenes": scenes}, f, ensure_ascii=False)
        gate = "chapter1-act5"
        self.store.import_materials([
            material("unrelated"),
            material("correct", gate, source_evidence=[self.evidence("scene-one", [2, 3])]),
            material("different-scene", gate, source_evidence=[self.evidence("scene-two", [0, 1])]),
            material("unseen-lines", gate, source_evidence=[self.evidence("scene-one", [19])]),
            material("different-revision", gate, source_evidence=[self.evidence("old-digest", [2, 3])]),
            material("not-yet-unlocked", "chapter1-act6", source_evidence=[self.evidence("scene-one", [2, 3])]),
        ])

    @staticmethod
    def evidence(fingerprint, indices):
        return {"story_id": "100", "chapter_field": "displayChapters", "chapter_sha256": fingerprint,
                "body_indices": indices}

    def append(self, *captions, now=None):
        for text in captions:
            self.store.append_subtitle(text, speaker="识别错的名字", now=now, new_occurrence=True)

    def test_fuzzy_and_truncated_lines_attach_only_observed_approved_scene(self):
        self.store.set_completed("chapter1-act5")
        self.append(FIRST.replace("灯塔", "灯搭"), "明晚涨潮以前我们必须找到失联")
        context = self.store.context(QUERY)
        self.assertEqual(context["current_scene"], "灯塔调查")
        self.assertEqual(context["current_scene_task"], self.store.quests["chapter1-act5"]["label"])
        self.assertEqual([m["id"] for m in context["materials"]], ["correct"])
        self.assertEqual(len(context["subtitles"]), 2)
        self.assertEqual(self.store.completed_id, "chapter1-act5")

    def test_locked_scene_has_raw_subtitles_without_scene_title_or_materials(self):
        self.store.set_completed("chapter1-act4")
        self.append(FIRST, SECOND)
        self.store.confirm_seen("correct")
        system = prepare(ChatSession(self.store), QUERY).messages[0]["content"]
        self.assertNotIn("灯塔调查", system)
        context = self.store.context(QUERY)
        self.assertNotIn("current_scene", context)
        self.assertNotIn("current_scene_task", context)
        self.assertEqual(context["materials"], [])
        self.assertEqual(len(context["subtitles"]), 2)
        self.assertEqual(self.store.completed_id, "chapter1-act4")

    def test_repeated_line_and_a_new_scene_without_enough_lines_abstain(self):
        self.store.set_completed("chapter1-act5")
        self.append(FIRST, FIRST, "000")
        self.assertEqual(self.store.context(QUERY)["materials"], [])
        self.append(SECOND, OTHER)
        self.assertEqual(self.store.context(QUERY)["materials"], [])
        self.append(NEXT)
        context = self.store.context(QUERY)
        self.assertEqual([m["id"] for m in context["materials"]], ["different-scene"])
        self.assertEqual([row["text"] for row in context["subtitles"]], [OTHER, NEXT])

    def test_stale_or_missing_index_only_uses_recent_screen_text(self):
        self.store.set_completed("chapter1-act5")
        self.append(FIRST, SECOND, now=time.time()-100)
        self.assertEqual(self.store.context(QUERY)["subtitles"], [])
        self.index.write_bytes(b"invalid index")
        self.append(FIRST, SECOND)
        context = self.store.context(QUERY)
        self.assertEqual(context["materials"], [])
        self.assertEqual(len(context["subtitles"]), 2)

    def test_no_effect_on_unrelated_queries(self):
        self.store.set_completed("chapter1-act5")
        self.append(FIRST, SECOND)
        self.assertFalse(is_scene_question("灯塔修理得怎样？"))
        self.assertNotIn("current_scene", self.store.context("灯塔修理得怎样？"))
        for question in (QUERY, "刚才他们在聊什么", "秧秧，这是什么剧情？", "这句话是什么意思？"):
            with self.subTest(question=question):
                self.assertTrue(is_scene_question(question))
