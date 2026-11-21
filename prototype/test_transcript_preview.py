import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from transcript_preview import load_preview, searchable, render_chapter


def sample():
    return {'id':'preview-1','story_name':'雨中同行','story_id':'1','quest_id':'10',
            'chapter_index':0,'source_url':'https://example.invalid/1','source_revision':'unknown',
            'reviewed':False,'eligible_for_model':False,'mapping_status':'candidate',
            'chapter_raw':{'title':'重逢','dialogues':[{'id':12,'speaker':'秧秧',
                'texts':{'zh-Hans':'你还好吗？'},'jumpToId':15,'sourcePath':'flow/talk',
                'options':[{'text':'一起走吧','jumpToId':16},{'text':'稍等一下','jumpToId':17}]}]}}


class TranscriptPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.file=Path(self.temp.name)/'fragments.jsonl'
    def tearDown(self):self.temp.cleanup()
    def write(self, rows):
        self.file.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    def test_read_only_branch_search(self):
        self.write([sample()]); before=self.file.read_bytes()
        row=load_preview(self.file)[0]
        self.assertIn('秧秧',searchable(row));self.assertIn('一起走吧',searchable(row))
        rendered=render_chapter(row)
        for text in ('备选 1','备选 2','16','17','flow/talk','unknown','不进入对话'):
            self.assertIn(text,rendered)
        self.assertEqual(before,self.file.read_bytes())
        self.assertEqual(len(list(self.file.parent.iterdir())),1)
    def test_approved_duplicate_or_bad_structure_rejected(self):
        variants=[{**sample(),'reviewed':True},{**sample(),'eligible_for_model':True},
                  {**sample(),'chapter_index':'bad'}, {**sample(),'source_url':None},
                  {**sample(),'chapter_raw':{'dialogues':[{'options':[None]}]}}]
        for row in variants:
            with self.subTest(row=row):
                self.write([row])
                with self.assertRaises(ValueError):load_preview(self.file)
        self.write([sample(),sample()])
        with self.assertRaises(ValueError):load_preview(self.file)
    def test_size_limit(self):
        self.write([sample()])
        with patch('transcript_preview.MAX_BYTES',32):
            with self.assertRaises(ValueError):load_preview(self.file)


if __name__=='__main__':unittest.main()
