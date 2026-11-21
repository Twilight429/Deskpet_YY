import gzip
import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from collect_yakita_story import run


class CollectionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manifest = self.root / 'manifest.json'
        self.manual = self.root / 'manual.json'
        self.output = self.root / 'out'
        self.manifest.write_text(json.dumps({'sourceVersion':'3.8','storyTypes':[{'groups':[{'stories':[
            {'id':1,'questId':101,'visibility':{'hidden':False}},
            {'id':2,'questId':102,'visibility':{'hidden':True}},
            {'id':3,'questId':103,'visibility':{'hidden':False}}]}]}]}), encoding='utf-8')
        self.manual.write_text(json.dumps({'manualVisibility':{'101':True,'102':False}}), encoding='utf-8')
        self.calls=[]

    def tearDown(self): self.temp.cleanup()
    def run_collect(self, fetcher, execute=True, **kwargs):
        return run(self.manifest, self.manual, self.output, execute, fetcher=fetcher,
                   sleeper=lambda _: None, clock=lambda: 0, **kwargs)
    def good(self, url, limit):
        sid=url.rsplit('/',1)[1]; self.calls.append(sid)
        return json.dumps({'id':int(sid),'questId':int(sid)+100,'rebuildV2':{'manualOverride':{'arrangedComplete':True}},
                           'displayChapters':[{'dialogues':[{'options':[{'text':'branch'}]}]}]}).encode()
    def test_preview_and_override(self):
        result=self.run_collect(self.good, False)
        self.assertEqual([x['id'] for x in result['stories']], ['2','3'])
        self.assertFalse(self.output.exists()); self.assertFalse(self.calls)
    def test_collect_and_resume(self):
        self.run_collect(self.good); self.assertEqual(self.calls,['2','3'])
        self.run_collect(self.good); self.assertEqual(self.calls,['2','3'])
        with gzip.open(self.output/'2.json.gz','rb') as f: self.assertIn(b'branch',f.read())
    def test_rejection_stops(self):
        def reject(url, limit):
            self.calls.append(url); raise ValueError('HTTP 429 challenge')
        with self.assertRaises(ValueError): self.run_collect(reject)
        self.assertEqual(len(self.calls),1)
        self.assertIn('error', (self.output/'events.jsonl').read_text(encoding='utf-8'))
    def test_wrong_identity_stops(self):
        with self.assertRaises(ValueError): self.run_collect(lambda url,limit:b'{"id":999}')
        self.assertFalse((self.output/'2.json.gz').exists())
    def test_corrupt_gzip_stops_before_network(self):
        self.run_collect(self.good); (self.output/'2.json.gz').write_bytes(b'bad'); self.calls=[]
        with self.assertRaises(ValueError): self.run_collect(self.good)
        self.assertEqual(self.calls,[])
    def test_changed_fingerprint_stops(self):
        self.run_collect(self.good); self.manual.write_text('{}',encoding='utf-8');self.calls=[]
        with self.assertRaises(ValueError): self.run_collect(self.good)
        self.assertEqual(self.calls,[])
    def test_invalid_limits(self):
        for interval, limit in [(float('nan'), 1), (float('inf'), 1), (2, 0), (2, 1.5), (2, 128*1024*1024+1)]:
            with self.subTest(interval=interval, limit=limit), self.assertRaises(ValueError):
                run(self.manifest, self.manual, self.output, interval=interval, limit=limit)
    def test_missing_chapters_and_bad_quest_id(self):
        for index, response in enumerate((b'{"id":2,"questId":102}', b'{"id":2,"questId":999,"chapters":[]}')):
            self.output = self.root / ('invalid-' + str(index))
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.run_collect(lambda url, limit: response)
            self.assertEqual(json.loads((self.output/'progress.json').read_text(encoding='utf-8'))['status'], 'stopped')
    def test_checkpoint_and_stats(self):
        self.run_collect(self.good)
        progress=json.loads((self.output/'progress.json').read_text(encoding='utf-8'))
        self.assertEqual((progress['status'], progress['completed_count']), ('complete', 2))
        records=[json.loads(x) for x in (self.output/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        success=next(x for x in records if x['event']=='success')
        self.assertEqual((success['chapter_count'], success['dialogue_count'], success['option_count']), (1,1,1))
        self.assertFalse(success['project_reviewed'])
    def test_non_boolean_review_and_fallback(self):
        from collect_yakita_story import validate
        raw=json.dumps({'id':2,'questId':102,'displayChapters':[],'chapters':[{'dialogues':[]}],
                        'rebuildV2':{'manualOverride':{'arrangedComplete':'true'}}}).encode()
        result=validate(raw, '2', '102')
        self.assertEqual(result['chapter_source'], 'chapters')
        self.assertTrue(result['empty_body'])
        self.assertFalse(result['arrangedComplete'])

    def test_corrupt_response_evidence_and_explicit_retry(self):
        from collect_yakita_story import ResponseData, DataError
        raw = ResponseData(b'{"id":2,"text":"\xe6', {'status':200,'Content-Length':'99'})
        with self.assertRaises(DataError): self.run_collect(lambda *_: raw)
        events = [json.loads(x) for x in (self.output/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        error = events[-1]
        self.assertEqual(error['http']['Content-Length'], '99')
        self.assertEqual(gzip.decompress((self.output/error['response_file']).read_bytes()), raw)
        with self.assertRaises(ValueError): self.run_collect(self.good)
        self.assertFalse(self.calls)
        result = self.run_collect(self.good, retry_failed=True)
        self.assertEqual((result['completed_count'], result['failed_count']), (2, 0))

    def test_partial_keeps_denominator_and_skips_only_data_errors(self):
        def damaged(url, limit):
            self.calls.append(url.rsplit('/', 1)[1])
            return b'{"id":' if url.endswith('/2') else self.good(url, limit)
        result = self.run_collect(damaged, continue_on_data_errors=True)
        self.assertEqual((result['status'],result['visible_count'],result['completed_count'],result['failed_ids']), ('partial',2,1,['2']))
        self.calls = []
        result = self.run_collect(self.good, continue_on_data_errors=True)
        self.assertEqual(result['status'], 'partial')
        self.assertFalse(self.calls)

    def test_continuation_never_skips_access_or_identity(self):
        for index, response in enumerate((b'<html>challenge</html>', b'{"error":"rate limited"}', b'{"id":999}')):
            self.output = self.root/('access-' + str(index))
            calls = []
            def reject(url, limit):
                calls.append(url)
                return response
            with self.assertRaises(ValueError):
                self.run_collect(reject, continue_on_data_errors=True)
            self.assertEqual(len(calls), 1)
            self.assertFalse((self.output/'2.json.gz').exists())

if __name__=='__main__': unittest.main()
