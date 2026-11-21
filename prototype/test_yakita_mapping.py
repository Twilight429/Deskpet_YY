import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from collect_yakita_story import load_inputs
from audit_yakita_quest_mapping import audit
from audit_story_coverage import published_summary_links
from audit_story_scene_coverage import locate_references, published_references, summarize_view
from build_story_summary_pack import visual_scene_references
from build_yakita_reviewed_pack import chapter_sha
from story_ingestion_scope import load_scope, summarize_scope

class MappingTest(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.p=Path(self.t.name);self.m=self.p/'m.json';self.s=self.p/'s.json';self.c=self.p/'c.json';self.d=self.p/'d';self.d.mkdir()
        self.m.write_text(json.dumps({'sourceVersion':'3.8','storyTypes':[{'groups':[{'stories':[{'id':1,'questId':101,'name':'任务①','typeDescription':'潮汐任务','visibility':{'hidden':False}},{'id':2,'questId':102,'name':'任务②','typeDescription':'潮汐任务','visibility':{'hidden':True}}]}]}]}),encoding='utf-8')
        self.s.write_text(json.dumps({'manualNames':{'101':'另名'},'manualVisibility':{'102':False}}),encoding='utf-8')
        self.c.write_text(json.dumps({'quests':[{'id':'q','label':'任务','kind':'潮汐任务','aliases':['任务'],'source_title':'潮汐任务/任务'}]}),encoding='utf-8')
        _,finger=load_inputs(self.m,self.s);(self.d/'inputs.json').write_text(json.dumps(finger),encoding='utf-8')
        raw=json.dumps({'id':1,'questId':101,'chapters':[],'taskMeta':{'predecessors':[{'questId':2}]}}).encode();(self.d/'1.json.gz').write_bytes(gzip.compress(raw));(self.d/'events.jsonl').write_text(json.dumps({'event':'success','id':'1','questId':'101','url':'x','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})+'\n',encoding='utf-8')
    def tearDown(self):self.t.cleanup()
    def test_names_visibility_segments_and_detail(self):
        out=audit(self.m,self.s,self.c,self.d);q=out['items'][0];self.assertEqual(q['status'],'ambiguous_multiple');self.assertTrue(q['multiple_visible_segments']);a=q['matches'][0];self.assertEqual(a['raw_name'],'任务①');self.assertEqual(a['manual_name'],'另名');self.assertEqual(a['detail_evidence']['predecessors'][0]['questId'],2);self.assertFalse(q['approved']);self.assertTrue(q['matches'][1]['visible'])
    def test_bad_hash_rejected(self):
        (self.d/'1.json.gz').write_bytes(b'bad')
        with self.assertRaises(ValueError):audit(self.m,self.s,self.c,self.d)
    def test_changed_input_rejected(self):
        self.s.write_text('{}',encoding='utf-8')
        with self.assertRaises(ValueError):audit(self.m,self.s,self.c,self.d)

    def test_phase_counts_exclude_deferred_records_without_claiming_completion(self):
        scope,_=load_scope()
        rows=[{'kind':'潮汐任务','acquired':True,'published_excerpts':2},
              {'kind':'同行任务','acquired':True,'published_excerpts':0,'published_summaries':3},
              {'kind':'活动任务','acquired':True,'published_excerpts':0},
              {'kind':'未分类','acquired':False,'published_excerpts':0}]
        summary=summarize_scope(rows,scope)
        self.assertEqual(summary['records_in_scope'],2)
        self.assertEqual(summary['records_with_published_excerpts'],1)
        self.assertEqual(summary['records_without_published_excerpts'],1)
        self.assertEqual(summary['deferred_records'],2)
        self.assertEqual(summary['records_with_published_material'],2)
        self.assertEqual(summary['records_without_published_material'],0)
        self.assertEqual(summary['records_with_published_material_by_kind']['同行任务'],1)
        self.assertEqual(summary['records_without_published_material_by_kind']['同行任务'],0)
        self.assertEqual(summary['record_reach_rate'],1.0)
        self.assertEqual(summary['excerpt_record_reach_rate'],0.5)
        self.assertFalse(summary['record_reach_is_completion_rate'])
        self.assertFalse(summary['scope_complete'])

    def test_linked_summaries_support_both_reference_shapes_and_require_matching_source(self):
        verified = {'100': {'sha256': 'current'}}
        modern = {'story_id': '100', 'detail_sha256': 'current'}
        legacy = {'reviewed_reference_id': 'yakita-100-c0-d0-1', 'detail_sha256': 'current'}
        base = {'kind': 'summary', 'reviewed': True}
        rows = [
            {**base, 'id': 'modern', 'source_evidence': [modern, modern]},
            {**base, 'id': 'legacy', 'source_evidence': [legacy]},
            {**base, 'id': 'uncertain', 'reviewed': False, 'source_evidence': [modern]},
            {**base, 'id': 'stale', 'source_evidence': [{**modern, 'detail_sha256': 'other'}]},
            {**base, 'id': 'local-guide', 'source_evidence': None},
        ]
        self.assertEqual(published_summary_links(rows, verified), {'100': {'modern', 'legacy'}})

    def test_scene_audit_uses_the_legacy_reference_chapter_number(self):
        field = 'displayChapters'
        chapter = {'title': '会面', 'dialogues': [{'speaker': '秧秧', 'text': '请小心。'}]}
        views = {field: [chapter, chapter]}
        material = {'id': 'legacy', 'kind': 'summary', 'reviewed': True, 'source_evidence': [{
            'reviewed_reference_id': 'yakita-100-c1-d0-0', 'chapter_field': field,
            'chapter_sha256': chapter_sha(chapter), 'detail_sha256': 'pinned', 'body_indices': [0],
        }]}
        references = published_references([material], {'100': {}})
        located, errors = locate_references(views, references['100'], 'pinned', '100')
        result = summarize_view(views[field], field, located, 1)
        self.assertEqual(errors, [])
        self.assertEqual(result['priority_fully_referenced_sections'], 1)
        self.assertEqual([row['chapter_index'] for row in result['priority_unreferenced_sections']], [0])

    def test_visual_evidence_pins_silent_scene_without_adding_dialogue_coverage(self):
        field = 'displayChapters'
        chapter = {'title': '演出结束', 'dialogues': []}
        dialogue = {'title': '散场', 'dialogues': [{'speaker': '观众', 'text': '演完了。'}]}
        detail = {'id': 100, 'questId': 101, field: [chapter, dialogue, chapter]}
        proof = {'url': 'https://example.com/watch?t=42', 'revision': '2026-11-21',
                 'locator': '00:42', 'limit': '只核对舞台画面'}
        selection = {'chapter_index': 0, 'chapter_sha256': chapter_sha(chapter), 'corroboration': proof}
        evidence, = visual_scene_references(detail, 'pinned', field, [selection])
        material = {'id': 'ending', 'kind': 'summary', 'reviewed': True, 'source_evidence': [evidence]}
        reference = published_references([material], {'100': {}})['100']
        located, errors = locate_references({field: detail[field]}, reference, 'pinned', '100')
        result = summarize_view(detail[field], field, located, 1)
        self.assertEqual(errors, [])
        self.assertEqual(result['referenced_by_summary'], 0)
        self.assertEqual(result['visual_referenced_sections'], [{'chapter_index': 0, 'title': '演出结束'}])
        for change in ({'chapter_sha256': 'wrong'}, {'corroboration': {'url': proof['url']}},
                       {'chapter_index': 1, 'chapter_sha256': chapter_sha(dialogue)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                visual_scene_references(detail, 'pinned', field, [{**selection, **change}])
        with self.assertRaises(ValueError):
            visual_scene_references(detail, 'pinned', field, [selection, selection])
        evidence['independent_scene_corroboration'] = []
        located, errors = locate_references({field: detail[field]}, reference, 'pinned', '100')
        self.assertEqual(located['visual'], set())
        self.assertEqual(errors, [['ending', '100', 'visual scene evidence']])

    def test_alternate_view_counts_do_not_approve_or_hide_invalid_view(self):
        raw=json.dumps({'id':1,'questId':101,'displayChapters':[{'dialogues':[]}],
                        'taskChapters':[{'dialogues':[]},{'dialogues':[]}],
                        'runtimeChapters':['invalid chapter']}).encode()
        (self.d/'1.json.gz').write_bytes(gzip.compress(raw))
        (self.d/'events.jsonl').write_text(json.dumps({'event':'success','id':'1','questId':'101','url':'x',
            'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})+'\n',encoding='utf-8')
        result=audit(self.m,self.s,self.c,self.d)
        evidence=result['collected_details']['1']
        self.assertEqual(evidence['chapter_views']['taskChapters']['chapter_count'],2)
        self.assertFalse(evidence['chapter_views']['runtimeChapters']['valid_structure'])
        self.assertEqual(evidence['default_chapter_source'],'displayChapters')
        self.assertFalse(result['approved']);self.assertFalse(result['items'][0]['approved'])
if __name__=='__main__':unittest.main()
