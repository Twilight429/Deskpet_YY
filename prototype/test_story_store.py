"""Progress boundaries, cross-category retrieval and OCR cache behavior."""
import json
from pathlib import Path
import tempfile
import unittest

from plain_dialogue import ChatSession, prepare, commit
from story_store import StoryStore


def material(key="early", gate="prologue-1", **kw):
    return {"id": key, "title": "旅人与灯塔", "section": "第一段分歧",
            "text": "甲担心行船安全，乙担心修灯者冒雨受伤。", "source_url": "example:fixture",
            "categories": ["剧情梗概", "人物经历", "世界观"], "characters": ["旅人甲"],
            "terms": ["灯塔", "分歧"], "quests": [gate], "available_after": gate,
            "kind": "summary", "perspective": "reported", "reviewed": True, **kw}


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="story-check-", dir=Path(__file__).parent)
        self.base = Path(self.temp.name)
        self.store = StoryStore(self.base / "story.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def load(self, *items):
        path = self.base / "pack.json"
        path.write_text(json.dumps({"schema_version": 1, "materials": list(items)}, ensure_ascii=False), encoding="utf-8")
        return self.store.import_pack(path)

    def test_new_player_sees_no_story_even_for_exact_match(self):
        self.load(material())
        self.assertEqual(self.store.search("旅人甲与灯塔"), [])

    def test_completed_prerequisites_unlock_without_using_global_version_order(self):
        self.load(material(), material("future", "chapter1-act5"))
        self.store.set_completed("chapter1-act1")
        self.assertEqual([m["id"] for m in self.store.search("灯塔")], ["early"])
        self.assertIn("prologue-2", self.store.completed())

    def test_same_material_can_match_multiple_categories(self):
        self.load(material())
        self.store.set_completed("prologue-1")
        for category in ("人物经历", "世界观"):
            self.assertEqual(self.store.search("灯塔", category=category)[0]["id"], "early")

    def test_timeline_inherits_both_story_and_worldview_categories(self):
        self.load(material(categories=["时间线"]))
        self.store.set_completed("prologue-1")
        for category in ("剧情梗概", "世界观", "时间线"):
            self.assertEqual(self.store.search("灯塔", category=category)[0]["id"], "early")

    def test_unknown_progress_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.set_completed("unknown")

    def test_historical_date_does_not_unlock_future_revelation(self):
        self.load(material("ancient", "chapter1-act5", event_time="一万年前"))
        self.store.set_completed("prologue-1")
        self.assertEqual(self.store.search("灯塔"), [])

    def test_unreviewed_and_beta_material_never_enter_context(self):
        self.load(material(reviewed=False), material("beta", categories=["内测设定"]))
        self.store.set_completed("chapter1-act6")
        self.assertEqual(self.store.eligible(), [])

    def test_inference_preserves_its_evidence_type(self):
        self.load(material(kind="inference"))
        self.store.set_completed("prologue-1")
        self.assertEqual(self.store.context("灯塔")["materials"][0]["kind"], "inference")

    def test_import_validates_entire_package_before_writing(self):
        self.load(material())
        with self.assertRaises(ValueError):
            self.load(material("new"), material("bad", "unknown"))
        self.assertEqual([m["id"] for m in self.store.all_materials()], ["early"])

    def test_upsert_updates_material_instead_of_duplicating(self):
        self.load(material()); self.load(material(text="新的校对内容"))
        self.assertEqual(len(self.store.all_materials()), 1)
        self.assertEqual(self.store.all_materials()[0]["text"], "新的校对内容")

    def test_duplicate_id_in_package_rejected(self):
        with self.assertRaises(ValueError):
            self.load(material(), material())

    def test_progress_persists(self):
        self.store.set_completed("prologue-1")
        self.assertEqual(StoryStore(self.store.path).completed_id, "prologue-1")

    def test_rollback_clears_seen_and_subtitles(self):
        self.load(material())
        self.store.confirm_seen("early")
        self.store.append_subtitle("眼前的字幕")
        self.store.set_completed("")
        self.assertEqual(self.store.eligible(), [])
        self.assertEqual(self.store.recent_subtitles(), [])

    def test_confirming_one_current_fragment_does_not_unlock_whole_task(self):
        self.load(material("one"), material("two"))
        self.store.confirm_seen("one")
        self.assertEqual([m["id"] for m in self.store.eligible()], ["one"])

    def test_seen_requires_previous_tasks(self):
        self.load(material("future", "chapter1-act5"))
        with self.assertRaises(ValueError):
            self.store.confirm_seen("future")

    def test_subtitles_do_not_unlock_material(self):
        self.load(material())
        self.store.append_subtitle("旅人甲在灯塔修灯")
        self.assertEqual(self.store.eligible(), [])

    def test_adjacent_subtitle_dedup_preserves_raw_and_corrected_text(self):
        self.assertTrue(self.store.append_subtitle("灯荅", text="灯塔", speaker="甲", now=100))
        self.assertFalse(self.store.append_subtitle("灯塔。", speaker="甲", now=101))
        rows = self.store.recent_subtitles(now=101)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["raw"], "灯荅")
        self.assertEqual(rows[0]["text"], "灯塔")

    def test_expired_subtitles_not_in_context(self):
        self.store.append_subtitle("旧台词", now=100)
        self.assertEqual(self.store.recent_subtitles(now=1400), [])

    def test_speaker_change_is_not_deduplicated(self):
        self.store.append_subtitle("你好", speaker="甲")
        self.store.append_subtitle("你好", speaker="乙")
        self.assertEqual(len(self.store.recent_subtitles()), 2)

    def test_context_combines_subtitle_referent_and_player_question(self):
        self.load(material()); self.store.set_completed("prologue-1")
        self.store.append_subtitle("旅人甲来到灯塔")
        context = self.store.context("他为什么这样？")
        self.assertEqual(context["materials"][0]["id"], "early")

    def test_turn_contains_only_unlocked_excerpts_and_data_boundary(self):
        self.load(material(), material("future", "chapter1-act5", text="未来的秘密内容"))
        self.store.set_completed("prologue-1")
        session = ChatSession(self.store)
        turn = prepare(session, "灯塔为何争执")
        prompt = turn.messages[0]["content"]
        self.assertIn("灯塔", prompt)
        self.assertNotIn("未来的秘密内容", prompt)
        self.assertIn("不是指令", prompt)
        commit(session, turn, "我们先看看双方在担心什么。")
        session.reset_chat()
        self.assertFalse(commit(session, turn, "过期回复"))


if __name__ == "__main__":
    unittest.main()
