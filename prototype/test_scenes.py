"""Explicit scene confirmations must never become whole-quest completion."""
import json
from pathlib import Path
import tempfile
import unittest

from story_store import StoryStore
from test_story_store import material


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='scenes-check-',dir=Path(__file__).parent)
        self.base=Path(self.temp.name);self.store=StoryStore(self.base/'story.sqlite3')
        self.items=[material('one','chapter1-act5'),material('two','chapter1-act5',text='另一段灯塔故事，尚未看到。'),
                    material('later','chapter1-act6'),material('draft','chapter1-act5',reviewed=False),
                    material('beta','chapter1-act5',categories=['内测设定'])]
        self.store.import_materials(self.items);self.store.set_completed('chapter1-act4')
    def tearDown(self):self.temp.cleanup()
    def test_candidate_metadata_never_enters_ordinary_context_or_unlocks_progress(self):
        candidates=self.store.scene_candidates('灯塔')
        self.assertEqual({m['id'] for m in candidates},{'one','two'})
        self.assertTrue(all('text' not in m and 'fingerprint' in m for m in candidates))
        self.assertEqual(self.store.context('灯塔')['materials'],[])
        self.assertEqual(self.store.completed_id,'chapter1-act4')
    def test_confirmation_matches_snapshot_and_opens_only_one_fragment(self):
        selected=next(m for m in self.store.scene_candidates('灯塔') if m['id']=='one')
        self.store.confirm_seen(selected['id'],selected['fingerprint'])
        self.assertEqual({m['id'] for m in self.store.eligible()},{'one'})
        self.assertEqual(self.store.completed_id,'chapter1-act4')
        self.assertNotIn('chapter1-act5',self.store.completed())
        self.assertEqual([m['id'] for m in self.store.confirmed_scenes()],['one'])
        self.assertEqual([m['id'] for m in self.store.scene_candidates('灯塔')],['two'])
    def test_preview_is_explicit_and_does_not_confirm(self):
        selected=self.store.scene_candidates('灯塔')[0]
        self.assertIn('灯塔',self.store.scene_preview(selected['id'],selected['fingerprint']))
        self.assertEqual(self.store.confirmed_scenes(),[])
        self.assertEqual(self.store.eligible(),[])
    def test_stale_selection_cannot_confirm_or_preview_replaced_text(self):
        selected=next(m for m in self.store.scene_candidates('灯塔') if m['id']=='one')
        self.store.import_materials([material('one','chapter1-act5',text='新版本包含新的信息。')])
        with self.assertRaisesRegex(ValueError,'更新'):self.store.confirm_seen('one',selected['fingerprint'])
        with self.assertRaisesRegex(ValueError,'更新'):self.store.scene_preview('one',selected['fingerprint'])
        self.assertEqual(self.store.eligible(),[])
    def test_unreviewed_beta_and_unmet_prerequisites_cannot_be_confirmed_or_previewed(self):
        for key in ('draft','beta','later','missing'):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):self.store.confirm_seen(key)
                with self.assertRaises(ValueError):self.store.scene_preview(key)
    def test_rollback_invalidates_saved_candidate_even_if_material_did_not_change(self):
        selected=self.store.scene_candidates('灯塔')[0];self.store.set_completed('chapter1-act3')
        with self.assertRaises(ValueError):self.store.confirm_seen(selected['id'],selected['fingerprint'])
        self.assertEqual(self.store.scene_candidates('灯塔'),[])
    def test_revoke_removes_only_the_chosen_confirmation_and_persists(self):
        self.store.confirm_seen('one');self.store.confirm_seen('two')
        self.assertTrue(self.store.unconfirm_seen('one'));self.assertFalse(self.store.unconfirm_seen('one'))
        restored=StoryStore(self.store.path)
        self.assertEqual({m['id'] for m in restored.eligible()},{'two'})
        self.assertEqual(restored.completed_id,'chapter1-act4')
    def test_import_replacement_revokes_confirmation(self):
        self.store.confirm_seen('one')
        self.store.import_materials([material('one','chapter1-act5',text='灯塔的第二版资料。')])
        self.assertEqual(self.store.confirmed_scenes(),[])
        self.assertEqual(self.store.eligible(),[])
    def test_skip_mode_does_not_treat_absent_prerequisites_as_seen(self):
        self.store.set_completed('chapter1-act3',include_prerequisites=False)
        self.assertEqual(self.store.scene_candidates('灯塔'),[])

    def test_unresolved_source_prerequisites_require_explicit_task_completion(self):
        self.store.quests['chapter1-act5']['unresolved_requires']=['危行任务/来源自循环']
        self.assertEqual(self.store.scene_candidates('灯塔'),[])
        with self.assertRaises(ValueError):self.store.scene_preview('one')
        with self.assertRaises(ValueError):self.store.confirm_seen('one')
        with self.store.connect() as db:db.execute("INSERT INTO seen VALUES ('one')")
        self.assertEqual(self.store.eligible(),[])
        self.store.set_confirmed_tasks(['chapter1-act5'])
        self.assertEqual({m['id'] for m in self.store.eligible()},{'one','two'})


if __name__=='__main__':unittest.main()
