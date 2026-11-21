"""Joint progress, analysis provenance and complete timeline audit boundaries."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from source_sync import SourceCache
from story_store import StoryStore
from tools.apply_timeline_review import timeline_candidates,validate_timeline_review


class TimelineReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        self.cache=SourceCache(root/'cache.sqlite3');self.story=StoryStore(root/'story.sqlite3')
        self.cache.put({'pageid':1,'title':'考据/测试时间线','revision':'7',
                        'wikitext':'=== 时间线卡片 1 ===\n灯塔建成，年代未定。\n=== 时间线卡片 2 ===\n其他事件，出处待查。'},{'时间线'})
        self.report={'status':'complete','scope':'all_current_timeline_cards','candidate_count':2,'results':[]}
        for i,row in enumerate(timeline_candidates(self.cache).values()):
            self.report['results'].append({'id':row['id'],'source_revision':'7',
                'text_sha256':hashlib.sha256(row['text'].encode()).hexdigest(),'decision':'approve' if i==0 else 'hold',
                'review_state':'reviewed','reviewer':'synthetic fixture','reason':'Synthetic audit; not a real game claim.',
                'kind':'analysis','gate':'prologue-1','required_tasks':['chapter1-act1']})
    def tearDown(self):self.temp.cleanup()

    def apply(self,report=None):
        approved,held=validate_timeline_review(self.cache,self.story,report or self.report)
        self.cache.review_many(approved,self.story,withdrawals=held)
        self.story.import_materials(self.cache.reviewed_materials(),replace_source='huiji')
        return approved,held

    def test_analysis_needs_all_joint_tasks_before_model_context(self):
        self.apply();key=self.report['results'][0]['id']
        self.assertEqual(len(self.story.all_materials()),1)
        for selected in (['prologue-1'],['chapter1-act1'],[]):
            self.story.set_confirmed_tasks(selected)
            self.assertEqual(self.story.eligible(),[])
            self.assertEqual(self.story.context('灯塔')['materials'],[])
            if 'chapter1-act1' not in selected:
                with self.assertRaises(ValueError):self.story.scene_preview(key)
                with self.assertRaises(ValueError):self.story.confirm_seen(key)
            else:
                self.story.confirm_seen(key)
                self.assertEqual([m['id'] for m in self.story.eligible()],[key])
                self.assertNotIn('prologue-1',self.story.completed())
        self.story.set_confirmed_tasks(['prologue-1','chapter1-act1'])
        item=self.story.context('灯塔')['materials'][0]
        self.assertEqual(item['kind'],'analysis');self.assertEqual(item['perspective'],'reported')
        self.assertIn('世界观',self.story.eligible()[0]['categories'])

    def test_unread_missing_duplicate_and_changed_records_are_rejected(self):
        reports=[]
        for key,value in (('review_state','not_reviewed'),('text_sha256','0'*64),('source_revision','6'),('kind','source_excerpt')):
            report=copy.deepcopy(self.report);report['results'][0][key]=value;reports.append(report)
        report=copy.deepcopy(self.report);report['results'].pop();reports.append(report)
        report=copy.deepcopy(self.report);report['results'][1]=report['results'][0];reports.append(report)
        for report in reports:
            with self.assertRaises(ValueError):validate_timeline_review(self.cache,self.story,report)
        self.assertEqual(self.cache.reviewed_materials(),[])

    def test_later_hold_retracts_prior_approval_atomically(self):
        self.apply();report=copy.deepcopy(self.report)
        report['results'][0].update(decision='hold',reason='Synthetic newly found unsupported date.')
        self.apply(report)
        self.assertEqual(self.story.all_materials(),[]);self.assertEqual(self.cache.reviewed_materials(),[])

    def test_unknown_or_duplicate_extra_task_is_rejected(self):
        for required in (['unknown'],['prologue-1','prologue-1'],'prologue-1'):
            report=copy.deepcopy(self.report);report['results'][0]['required_tasks']=required
            with self.assertRaises(ValueError):validate_timeline_review(self.cache,self.story,report)

    def test_stale_withdrawal_does_not_partly_publish_approvals(self):
        approved,held=validate_timeline_review(self.cache,self.story,self.report)
        held[0]['text_sha256']='0'*64
        with self.assertRaises(ValueError):self.cache.review_many(approved,self.story,withdrawals=held)
        self.assertEqual(self.cache.reviewed_materials(),[])

    def test_imported_pack_cannot_bypass_joint_tasks_or_scene_confirmation(self):
        self.apply();item=self.story.all_materials()[0]
        for required in (['unknown'],['chapter1-act1','chapter1-act1'],None):
            with self.assertRaises(ValueError):self.story.import_materials([{**item,'required_tasks':required}])
        self.story.set_confirmed_tasks(['prologue-1'])
        with self.story.connect() as db:db.execute('INSERT INTO seen VALUES (?)',(item['id'],))
        self.assertEqual(self.story.eligible(),[])
        self.assertEqual(self.story.confirmed_scenes(),[])


if __name__=='__main__':unittest.main()
