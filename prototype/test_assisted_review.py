"""Incomplete or stale AI review must never silently publish story material."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from source_sync import SourceCache
from story_store import StoryStore
from tools.apply_story_review import heading_candidates,validate_review


class AssistedReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        self.cache=SourceCache(root/'cache.sqlite3');self.story=StoryStore(root/'story.sqlite3')
        for number in (1,2):
            self.cache.put({'pageid':number,'title':f'测试人物{number}/经历','revision':'7',
                            'wikitext':f'== 欲知天将雨 ==\n人物{number}寻找信标。'}, {'人物经历'})
        self.report={'status':'complete','candidate_count':2,'results':[]}
        for key,(row,gate) in heading_candidates(self.cache,self.story).items():
            self.report['results'].append({'id':key,'suggested_gate_id':gate,'source_revision':row['revision'],
                'text_sha256':hashlib.sha256(row['text'].encode()).hexdigest(),
                'decision':'approve','review_state':'reviewed','reviewer':'synthetic test fixture',
                'reason':'Synthetic same-task excerpt without later events.'})
    def tearDown(self):self.temp.cleanup()

    def test_complete_review_can_be_imported_but_does_not_complete_player_quests(self):
        approvals,held=validate_review(self.cache,self.story,self.report)
        self.assertEqual(held,[]);self.assertEqual(self.cache.review_many(approvals,self.story),2)
        self.story.import_materials(self.cache.reviewed_materials(),replace_source='huiji')
        self.assertEqual(len(self.story.all_materials()),2)
        self.assertTrue(all(m['review_method']=='ai_assisted' and '人物经历' in m['categories'] for m in self.story.all_materials()))
        self.assertEqual(self.story.completed(),set());self.assertEqual(self.story.eligible(),[])
        self.story.set_completed('chapter1-act5',include_prerequisites=False)
        self.assertEqual(len(self.story.eligible()),2)

    def test_incomplete_missing_duplicate_or_unread_records_fail_without_approval(self):
        reports=[]
        for key,value in (('status','incomplete'),('candidate_count',1)):
            report=copy.deepcopy(self.report);report[key]=value;reports.append(report)
        report=copy.deepcopy(self.report);report['results'].pop();reports.append(report)
        report=copy.deepcopy(self.report);report['results'][1]=report['results'][0];reports.append(report)
        report=copy.deepcopy(self.report);report['results'][0]['review_state']='not_reviewed';reports.append(report)
        for report in reports:
            with self.assertRaises(ValueError):validate_review(self.cache,self.story,report)
        self.assertEqual(self.cache.reviewed_materials(),[])

    def test_changed_text_revision_or_gate_rejects_old_decision(self):
        for key,value in (('text_sha256','0'*64),('source_revision','6'),('suggested_gate_id','chapter1-act6')):
            report=copy.deepcopy(self.report);report['results'][0][key]=value
            with self.assertRaises(ValueError):validate_review(self.cache,self.story,report)
        self.assertEqual(self.cache.reviewed_materials(),[])

    def test_batch_is_atomic_when_the_last_record_is_stale_or_unknown(self):
        approvals,_=validate_review(self.cache,self.story,self.report)
        for key,value in (('source_revision','old'),('gate','unknown')):
            batch=copy.deepcopy(approvals);batch[-1][key]=value
            with self.assertRaises(ValueError):self.cache.review_many(batch,self.story)
            self.assertEqual(self.cache.reviewed_materials(),[])

    def test_policy_holds_cannot_replace_reading_ordinary_text(self):
        report=copy.deepcopy(self.report)
        report['results'][0].update(decision='hold',review_state='policy_hold')
        with self.assertRaises(ValueError):validate_review(self.cache,self.story,report)
        report['results'][0]['review_state']='reviewed'
        approvals,held=validate_review(self.cache,self.story,report)
        self.assertEqual((len(approvals),len(held)),(1,1))

    def test_beta_content_cannot_be_batch_approved(self):
        approvals,_=validate_review(self.cache,self.story,self.report)
        self.cache.update_categories('测试人物2/经历',{'内测设定'})
        with self.assertRaises(ValueError):self.cache.review_many(approvals,self.story)
        self.assertEqual(self.cache.reviewed_materials(),[])

    def test_unknown_templates_require_policy_hold_and_cannot_bypass_batch_checks(self):
        self.cache.put({'pageid':3,'title':'待展开人物/经历','revision':'8',
                        'wikitext':'== 欲知天将雨 ==\n{{未知|有意义的正文}}'}, {'人物经历'})
        key,(row,gate)=next((key,value) for key,value in heading_candidates(self.cache,self.story).items()
                           if value[0]['title']=='待展开人物/经历')
        item={'id':key,'suggested_gate_id':gate,'source_revision':'8',
              'text_sha256':hashlib.sha256(row['text'].encode()).hexdigest(),
              'decision':'approve','review_state':'reviewed','reviewer':'test fixture','reason':'Test unknown projection'}
        report=copy.deepcopy(self.report);report['candidate_count']=3;report['results'].append(item)
        with self.assertRaises(ValueError):validate_review(self.cache,self.story,report)
        with self.assertRaises(ValueError):self.cache.review_many([{**item,'gate':gate}],self.story)
        item.update(decision='hold',review_state='policy_hold')
        approvals,held=validate_review(self.cache,self.story,report)
        self.assertEqual((len(approvals),len(held)),(2,1))

    def test_known_new_revision_rejects_even_same_text_old_review_report(self):
        self.cache.note_revision('测试人物1/经历',1,'8')
        with self.assertRaisesRegex(ValueError,'来源已经确认有更新'):validate_review(self.cache,self.story,self.report)
        self.assertEqual(self.cache.reviewed_materials(),[])

    def test_unresolved_note_cannot_be_batch_approved(self):
        self.cache.put({'pageid':1,'title':'测试人物1/经历','revision':'8',
                        'wikitext':'== 欲知天将雨 ==\n正文<ref name="missing"/>'},{'人物经历'})
        report=copy.deepcopy(self.report)
        item=next(r for r in report['results'] if r['id'].startswith('huiji-1-'))
        row=next(r for r in self.cache.list_chunks() if r['pageid']==1)
        self.assertEqual(row['warning'],'needs_reference_review')
        item.update(source_revision='8',text_sha256=hashlib.sha256(row['text'].encode()).hexdigest())
        with self.assertRaisesRegex(ValueError,'未解析脚注'):validate_review(self.cache,self.story,report)
        self.assertEqual(self.cache.reviewed_materials(),[])


if __name__=='__main__':unittest.main()
