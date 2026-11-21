"""Exercise collected materials in an isolated player DB and the native window.

Requires the local reviewed corpus. Never changes real progress or invokes an
LLM, website request, game capture or TTS synthesis.
"""
from contextlib import closing
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import tkinter as tk
from tkinter import ttk

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from plain_dialogue import ChatSession,prepare
from story_store import StoryStore
from pet_app import PetApp
from story_window import open_story_window
from source_window import open_review_window

EXPECTED_HUIJI_MATERIALS=162
EXPECTED_SOURCE_ROWS=2853


def descendants(widget):
    for child in widget.winfo_children():
        yield child;yield from descendants(child)


def verify(store):
    materials=store.all_materials()
    huiji=[m for m in materials if m.get('managed_source')=='huiji']
    assert len(huiji)==EXPECTED_HUIJI_MATERIALS, 'This check targets the reviewed Huiji projection-v4 snapshot.'
    assert all(m.get('review_method')=='ai_assisted' for m in materials)
    assert 'huiji-1277-d919ddb4186d5f7e1f-0' not in {m['id'] for m in materials}, 'The cross-archive footnote must stay withdrawn.'
    ids={q['source_title']:q['id'] for q in store.quests.values()}
    for quest in store.quests.values():
        store.set_completed(quest['id'])
        assert all(m['available_after'] in store.completed() for m in store.eligible())
        assert all(all(q in store.completed() for q in m.get('required_tasks',[])) for m in store.eligible())
    store.set_completed('prologue-2')
    context=store.context('秧秧为什么用黑花引出跟踪者')
    assert not context['materials']
    prompt=prepare(ChatSession(store),'秧秧为什么用黑花引出跟踪者').messages[0]['content']
    assert not any(m['id'] in prompt for m in materials)
    assert '玄渺真人' not in prompt, 'The entity lexicon must not enter model context.'

    store.set_completed('chapter1-act5')
    result=store.retrieve('秧秧为什么用黑花引出跟踪者',category='人物经历')
    assert any(m['title']=='秧秧/经历' and m['available_after']=='chapter1-act5' for m in result['materials'])
    assert all(m['available_after'] in store.completed() for m in result['materials'])

    branch=ids['潮汐任务/曙光停摆于荒地之上']
    skipped=ids['潮汐任务/暗潮将映的黎明']
    store.set_completed(branch)
    assert skipped not in store.completed()
    assert not any(m['available_after']==skipped for m in store.eligible())

    store.set_completed(ids['潮汐任务/往岁乘霄醒惊蛰'])
    assert store.retrieve('长离和玄渺真人的棋局')['mode']=='no_evidence'
    companion=ids['伴星任务/离火弈长生']
    assert companion not in store.completed()
    store.set_completed(companion)
    result=store.retrieve('长离和玄渺真人的棋局')
    assert result['mode']=='evidence' and any(m['available_after']==companion for m in result['materials'])

    latest=ids['潮汐任务/昨夜群星']
    store.set_confirmed_tasks(['chapter1-act1',latest])
    assert store.completed()=={'chapter1-act1',latest}
    context=store.context('爱弥斯为什么想回学院读书')
    assert any(m['title']=='爱弥斯/经历' for m in context['materials'])
    new_cases=(('伴星任务/此际我独行','吟霖为什么摧毁归魂互助会','huiji-1033-c0351fdb0f1bb6aa71-0'),
               ('潮汐任务/未知的既感','守岸人给漂泊者准备了什么入学文书','huiji-1156-b096222086a443fa26-0'),
               ('潮汐任务/在熔解的夜空下','达妮娅为什么想过一次生日','huiji-1272-eb250a30b6fb270773-0'))
    for title,question,key in new_cases:
        store.set_completed('prologue-2')
        assert key not in {m['id'] for m in store.context(question)['materials']}
        store.set_confirmed_tasks([ids[title]])
        assert key in {m['id'] for m in store.context(question)['materials']}, question
    world=next(m for m in materials if m['title']=='考据/拉海洛时间线' and m['section']=='时间线卡片 2')
    joint=next(m for m in materials if m['title']=='考据/拉海洛时间线' and m['section']=='时间线卡片 57')
    assert world['kind']==joint['kind']=='analysis' and joint['required_tasks']==[ids['潮汐任务/未知的既感']]
    store.set_confirmed_tasks([ids['潮汐任务/昨夜群星']])
    question='深空联合的九颗星代表什么'
    assert world['id'] in {m['id'] for m in store.retrieve(question,category='世界观')['materials']}
    assert any(m['id']==world['id'] and m['kind']=='analysis' for m in store.context(question)['materials'])
    for tasks in ([joint['available_after']],joint['required_tasks'],[]):
        store.set_confirmed_tasks(tasks)
        assert joint['id'] not in {m['id'] for m in store.eligible()}
        assert joint['id'] not in {m['id'] for m in store.context('进入星炬学院的隧道里是谁救了漂泊者')['materials']}
    store.set_confirmed_tasks([joint['available_after'],*joint['required_tasks']])
    assert joint['id'] in {m['id'] for m in store.eligible()}
    assert joint['id'] in {m['id'] for m in store.context('进入星炬学院的隧道里是谁救了漂泊者')['materials']}
    store.set_completed('chapter1-act5')
    return {'materials':len(materials),'quest_states_checked':len(store.quests),
            'locked_context_empty':True,'branch_does_not_confirm_skipped_acts':True,
            'companion_progress_independent':True,'topic_only_false_hit_rejected':True,
            'non_contiguous_progress_checked':True,'lexicon_not_in_prompt':True,
            'expanded_template_queries_checked':len(new_cases),'cross_archive_note_withdrawn':True,
            'worldview_analysis_lookup':True,'joint_progress_checked':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--story-db',type=Path,default=ROOT/'prototype/data/story.sqlite3')
    parser.add_argument('--source-cache',type=Path,default=ROOT/'prototype/data/sources/huiji.sqlite3')
    parser.add_argument('--output',type=Path,default=ROOT/'prototype/data/checks/collected-story.json')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='collected-story-check-',dir=ROOT/'prototype') as folder:
        copied=Path(folder)/'story.sqlite3'
        with closing(sqlite3.connect('file:'+args.story_db.resolve().as_posix()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(copied)) as dest:
            source.backup(dest)
        cached=Path(folder)/'sources/huiji.sqlite3';cached.parent.mkdir()
        with closing(sqlite3.connect('file:'+args.source_cache.resolve().as_posix()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(cached)) as dest:
            source.backup(dest)
        result=verify(StoryStore(copied))
        app=PetApp(folder)
        try:
            app.root.withdraw();window=open_story_window(app);window.withdraw();app.root.update()
            widgets=list(descendants(window))
            category=next(w for w in widgets if isinstance(w,ttk.Combobox));category.set('人物经历')
            entry=next(w for w in widgets if isinstance(w,ttk.Entry) and not isinstance(w,ttk.Combobox))
            entry.insert(0,'秧秧为什么用黑花引出跟踪者')
            next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='检索').invoke();app.root.update()
            tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            assert tree.get_children()
            tree.selection_set(tree.get_children()[0]);tree.event_generate('<<TreeviewSelect>>');app.root.update()
            details=next(w for w in widgets if isinstance(w,tk.Text)).get('1.0','end')
            assert '审核方式：AI辅助审核' in details
            app.story.set_confirmed_tasks(['huiji-task-14235']);category.set('世界观')
            entry.delete(0,'end');entry.insert(0,'深空联合的九颗星代表什么')
            next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='检索').invoke();app.root.update()
            assert any('人类尚有能力探索宇宙' in tree.item(key,'text') for key in tree.get_children())
            target=next(key for key in tree.get_children() if '人类尚有能力探索宇宙' in tree.item(key,'text'))
            tree.selection_set(target);tree.event_generate('<<TreeviewSelect>>');app.root.update()
            assert '资料性质：作者解读' in next(w for w in widgets if isinstance(w,tk.Text)).get('1.0','end')
            review=open_review_window(app);review.withdraw();app.root.update()
            review_tree=next(w for w in descendants(review) if isinstance(w,ttk.Treeview))
            assert len(review_tree.get_children())==EXPECTED_SOURCE_ROWS
            source_rows=app.sources.cache.list_chunks()
            assert sum(bool(row['reviewed']) for row in source_rows)==EXPECTED_HUIJI_MATERIALS
            cards=[row for row in source_rows if row['section'].startswith('时间线卡片 ')]
            assert len(cards)==189 and sum(bool(row['reviewed']) for row in cards)==12
            diary=next(row for row in source_rows if row['title']=='D12547号特别行动日记' and row['section']=='全文')
            assert not diary['reviewed'] and diary['warning']=='projected_templates'
            assert '行动编号：D12547' in diary['text'] and '晌午刚抵达' in diary['text']
            review_tree.selection_set(diary['id']);review_tree.event_generate('<<TreeviewSelect>>');app.root.update()
            assert any('晌午刚抵达' in w.get('1.0','end') for w in descendants(review) if isinstance(w,tk.Text))
            assert not app.story.context('D12547号特别行动日记记载了什么')['materials']
            result.update(native_material_window=True,native_worldview_window=True,player_db_untouched=True,live_requests=False)
            result.update(native_source_review_rows=EXPECTED_SOURCE_ROWS,reviewed_rows=EXPECTED_HUIJI_MATERIALS,
                          timeline_cards_total=len(cards),timeline_cards_reviewed=12,timeline_cards_pending=177)
            result.update(native_item_fulltext_pending=True,unreviewed_book_not_in_context=True)
        finally:app.quit()
    args.output.parent.mkdir(exist_ok=True,parents=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':main()
