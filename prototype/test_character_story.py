"""Character chapters must keep their source gates in the list and in chat."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from character_story import TIMELINES, recap_character
from plain_dialogue import ChatSession, commit, prepare
from story_store import RESOURCES, StoryStore
from test_story_store import material


class CharacterStoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = StoryStore(Path(folder.name) / "story.sqlite3")
        self.store.import_materials([
            material("first", characters=["秧秧"]),
            material("late-a", "chapter1-act5", characters=["秧秧"]),
            material("late-b", "chapter1-act5", characters=["秧秧"]),
            material("other", "chapter1-act1", characters=["爱弥斯"],
                     required_tasks=["prologue-2"]),
        ])
        sources = {item["id"]: self.store.scene_fingerprint(item) for item in self.store.all_materials()}
        timelines = {
            "秧秧": [
                {"title": "早期", "summary": "早期经历", "sources": {"first": sources["first"]}},
                {"title": "后期", "summary": "第二次调查的详情",
                 "sources": {key: sources[key] for key in ("late-a", "late-b")}},
            ],
            "爱弥斯": [
                {"title": "往事", "summary": "较晚揭晓的往事", "sources": {"other": sources["other"]}},
            ],
        }
        override = patch.dict(TIMELINES, timelines, clear=True)
        override.start()
        self.addCleanup(override.stop)

    def titles(self, character="秧秧"):
        return [event["title"] for event in self.store.character_timeline(character)]

    def test_reveal_order_and_progress_rollback(self):
        self.assertEqual(self.titles(), [])
        self.store.set_completed("chapter1-act5")
        self.assertEqual(self.titles(), ["早期", "后期"])
        self.store.set_completed("prologue-1")
        self.assertEqual(self.titles(), ["早期"])
        self.assertEqual(self.titles("爱弥斯"), [])

    def test_jump_and_manual_confirmation_only_show_accessible_events(self):
        self.store.set_completed("chapter1-act5", include_prerequisites=False)
        self.assertEqual(self.titles(), ["后期"])
        self.store.set_confirmed_tasks(["chapter1-act1"])
        self.assertEqual(self.titles("爱弥斯"), [])
        self.store.set_confirmed_tasks(["prologue-2", "chapter1-act1"])
        self.assertEqual(self.titles("爱弥斯"), ["往事"])
        self.assertEqual(self.titles(), [])

    def test_a_single_read_fragment_does_not_unlock_a_multi_source_event(self):
        self.store.set_completed("chapter1-act4")
        self.store.confirm_seen("late-a")
        self.assertEqual(self.titles(), ["早期"])
        self.store.confirm_seen("late-b")
        self.assertEqual(self.titles(), ["早期", "后期"])
        self.store.unconfirm_seen("late-a")
        self.assertEqual(self.titles(), ["早期"])

    def test_changed_source_removes_the_event_even_at_same_progress(self):
        self.store.set_completed("chapter1-act5")
        self.store.import_materials([
            material("late-b", "chapter1-act5", characters=["秧秧"], text="修订过的内容。"),
        ])
        self.assertEqual(self.titles(), ["早期"])

    def test_recap_is_local_and_rebuilt_after_a_progress_change(self):
        session = ChatSession(self.store)
        self.store.set_completed("chapter1-act5")
        active = prepare(session, "回顾一下秧秧的经历")
        self.assertEqual(active.messages, [])
        self.assertIn("第二次调查的详情", active.local_reply)
        self.store.set_completed("prologue-1")
        session.reset_chat()
        fresh = prepare(session, "秧秧一路经历了什么？")
        self.assertIn("早期经历", fresh.local_reply)
        self.assertNotIn("第二次调查的详情", fresh.local_reply)
        self.assertFalse(commit(session, active, active.local_reply))
        ordinary = prepare(session, "秧秧为什么去查失踪案？")
        self.assertIsNone(ordinary.local_reply)
        self.assertTrue(ordinary.messages)

    def test_recap_intent_accepts_character_aliases_without_capturing_specific_questions(self):
        for question, character in (
            ("秧秧，给我讲讲 Aemeath 的故事。", "爱弥斯"),
            ("把爱弥斯从出场到现在的剧情串起来", "爱弥斯"),
            ("按我的进度回顾秧秧的剧情", "秧秧"),
            ("Yangyang的剧情线", "秧秧"),
            ("帮我串一下爱弥斯的剧情", "爱弥斯"),
            ("我想回顾一下爱弥斯的经历", "爱弥斯"),
            ("串起秧秧跨章节的经历", "秧秧"),
            ("根据我的主线进度把爱弥斯的剧情串一下", "爱弥斯"),
        ):
            with self.subTest(question=question):
                self.assertEqual(recap_character(question), character)
        for question in ("爱弥斯为什么去渐湖？", "回顾秧秧在玄方的经历", "秧秧和爱弥斯的关系"):
            with self.subTest(question=question):
                self.assertIsNone(recap_character(question))


class BundledCharacterStoryTests(unittest.TestCase):
    def test_bundled_pack_replays_without_an_existing_database(self):
        with TemporaryDirectory() as folder:
            store = StoryStore(Path(folder) / "story.sqlite3")
            self.assertEqual(store.import_pack(RESOURCES / "pilots" / "character_recaps.json"), 31)
            self.assertEqual(store.character_timeline("秧秧"), [])
            self.assertEqual(store.character_timeline("爱弥斯"), [])
            store.set_completed("main-119000001")
            self.assertEqual(len(store.character_timeline("秧秧")), 10)
            self.assertEqual(len(store.character_timeline("爱弥斯")), 8)
