"""Verify reviewed loading rows in isolation; optionally publish a fixed pack."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

from build_loading_row_pack import build
from check_yakita_pack import backup,state,verify_progress,children

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from story_store import StoryStore
from story_window import open_story_window


DEFAULT_CHECKS={'schema_version':1,'cases':[
    {'gate':'chapter1-act6','question':'悲鸣和海蚀现象是什么关系','expected_any':['loading-34928-r1']},
    {'gate':'chapter1-act6','question':'回音和残响的区别是什么','expected_any':['loading-34928-r9','loading-34928-r10']},
    {'gate':'huiji-task-14240','question':'黑海岸到底在什么地方','expected_any':['loading-34921-r0']},
    {'gate':'huiji-task-14240','question':'泰缇斯系统最深处的虚拟海岸是不是现实中的地方','expected_any':['loading-34921-r7']},
    {'gate':'huiji-task-14292','question':'超频以后还能根治吗','expected_any':['loading-34928-r11']}],
    'negative_checks':[{'gate':'chapter1-act6','question':'黑海岸的管理者守岸人',
                        'forbidden_ids':['loading-34921-r8']}]}


def load_questions(path,materials,known_tasks):
    checks=json.loads(Path(path).read_text(encoding='utf-8')) if path else DEFAULT_CHECKS
    if (not isinstance(checks,dict) or checks.get('schema_version')!=1
            or not isinstance(checks.get('cases'),list) or not checks['cases']):
        raise ValueError('authored natural questions required')
    ids={m['id'] for m in materials};gates={m['available_after'] for m in materials}
    covered=set()
    for field,key in (('cases','expected_any'),('negative_checks','forbidden_ids')):
        rows=checks.get(field,[])
        if not isinstance(rows,list):raise ValueError('invalid question list')
        for row in rows:
            if (not isinstance(row,dict) or row.get('gate') not in known_tasks
                    or not isinstance(row.get('question'),str) or not row['question'].strip()
                    or not isinstance(row.get(key),list) or not row[key]
                    or any(not isinstance(mid,str) or mid not in ids for mid in row[key])
                    or len(set(row[key]))!=len(row[key])
                    or not isinstance(row.get('category','世界观'),str)):
                raise ValueError('question must reference known tasks and this pack')
            if field=='cases':
                if not any(m['id'] in row[key] and m['available_after']==row['gate'] for m in materials):
                    raise ValueError('positive question must exercise its declared material gate')
                covered.add(row['gate'])
    if gates-covered:raise ValueError('natural questions do not cover every material gate')
    return checks


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish',action='store_true')
    parser.add_argument('--review',type=Path)
    parser.add_argument('--questions',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.review is not None and (args.questions is None or args.output is None):
        parser.error('a custom review requires --questions and a separate --output')
    data=ROOT/'prototype/data';real=data/'story.sqlite3'
    catalog=data/'quests.json'
    if not catalog.exists():catalog=ROOT/'prototype/story_resources/quests.json'
    review=args.review or data/'source-probes/loading-rows/20261117-common-shores/row-review.json'
    output=args.output or data/'checks/loading-reviewed-pack.json'
    cache=data/'sources/huiji.sqlite3';cache_sha=hashlib.sha256(cache.read_bytes()).hexdigest()
    pack,report=build(cache,catalog,review)
    before=state(real);ids={m['id'] for m in pack['materials']}
    checks=load_questions(args.questions,pack['materials'],
        {q['id'] for q in json.loads(catalog.read_text(encoding='utf-8'))['quests']})
    questions=checks['cases']
    with tempfile.TemporaryDirectory(prefix='loading-pack-check-') as folder:
        folder=Path(folder);copied=folder/'story.sqlite3';backup(real,copied)
        (folder/'quests.json').write_bytes(catalog.read_bytes())
        store=StoryStore(copied);store.import_materials(pack['materials'])
        counts,tasks=verify_progress(store,pack['materials'])
        for case in questions:
            store.set_completed(case['gate'])
            hits=store.retrieve(case['question'],category=case.get('category','世界观'))['materials']
            assert set(case['expected_any']).intersection(m['id'] for m in hits),(case['question'],[m['id'] for m in hits])
        for case in checks.get('negative_checks',[]):
            store.set_completed(case['gate'])
            hits=store.retrieve(case['question'],category=case.get('category','世界观'))['materials']
            assert not set(case['forbidden_ids']).intersection(m['id'] for m in hits),case['question']
        native=questions[0];store.set_completed(native['gate'])
        native_hits=store.retrieve(native['question'],limit=20,category=native.get('category','世界观'))['materials']
        index,material=next((i,m) for i,m in enumerate(native_hits) if m['id'] in native['expected_any'])
        root=tk.Tk();root.withdraw()
        try:
            app=SimpleNamespace(root=root,story=store,topmost=False)
            win=open_story_window(app);win.withdraw();root.update()
            widgets=list(children(win))
            next(w for w in widgets if isinstance(w,ttk.Combobox)).set(native.get('category','世界观') or '全部分类')
            entry=next(w for w in widgets if isinstance(w,ttk.Entry) and not isinstance(w,ttk.Combobox));entry.insert(0,native['question'])
            next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='检索').invoke();root.update()
            tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            key=str(index)
            assert tree.item(key,'text')==material.get('display_title',material['title'])
            tree.selection_set(key);tree.event_generate('<<TreeviewSelect>>');root.update()
            text=next(w for w in widgets if isinstance(w,tk.Text)).get('1.0','end')
            assert ('资料模式：固定版本' in text and '来源修订：'+material['source_revision'] in text
                    and material['text'] in text)
            win.destroy();root.update()
        finally:root.destroy()
    assert before==state(real)
    assert cache_sha==hashlib.sha256(cache.read_bytes()).hexdigest(),'source cache changed'
    result={'passed':True,'approved':len(ids),'held':len(report['held']),'natural_queries':len(questions),
            'progress_counts':counts,'negative_checks':len(checks.get('negative_checks',[])),
            'native_worldview_display':True,'native_material_id':material['id'],'published':False,
            'real_progress_unchanged':True,'source_cache_modified':False,'review_file_sha256':report['review_file_sha256']}
    if args.publish:
        target=data/'backups'/('before-loading-rows-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
        target.mkdir(parents=True,exist_ok=False);backup(real,target/'story.sqlite3')
        path=target/'materials.json';path.write_text(json.dumps(pack,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        store=StoryStore(real,prune_subtitles_on_open=False);store.import_pack(path)
        after=state(real)
        assert before['settings']==after['settings'] and before['subtitles']==after['subtitles']
        assert [r for r in before['materials'] if r[0] not in ids]==[r for r in after['materials'] if r[0] not in ids]
        assert [r for r in before['seen'] if r[0] not in ids]==[r for r in after['seen'] if r[0] not in ids]
        result.update(published=True,total_materials=len(after['materials']),backup=str(target))
        (target/'publication.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    current=[json.loads(row[1]) for row in state(real)['materials'] if row[0] in ids]
    result['pack_present_in_player_db']=store.material_signature(current)==store.material_signature(pack['materials'])
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
