import json
from pathlib import Path
import tempfile
import unittest
from tools.audit_browser_corpus import audit,fingerprint


class BrowserCorpusTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def save(self,name,data):
        (self.folder/name).write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    def body(self):
        text='人物在雨中寻找走失的孩子，并把他们送回了城里。'
        length,digest=fingerprint(text)
        return {'title':'甲/经历','url':'https://wuwa.huijiwiki.com/wiki/甲/经历','text':text,
            'source_kind':'browser_visible_text','reviewed':False,'eligible_for_model':False,
            'collected_at_utc':'2026-11-13T11:48:05Z','source_text_utf16_length':length,
            'source_text_fnv1a32':digest}
    def test_inventory_coverage_is_separate_from_full_story(self):
        body=self.body();self.save('body.json',body)
        self.save('category.json',{'url':'https://wuwa.huijiwiki.com/wiki/分类:剧情梗概',
            'kind':'directory','listed_count':2,'pages':[{'url':body['url']},{'url':'https://wuwa.huijiwiki.com/wiki/乙/经历'}]})
        result=audit(self.folder)
        self.assertEqual(result['verified_text_pages'],1);self.assertEqual(result['missing_targets'],['乙/经历'])
        self.assertFalse(result['full_story_complete']);self.assertFalse(result['inventory_accounted_for'])
    def test_changed_text_fails_browser_fingerprint(self):
        body=self.body();body['text']+='被改写';self.save('body.json',body)
        result=audit(self.folder);self.assertEqual(result['captured_text_pages'],0)
        self.assertIn('fingerprint',result['errors'][0]['error'])
    def test_clipboard_text_and_duplicate_page_are_rejected(self):
        (self.folder/'clipboard.json').write_text('unrelated clipboard',encoding='utf-8')
        self.save('one.json',self.body());self.save('two.json',self.body())
        result=audit(self.folder);self.assertEqual(len(result['errors']),2)
    def test_missing_browser_fingerprint_is_explicit(self):
        body=self.body();body.pop('source_text_fnv1a32');self.save('body.json',body)
        result=audit(self.folder);self.assertEqual(result['verified_text_pages'],0)
        self.assertEqual(result['unchecked_fingerprints'],['body.json'])
    def test_utf16_fingerprint_matches_javascript_surrogate_units(self):
        self.assertEqual(fingerprint('😀')[0],2)


if __name__=='__main__':unittest.main()
