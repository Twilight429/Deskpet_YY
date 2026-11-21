import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from collect_yakita_story import load_inputs
from prepare_yakita_transcripts import prepare


class ProjectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=Path(self.tmp.name)
        self.m=self.p/'manifest.json';self.s=self.p/'manual.json';self.c=self.p/'catalog.json';self.w=self.p/'crosswalk.json';self.root=self.p/'data';self.root.mkdir()
        self.m.write_text(json.dumps({'sourceVersion':'3.8','storyTypes':[{'groups':[{'stories':[{'id':1,'questId':101,'name':'名称','visibility':{'hidden':False}}]}]}]}),encoding='utf-8')
        self.s.write_text(json.dumps({'manualVisibility':{}}),encoding='utf-8')
        self.c.write_text(json.dumps({'quests':[{'id':'a'},{'id':'b'}]}),encoding='utf-8')
        self.w.write_text(json.dumps({'items':[{'quest_id':'a','label':'A','matches':[{'story_id':1,'name':'名称'}]},{'quest_id':'b','label':'B','matches':[{'story_id':1,'name':'名称'}]}]}),encoding='utf-8')
        _,finger=load_inputs(self.m,self.s);(self.root/'inputs.json').write_text(json.dumps(finger),encoding='utf-8')
        self.detail={'id':1,'questId':101,'displayChapters':[],'chapters':[{'title':'node','flows':[{'flowId':9}],'dialogues':[{'speaker':'A','text':'X','jumpToId':7,'sourcePath':'path','options':[{'text':'Y','jumpToId':8}]}]}]}
        self.write_detail()
    def tearDown(self): self.tmp.cleanup()
    def write_detail(self):
        data=json.dumps(self.detail).encode();(self.root/'1.json.gz').write_bytes(gzip.compress(data));e={'event':'success','id':'1','questId':'101','url':'https://example.invalid/detail/1','bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()};(self.root/'events.jsonl').write_text(json.dumps(e)+'\n',encoding='utf-8')
    def get(self):return prepare(self.root,self.m,self.s,self.c,self.w)
    def test_fallback_branch_and_candidate_only(self):
        rows,report=self.get();x=rows[0];self.assertEqual(x['chapter_source'],'chapters');self.assertEqual(x['chapter_raw']['dialogues'][0]['options'][0]['jumpToId'],8);self.assertEqual(x['chapter_raw']['flows'][0]['flowId'],9);self.assertEqual(x['mapping_status'],'ambiguous');self.assertFalse(x['reviewed']);self.assertFalse(x['eligible_for_model']);self.assertEqual(x['source_revision'],'unknown');self.assertFalse(report['mapping_is_automatic_approval'])
    def test_gzip_corruption(self):
        (self.root/'1.json.gz').write_bytes(b'corrupt')
        with self.assertRaises(ValueError):self.get()
    def test_identity_mismatch(self):
        self.detail['questId']=999;self.write_detail()
        with self.assertRaises(ValueError):self.get()
    def test_hidden_override(self):
        self.s.write_text(json.dumps({'manualVisibility':{'101':True}}),encoding='utf-8')
        _,finger=load_inputs(self.m,self.s);(self.root/'inputs.json').write_text(json.dumps(finger),encoding='utf-8')
        with self.assertRaises(ValueError):self.get()
    def test_fingerprint_mismatch(self):
        self.s.write_text('{}',encoding='utf-8')
        with self.assertRaises(ValueError):self.get()

    def test_live_snapshot_ignores_uncommitted_extra_files_and_trailing_event(self):
        (self.root/'2.json.gz').write_bytes(b'uncommitted')
        with (self.root/'events.jsonl').open('ab') as f:f.write(b'{"event":"succ')
        with self.assertRaises(ValueError):self.get()
        rows,report=prepare(self.root,self.m,self.s,self.c,self.w,snapshot_successes=True)
        self.assertEqual(len(rows),1)
        self.assertTrue(report['snapshot_successes'])
        self.assertEqual(report['files_outside_event_snapshot'],1)
        self.assertEqual(report['visible_selection_count'],1)

    def test_live_snapshot_still_rejects_missing_success_file(self):
        (self.root/'1.json.gz').unlink()
        with self.assertRaises(ValueError):prepare(self.root,self.m,self.s,self.c,self.w,snapshot_successes=True)

    def test_explicit_alternate_preview_is_distinct_and_not_badge_approved(self):
        self.detail['displayChapters']=self.detail['chapters']
        self.detail['taskChapters']=[{'title':'alternate','dialogues':[{'text':'later'}]}]
        self.detail['rebuildV2']={'manualOverride':{'arrangedComplete':True}}
        self.detail['displayChapterStats']={'flowOrderRiskCount':7}
        self.write_detail()
        rows,report=prepare(self.root,self.m,self.s,self.c,self.w,chapter_source='taskChapters')
        self.assertEqual(rows[0]['chapter_raw']['title'],'alternate')
        self.assertIn('-taskChapters-',rows[0]['id'])
        self.assertIsNone(rows[0]['arrangedComplete'])
        self.assertIsNone(rows[0]['flowOrderRiskCount'])
        self.assertFalse(rows[0]['eligible_for_model'])
        self.assertEqual(report['requested_chapter_source'],'taskChapters')

if __name__=='__main__':unittest.main()
