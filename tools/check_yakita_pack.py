"""Verify actual reviewed transcripts in isolated retrieval and native UI.

--publish additionally imports the rebuilt fixed pack after a SQLite backup.
No website, model, TTS or OCR requests are made. Real progress is never changed.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from build_yakita_reviewed_pack import build
from story_store import StoryStore
from story_window import open_story_window


def backup(source,destination):
    with closing(sqlite3.connect('file:'+Path(source).resolve().as_posix()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(destination)) as dest:
        src.backup(dest)


def state(path):
    with closing(sqlite3.connect('file:'+Path(path).resolve().as_posix()+'?mode=ro',uri=True)) as db:
        return {table:db.execute(f'SELECT * FROM {table} ORDER BY 1').fetchall()
                for table in ('settings','seen','subtitles','materials')}


def children(widget):
    for child in widget.winfo_children():
        yield child;yield from children(child)


def verify_progress(store,materials):
    """Check the actual pack beyond the pilot act, including joint gates."""
    ids={m['id'] for m in materials}
    gates=sorted({m['available_after'] for m in materials})
    store.set_completed('')
    assert not ids.intersection(m['id'] for m in store.eligible())
    counts={}
    for gate in gates:
        store.set_completed(gate)
        completed=store.completed()
        expected={m['id'] for m in materials if m['available_after'] in completed
                  and all(q in completed for q in m.get('required_tasks',[]))}
        actual=ids.intersection(m['id'] for m in store.eligible())
        assert actual==expected,('chain progress mismatch',gate)
        counts[gate]=len(actual)
    all_tasks=sorted({q for m in materials for q in [m['available_after'],*m.get('required_tasks',[])]})
    store.set_confirmed_tasks(all_tasks)
    assert ids.issubset(m['id'] for m in store.eligible())
    # A single completed task does not implicitly complete another independent
    # task, even if its release version is newer or its narrative time earlier.
    for gate in gates:
        store.set_confirmed_tasks([gate])
        expected={m['id'] for m in materials if m['available_after']==gate
                  and all(q==gate for q in m.get('required_tasks',[]))}
        assert ids.intersection(m['id'] for m in store.eligible())==expected
    store.set_completed('')
    assert not ids.intersection(m['id'] for m in store.eligible())
    return counts,all_tasks


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish',action='store_true')
    parser.add_argument('--review',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'prototype/data/checks/yakita-reviewed-pack.json')
    args=parser.parse_args()
    base=ROOT/'prototype/data/source-probes/yakita-collection'
    observation=ROOT/'prototype/data/source-probes/yakita-observation'
    real=ROOT/'prototype/data/story.sqlite3'
    catalog=real.parent/'quests.json'
    if not catalog.exists():catalog=ROOT/'prototype/story_resources/quests.json'
    pack,build_report=build(base/'20261115-visible',observation/'manifest-observation/manifest.json',
        observation/'detail-observation/manual-state.json',catalog,
        args.review or base/'20261117-review/read-transcript-review-terra.json')
    before=state(real)
    ids={m['id'] for m in pack['materials']}
    assert ids,'no approved excerpts to verify'
    with tempfile.TemporaryDirectory(prefix='yakita-pack-check-') as folder:
        folder=Path(folder);copied=folder/'story.sqlite3';backup(real,copied)
        (folder/'quests.json').write_bytes(catalog.read_bytes())
        local_pack=folder/'materials.json';local_pack.write_text(json.dumps(pack,ensure_ascii=False),encoding='utf-8')
        store=StoryStore(copied);store.import_pack(local_pack)
        progress_counts,all_tasks=verify_progress(store,pack['materials'])
        representatives={m['available_after']:m for m in pack['materials']}
        questions=[(gate,m['title'],m['id']) for gate,m in representatives.items()]
        for gate,question,expected in questions:
            material=next(m for m in pack['materials'] if m['id']==expected)
            store.set_confirmed_tasks([gate,*material.get('required_tasks',[])])
            hits=store.retrieve(question)['materials']
            assert expected in {m['id'] for m in hits},(question,[m['id'] for m in hits])
            excerpt=next(m for m in store.context(question)['materials'] if m['id']==expected)
            assert excerpt['source_revision']=='unknown' and excerpt['data_mode']=='fixed_snapshot'
        store.set_confirmed_tasks(all_tasks)
        root=tk.Tk();root.withdraw()
        try:
            app=SimpleNamespace(root=root,story=store,topmost=False)
            win=open_story_window(app);win.withdraw();root.update()
            widgets=list(children(win))
            entry=next(w for w in widgets if isinstance(w,ttk.Entry) and not isinstance(w,ttk.Combobox))
            _,native_question,native_id=questions[-1]
            native_material=next(m for m in pack['materials'] if m['id']==native_id)
            entry.insert(0,native_question)
            next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='检索').invoke();root.update()
            tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            target=next(key for key in tree.get_children() if tree.item(key,'text')==native_material['title'])
            tree.selection_set(target);tree.event_generate('<<TreeviewSelect>>');root.update()
            text=next(w for w in widgets if isinstance(w,tk.Text)).get('1.0','end')
            assert '资料模式：固定版本' in text and 'AI辅助审核' in text and native_material['text'] in text
            win.destroy();root.update()
        finally:root.destroy()
    assert before==state(real),'verification changed real player data'
    result={'passed':True,'excerpts':len(ids),'gated_counts':{'no_progress':0,**progress_counts,'all_explicitly_confirmed':len(ids)},
            'non_contiguous_progress_and_rollback':True,
            'retrieval_checks':len(questions),'native_fixed_snapshot_display':True,
            'review_file_sha256':build_report['review_file_sha256'],'published':False,
            'real_progress_unchanged':True,'network_model_tts_ocr_used':False}
    if args.publish:
        target=ROOT/'prototype/data/backups'/('before-yakita-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
        target.mkdir(parents=True,exist_ok=False)
        backup(real,target/'story.sqlite3')
        snapshot=target/'materials.json';snapshot.write_text(json.dumps(pack,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        store=StoryStore(real,prune_subtitles_on_open=False);store.import_pack(snapshot)
        after=state(real)
        assert all(before[t]==after[t] for t in ('settings','subtitles'))
        assert [r for r in before['seen'] if r[0] not in ids]==[r for r in after['seen'] if r[0] not in ids]
        assert [r for r in before['materials'] if r[0] not in ids]==[r for r in after['materials'] if r[0] not in ids]
        assert ids.issubset(m['id'] for m in store.all_materials())
        result.update(published=True,total_materials=len(store.all_materials()),backup=str(target))
        (target/'publication.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    current_subset=[json.loads(row[1]) for row in state(real)['materials'] if row[0] in ids]
    result['pack_present_in_player_db']=store.material_signature(current_subset)==store.material_signature(pack['materials'])
    out=args.output
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
