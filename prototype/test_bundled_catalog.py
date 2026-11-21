"""Check current source-backed menu and the actual branch used for progress."""
from pathlib import Path
import tempfile
import unittest
from story_store import StoryStore
from test_story_store import material


class BundledCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=StoryStore(Path(self.temp.name)/'story.sqlite3')
        self.by_title={q['source_title']:q for q in self.store.catalog['quests']}
    def tearDown(self):self.temp.cleanup()

    def test_main_menu_has_verified_source_entries_and_preserves_original_ids(self):
        self.assertEqual(len(self.store.quests),63)
        self.assertEqual(sum(q['kind']=='潮汐任务' for q in self.store.quests.values()),46)
        for key in ('prologue-1','prologue-2',*(f'chapter1-act{i}' for i in range(1,7))):
            self.assertIn(key,self.store.quests)
        self.assertEqual(self.store.quests['chapter1-act5']['source_title'],'潮汐任务/欲知天将雨')
        for q in self.store.quests.values():
            if q['source'].get('type')=='official_announcement':
                self.assertTrue(q['source']['url'].startswith('https://wutheringwaves.kurogames.com/'))
                self.assertTrue(q['dependency_evidence']['records'])
                continue
            self.assertTrue(q['source']['revision'].isdecimal())
            self.assertEqual(len(q['source']['sha256']),64)

    def test_bouquet_link_uses_its_own_confirmed_progress(self):
        q=self.by_title['潮汐任务/予以明日的花束']
        previous=self.by_title['潮汐任务/梦枢心相由心生']
        self.assertEqual(q['requires'],[previous['id']])
        self.assertEqual([r['predecessor_quest_id'] for r in q['dependency_evidence']['records']],
                         [q['dependency_evidence']['predecessor_quest_id'],q['dependency_evidence']['records'][0]['quest_id']])
        self.store.import_materials([material('new-act',q['id']),material('previous',previous['id'])])
        self.store.set_completed(previous['id'])
        self.assertEqual({m['id'] for m in self.store.eligible()},{'previous'})
        self.store.set_completed(q['id'])
        self.assertEqual({m['id'] for m in self.store.eligible()},{'previous','new-act'})
        self.store.set_confirmed_tasks([q['id']],q['id'])
        self.assertEqual({m['id'] for m in self.store.eligible()},{'new-act'})

    def test_source_branch_to_act_twelve_does_not_unlock_other_second_chapter_acts(self):
        branch=self.by_title['潮汐任务/曙光停摆于荒地之上']
        prologue=self.by_title['潮汐任务/如一叶小舟穿行于茫茫海洋']
        skipped=self.by_title['潮汐任务/暗潮将映的黎明']
        self.assertEqual(branch['requires'],[prologue['id']])
        self.store.import_materials([material('branch',branch['id']),material('skipped',skipped['id'])])
        self.store.set_completed(branch['id'])
        self.assertIn(prologue['id'],self.store.completed())
        self.assertNotIn(skipped['id'],self.store.completed())
        self.assertEqual({m['id'] for m in self.store.eligible()},{'branch'})

    def test_actual_bridge_pages_close_explicit_prerequisite_gaps(self):
        bridge=self.by_title['潮汐任务/行路遇新知']
        following=self.by_title['潮汐任务/往岁乘霄醒惊蛰']
        self.assertEqual(bridge['requires'],['chapter1-act6'])
        self.assertEqual(following['requires'],[bridge['id']])
        second=self.by_title['潮汐任务/愿系铃中·续']
        after=self.by_title['潮汐任务/在熔解的夜空下']
        self.assertEqual(after['requires'],[second['id']])

    def test_source_self_reference_requires_manual_completion_for_its_material(self):
        q=self.by_title['危行任务/叶落无声']
        self.assertEqual(q['unresolved_requires'],['危行任务/叶落无声'])
        self.store.import_materials([material('problem',q['id'])])
        self.assertEqual(self.store.scene_candidates('灯塔'),[])
        with self.assertRaises(ValueError):self.store.scene_preview('problem')
        self.store.set_confirmed_tasks([q['id']])
        self.assertEqual([m['id'] for m in self.store.eligible()],['problem'])


if __name__=='__main__':unittest.main()
