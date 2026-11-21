import json
from pathlib import Path
import tempfile
import unittest
from story_store import StoryStore


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='catalog-test-')
        self.base=Path(self.temp.name);self.story=StoryStore(self.base/'story.sqlite3')
        self.catalog=json.loads(json.dumps(self.story.catalog));self.path=self.base/'incoming.json'
    def tearDown(self):self.temp.cleanup()
    def save(self):self.path.write_text(json.dumps(self.catalog,ensure_ascii=False),encoding='utf-8')
    def test_extension_persists_and_remains_locked(self):
        self.catalog['quests'].append({'id':'test-next','label':'测试扩展章节','requires':['chapter1-act6']});self.save()
        self.story.set_completed('chapter1-act5');self.story.append_subtitle('旧片段')
        self.assertEqual(self.story.import_catalog(self.path),len(self.catalog['quests']))
        reloaded=StoryStore(self.base/'story.sqlite3');self.assertIn('test-next',reloaded.quests)
        self.assertNotIn('test-next',reloaded.completed());self.assertEqual(reloaded.recent_subtitles(),[])
    def test_cycles_and_unknown_dependencies_are_rejected_atomically(self):
        for deps in (['chapter1-act6'],['unknown']):
            self.catalog['quests'][0]['requires']=deps;self.save()
            with self.assertRaises(ValueError):self.story.import_catalog(self.path)
            self.assertFalse(self.story.catalog_file.exists())
    def test_existing_ids_cannot_disappear(self):
        self.catalog['quests'].pop();self.save()
        with self.assertRaises(ValueError):self.story.import_catalog(self.path)
    def test_duplicate_ids_and_labels_are_rejected(self):
        self.catalog['quests'].append(self.catalog['quests'][0]);self.save()
        with self.assertRaises(ValueError):self.story.import_catalog(self.path)
    def test_skip_mode_does_not_assume_previous_chapters_seen(self):
        self.story.set_completed('chapter1-act5',include_prerequisites=False)
        self.assertEqual(self.story.completed(),{'chapter1-act5'})
        self.assertFalse(self.story.includes_prerequisites)
        self.assertEqual(StoryStore(self.base/'story.sqlite3').completed(),{'chapter1-act5'})


if __name__=='__main__':unittest.main()
