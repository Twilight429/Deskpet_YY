import hashlib
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from prepare_loading_rows import extract,prepare
from build_loading_row_pack import build
from check_loading_pack import load_questions
from story_store import StoryStore,RESOURCES

RAW='''{| class="wikitable"
|-
! 图片 !! 标题 !! 文本
|-
| rowspan="2" | [[File:one.png|200px]] || [[声骸]] || [[终端|盘古终端]]可以记录残响。<br>有概率留下。
|-
| 岁主 || 据记载，指引人类。
|-
| [[File:two.png|200px]]
| 黑海岸
|
这里是黑石群岛。
|}'''


class LoadingRowsTests(unittest.TestCase):
    def test_batch_questions_cover_their_gates_and_reject_foreign_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'questions.json'
            materials=[{'id':'first','available_after':'chapter1-act6'},
                       {'id':'later','available_after':'huiji-task-14229'}]
            checks={'schema_version':1,'cases':[
                {'gate':'chapter1-act6','question':'今州的地理位置？','expected_any':['first']},
                {'gate':'huiji-task-14229','question':'乘霄山的时流背景？','expected_any':['later']}],
                'negative_checks':[{'gate':'chapter1-act6','question':'乘霄山的时流背景？','forbidden_ids':['later']}]}
            def write():path.write_text(json.dumps(checks),encoding='utf-8')
            tasks={'chapter1-act6','huiji-task-14229'}
            write();self.assertEqual(load_questions(path,materials,tasks),checks)
            checks['cases'].pop();write()
            with self.assertRaises(ValueError):load_questions(path,materials,tasks)
            checks['cases'].append({'gate':'huiji-task-14229','question':'另一个问题','expected_any':['unrelated']})
            write()
            with self.assertRaises(ValueError):load_questions(path,materials,tasks)

    def test_batch_questions_cannot_fake_gate_coverage_with_an_earlier_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'questions.json'
            materials=[{'id':'first','available_after':'chapter1-act6'},
                       {'id':'later','available_after':'huiji-task-14229'}]
            cases=[{'gate':'chapter1-act6','question':'早期设定','expected_any':['first']},
                   {'gate':'huiji-task-14229','question':'仍问早期设定','expected_any':['first']}]
            path.write_text(json.dumps({'schema_version':1,'cases':cases}),encoding='utf-8')
            with self.assertRaises(ValueError):
                load_questions(path,materials,{'chapter1-act6','huiji-task-14229'})

    def test_rowspan_link_pipes_and_multiline_cells(self):
        rows=extract(RAW)
        self.assertEqual([r['title'] for r in rows],['声骸','岁主','黑海岸'])
        self.assertEqual(rows[0]['text'],'盘古终端可以记录残响。\n有概率留下。')
        self.assertNotIn('黑石群岛',rows[0]['text'])
        self.assertTrue(all(r['parse_state']=='extracted' and not r['reviewed'] for r in rows))
    def test_unsupported_layout_held_or_rejected(self):
        raw=RAW.replace('rowspan="2"','colspan="2"')
        self.assertEqual(extract(raw)[0]['parse_state'],'held')
        self.assertEqual(extract(raw)[1]['parse_state'],'held')
        with self.assertRaises(ValueError):extract(RAW+'\n{|nested\n|}')
        with self.assertRaises(ValueError):extract(RAW.replace('标题','别的列'))
    def test_pinned_row_and_fixed_snapshot_progress(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);cache=folder/'wiki.sqlite3';review=folder/'review.json'
            with closing(sqlite3.connect(cache)) as db, db:
                db.executescript('CREATE TABLE pages(title,pageid,revision,state);CREATE TABLE revisions(pageid,revision,raw,sha256);')
                db.execute('INSERT INTO pages VALUES(?,?,?,?)',('加载页面/测试',1,'9','ready'))
                db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(1,'9',RAW,hashlib.sha256(RAW.encode()).hexdigest()))
            row=prepare(cache,['加载页面/测试'])[0]
            item={k:row[k] for k in ('id','source_title','source_revision','page_sha256','row_sha256')}
            item.update(decision='approve',reviewer='isolated test',reason='read row',gate='chapter1-act6',
                        categories=['世界观'],characters=[],terms=['声骸'],context_note='保留“有概率”的限定。')
            def write():review.write_text(json.dumps({'schema_version':1,'review_method':'ai_assisted','items':[item]}),encoding='utf-8')
            write();before=cache.read_bytes()
            pack,_=build(cache,RESOURCES/'quests.json',review)
            self.assertEqual(before,cache.read_bytes())
            store=StoryStore(folder/'story.sqlite3');store.import_materials(pack['materials'])
            store.set_completed('chapter1-act5');self.assertFalse(store.eligible())
            store.set_completed('chapter1-act6');self.assertEqual(len(store.search('声骸')),1)
            self.assertIn('有概率',store.context('声骸')['materials'][0]['text'])
            item['row_sha256']='bad';write()
            with self.assertRaises(ValueError):build(cache,RESOURCES/'quests.json',review)


if __name__=='__main__':unittest.main()
