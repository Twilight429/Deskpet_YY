"""Non-contiguous progress selections must not infer unseen quest completion."""
import json
from pathlib import Path
import tempfile
import unittest

from story_store import StoryStore
from test_story_store import material


class CustomProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='custom-progress-check-',dir=Path(__file__).parent)
        self.base=Path(self.temp.name);self.store=StoryStore(self.base/'story.sqlite3')
        self.store.import_materials([material('early','prologue-1'),material('middle','chapter1-act2'),material('late','chapter1-act5')])
    def tearDown(self):self.temp.cleanup()
    def test_only_checked_tasks_unlock_despite_chronological_holes(self):
        self.store.set_confirmed_tasks({'prologue-1','chapter1-act5'})
        self.assertEqual(self.store.completed(),{'prologue-1','chapter1-act5'})
        self.assertEqual({m['id'] for m in self.store.eligible()},{'early','late'})
        self.assertFalse(self.store.includes_prerequisites)
    def test_selected_set_survives_restart(self):
        self.store.set_confirmed_tasks(['chapter1-act5'])
        restored=StoryStore(self.store.path)
        self.assertEqual(restored.completed(),{'chapter1-act5'})
        self.assertEqual(restored.progress_mode,'custom');self.assertIn('1 项',restored.progress_label)
    def test_unknown_tasks_and_inconsistent_anchor_are_rejected_without_mutation(self):
        self.store.set_confirmed_tasks(['prologue-1']);self.store.append_subtitle('仍应保留的字幕')
        for selected,anchor in ((['prologue-1','unknown'],None),(['prologue-1'],'chapter1-act5')):
            with self.assertRaises(ValueError):self.store.set_confirmed_tasks(selected,anchor)
        self.assertEqual(self.store.completed(),{'prologue-1'});self.assertEqual(len(self.store.recent_subtitles()),1)
    def test_change_clears_scene_confirmations_and_recent_subtitles(self):
        self.store.set_completed('chapter1-act4');self.store.confirm_seen('late');self.store.append_subtitle('旧的上下文')
        self.store.set_confirmed_tasks(['prologue-1'])
        self.assertEqual(self.store.confirmed_scenes(),[]);self.assertEqual(self.store.recent_subtitles(),[])
    def test_normal_dropdown_mode_can_replace_custom_progress(self):
        self.store.set_confirmed_tasks(['chapter1-act5']);self.store.set_completed('prologue-2')
        self.assertEqual(self.store.completed(),{'prologue-1','prologue-2'})
        self.assertEqual(self.store.progress_mode,'chain')
    def test_catalog_extension_preserves_explicit_selections(self):
        self.store.set_confirmed_tasks(['prologue-1','chapter1-act5'],anchor_id='chapter1-act5')
        catalog=json.loads(json.dumps(self.store.catalog))
        catalog['quests'].append({'id':'test-extra','label':'合成扩展任务','requires':['chapter1-act6']})
        path=self.base/'incoming.json';path.write_text(json.dumps(catalog),encoding='utf-8')
        self.store.import_catalog(path)
        self.assertEqual(self.store.completed(),{'prologue-1','chapter1-act5'})
        self.assertEqual(self.store.completed_id,'chapter1-act5');self.assertEqual(self.store.progress_mode,'custom')
    def test_empty_custom_selection_unlocks_nothing(self):
        self.store.set_confirmed_tasks([])
        self.assertEqual(self.store.completed(),set());self.assertEqual(self.store.eligible(),[])
        self.assertIn('0 项',self.store.progress_label)


if __name__=='__main__':unittest.main()
