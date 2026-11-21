"""Native pilot workflow smoke check with isolated data and no model requests."""
import ctypes
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"prototype"))
from pet_app import PetApp
from story_window import open_story_window
from scene_window import open_scene_window
from progress_window import open_progress_window
from plain_dialogue import prepare,commit


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def main():
    if sys.platform=="win32":
        try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError,OSError):pass
    with tempfile.TemporaryDirectory(prefix="browser-check-",dir=ROOT/"prototype") as folder:
        app=PetApp(folder)
        try:
            app.open_panel("settings");app.panel.withdraw();app.root.withdraw()
            progress_picker=next(w for w in descendants(app.panel) if isinstance(w,ttk.Combobox)
                                 and '尚未开始主线' in w.cget('values'))
            main_labels=tuple(task['label'] for task in app.story.catalog['quests']
                              if task.get('kind','潮汐任务')=='潮汐任务')
            assert progress_picker.cget('values')==('尚未开始主线',*main_labels)
            win=open_story_window(app);app.root.update()
            widgets=list(descendants(win))
            load=next(w for w in widgets if isinstance(w,ttk.Button) and "导入「欲知天将雨」" in w.cget("text"))
            load.invoke();app.root.update()
            assert len(app.story.all_materials())==19 and app.story.completed_id==""
            query=next(w for w in widgets if isinstance(w,ttk.Entry) and not isinstance(w,ttk.Combobox))
            tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            details=next(w for w in widgets if isinstance(w,tk.Text))
            search=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget("text")=="检索")
            characters=next(w for w in widgets if isinstance(w,ttk.Combobox)
                            and '全部人物' in w.cget('values'))
            assert tuple(characters.cget('values'))==('全部人物',)
            query.insert(0,"秋水为什么交换情报");search.invoke();app.root.update()
            assert not tree.get_children()
            app.progress_var.set(app.story.quests["chapter1-act5"]["label"])
            app.set_story_progress();search.invoke();app.root.update()
            assert tree.get_children()
            tree.selection_set(tree.get_children()[0]);tree.event_generate("<<TreeviewSelect>>");app.root.update()
            assert "信标" in details.get("1.0","end")
            query.delete(0,'end')
            assert '秋水' in characters.cget('values')
            characters.set('秋水');characters.event_generate('<<ComboboxSelected>>');app.root.update()
            expected=app.story.character_materials('秋水')
            assert expected and len(tree.get_children())==len(expected)
            assert all(tree.set(row,'task')==app.story.quests[item['available_after']]['label']
                       for row,item in zip(tree.get_children(),expected))
            query.insert(0,'秋水为什么交换情报');search.invoke();app.root.update()
            assert tree.get_children() and len(tree.get_children())<=len(expected)
            tree.selection_set(tree.get_children()[0]);tree.event_generate("<<TreeviewSelect>>");app.root.update()
            assert '信标' in details.get('1.0','end')
            app.progress_var.set(app.story.quests["chapter1-act4"]["label"])
            app.set_story_progress();app.root.update()
            assert not tree.get_children() and not details.get("1.0","end").strip()
            assert '秋水' not in characters.cget('values') and characters.get()=='全部人物'
            app.progress_var.set(app.story.quests["chapter1-act5"]["label"])
            app.set_story_progress();search.invoke();app.root.update()
            tree.selection_set(tree.get_children()[0]);tree.event_generate("<<TreeviewSelect>>");app.root.update()
            assert details.get("1.0","end").strip()
            query.delete(0,"end");query.insert(0,"量子计算机的门电路");search.invoke();app.root.update()
            assert not tree.get_children() and not details.get("1.0","end").strip()
            app.progress_var.set(app.story.quests['chapter1-act4']['label']);app.set_story_progress();app.root.update()
            scene=open_scene_window(app);app.root.update()
            widgets=list(descendants(scene))
            scene_entry=next(w for w in widgets if isinstance(w,ttk.Entry))
            scene_trees=[w for w in widgets if isinstance(w,ttk.Treeview)]
            scene_details=next(w for w in widgets if isinstance(w,tk.Text))
            notebook=next(w for w in widgets if isinstance(w,ttk.Notebook))
            actions={w.cget('text'):w for w in widgets if isinstance(w,ttk.Button)}
            scene_entry.insert(0,'秋水交换情报');actions['查找'].invoke();app.root.update()
            assert 'rain-deal' in scene_trees[0].get_children()
            scene_trees[0].selection_set('rain-deal');scene_trees[0].event_generate('<<TreeviewSelect>>');app.root.update()
            assert '回收信标' not in scene_details.get('1.0','end')
            actions['查看正文（可能剧透）'].invoke();app.root.update()
            assert '回收信标' in scene_details.get('1.0','end')
            assert 'rain-deal' not in {m['id'] for m in app.story.eligible()}
            pending=prepare(app.engine,'尚未确认时的提问');app.last_audio='stale.wav';app.last_spoken_text='旧进度回复'
            actions['确认我已看到该片段'].invoke();app.root.update()
            assert app.story.completed_id=='chapter1-act4'
            assert 'rain-deal' in {m['id'] for m in app.story.eligible()}
            assert 'rain-beacon' not in {m['id'] for m in app.story.eligible()}
            assert not commit(app.engine,pending,'过期回复') and app.last_audio is None and not app.last_spoken_text
            notebook.select(1);app.root.update()
            scene_trees[1].selection_set('rain-deal');scene_trees[1].event_generate('<<TreeviewSelect>>');app.root.update()
            app.story.append_subtitle('撤销前的字幕')
            actions['撤销片段确认'].invoke();app.root.update()
            assert 'rain-deal' not in {m['id'] for m in app.story.eligible()}
            assert not app.story.recent_subtitles() and app.story.completed_id=='chapter1-act4'
            scene.destroy()
            progress=open_progress_window(app);app.root.update()
            widgets=list(descendants(progress));task_tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            task_query=next(w for w in widgets if isinstance(w,ttk.Entry))
            pickers=[w for w in widgets if isinstance(w,ttk.Combobox)]
            kind_picker=next(w for w in pickers if '伴星任务' in w.cget('values'))
            chapter_picker=next(w for w in pickers if '第一章' in w.cget('values'))
            actions={w.cget('text'):w for w in widgets if isinstance(w,ttk.Button)}
            actions['清空选择'].invoke()
            kind_picker.set('伴星任务');app.root.update()
            assert len(task_tree.get_children())==12
            companion=next(q['id'] for q in app.story.quests.values() if q.get('source_title')=='伴星任务/长夜将明')
            task_tree.selection_set(companion);actions['切换所选任务'].invoke()
            kind_picker.set('全部任务');app.root.update()
            assert task_tree.set(companion,'selected')=='✓'
            actions['清空选择'].invoke()
            task_tree.selection_set('prologue-1');actions['切换所选任务'].invoke()
            chapter_picker.set('第一章');app.root.update()
            task_query.insert(0,'第五幕');app.root.update()
            assert task_tree.get_children()==('chapter1-act5',)
            task_tree.selection_set('chapter1-act5');actions['切换所选任务'].invoke()
            task_query.delete(0,'end');chapter_picker.set('全部章节');app.root.update()
            assert task_tree.set('prologue-1','selected')=='✓' and task_tree.set('chapter1-act5','selected')=='✓'
            pending=prepare(app.engine,'旧的进度提问');actions['保存已完成任务'].invoke();app.root.update()
            assert app.story.completed()=={'prologue-1','chapter1-act5'}
            assert not commit(app.engine,pending,'旧进度回复')
            assert str(app.progress_chain_control.cget('state'))=='disabled'
            app.progress_var.set(app.story.quests['chapter1-act4']['label']);app.set_story_progress();app.root.update()
            assert app.story.progress_mode=='single' and app.story.completed()=={'chapter1-act4'}
            assert str(app.progress_chain_control.cget('state'))=='normal'
            print("Native pilot flow passed: character browsing and rollback, retrieval, scene preview/confirmation/revoke, task choices, filter retention, normal-mode restore and stale-context invalidation.")
        finally:
            app.quit()


if __name__=="__main__":
    main()
