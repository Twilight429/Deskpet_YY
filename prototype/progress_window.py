"""Choose exactly which quests were completed, including non-contiguous play."""
import tkinter as tk
from tkinter import ttk,messagebox


def open_progress_window(app):
    store=app.story;selected=set(store.completed())
    baseline=(store.progress_mode,frozenset(selected),store.completed_id)
    win=tk.Toplevel(app.root);win.title('逐项选择已完成任务');win.geometry('760x600');win.minsize(650,500)
    win.attributes('-topmost',app.topmost)
    body=ttk.Frame(win,padding=12);body.pack(fill='both',expand=True)
    ttk.Label(body,text='勾选你实际完成的任务。保存后只确认这些任务，不自动补选前置任务。',wraplength=710).pack(anchor='w')
    ttk.Label(body,text='双击一行或按空格切换；筛选只影响显示，不会丢弃已选任务。',wraplength=670).pack(anchor='w',pady=6)
    query=tk.StringVar();entry=ttk.Entry(body,textvariable=query);entry.pack(fill='x',pady=6)
    filters=ttk.Frame(body);filters.pack(fill='x',pady=(0,6))
    kind=tk.StringVar(value='全部任务');chapter=tk.StringVar(value='全部章节')
    kinds=list(dict.fromkeys(q.get('kind','潮汐任务') for q in store.catalog['quests']))
    chapters=list(dict.fromkeys(q['chapter'] for q in store.catalog['quests'] if q.get('chapter')))
    kind_picker=ttk.Combobox(filters,textvariable=kind,values=['全部任务',*kinds],state='readonly',width=17)
    chapter_picker=ttk.Combobox(filters,textvariable=chapter,values=['全部章节',*chapters],state='readonly',width=17)
    kind_picker.pack(side='left');chapter_picker.pack(side='left',padx=8)
    footer=ttk.Frame(body);footer.pack(side='bottom',fill='x')
    pane=ttk.Frame(body);pane.pack(fill='both',expand=True)
    tree=ttk.Treeview(pane,columns=('kind','selected'),selectmode='browse',height=12)
    tree.heading('#0',text='任务');tree.heading('kind',text='类型');tree.heading('selected',text='已完成')
    tree.column('#0',width=460);tree.column('kind',width=90,stretch=False);tree.column('selected',width=65,stretch=False)
    bar=ttk.Scrollbar(pane,orient='vertical',command=tree.yview);bar.pack(side='right',fill='y')
    tree.configure(yscrollcommand=bar.set);tree.pack(fill='both',expand=True)
    status=tk.StringVar();ttk.Label(footer,textvariable=status).pack(anchor='w',pady=8)
    note=tk.StringVar();ttk.Label(footer,textvariable=note,wraplength=710).pack(anchor='w',pady=(0,8))
    def render(*_):
        focus=tree.selection();tree.delete(*tree.get_children());needle=query.get().strip().casefold()
        for task in store.catalog['quests']:
            task_kind=task.get('kind','潮汐任务')
            if kind.get()!='全部任务' and task_kind!=kind.get():continue
            if chapter.get()!='全部章节' and task.get('chapter')!=chapter.get():continue
            aliases=task.get('aliases',[])
            aliases=aliases if isinstance(aliases,list) and all(isinstance(x,str) for x in aliases) else []
            text=' '.join([task['label'],task['id'],*aliases]).casefold()
            if needle and needle not in text:continue
            tree.insert('','end',iid=task['id'],text=task['label'],values=(task_kind,'✓' if task['id'] in selected else ''))
        if focus and tree.exists(focus[0]):tree.selection_set(focus[0])
        status.set(f'已选择 {len(selected)} 项；当前显示 {len(tree.get_children())} 项。')
        describe()
    def describe(_=None):
        if not tree.selection():note.set('前置关系按来源明确字段维护；网站缺页任务暂未加入菜单。');return
        task=store.quests[tree.selection()[0]]
        if task.get('unresolved_requires'):
            note.set('来源前置关系存在问题，仅按你的实际完成情况确认：'+'、'.join(task['unresolved_requires']))
        else:
            deps='、'.join(store.quests[key]['label'] for key in task['requires']) or '来源未列出'
            note.set('前置任务：'+deps)
    def toggle(_=None):
        if _ is not None and getattr(_,'num',None)==1:
            key=tree.identify_row(_.y)
            if not key:return 'break'
            tree.selection_set(key)
        if tree.selection():
            key=tree.selection()[0]
            if key in selected:selected.remove(key)
            else:selected.add(key)
            render()
        return 'break'
    def clear():selected.clear();render()
    def save():
        try:
            store.set_confirmed_tasks(selected)
            app.ocr.invalidate_context();app.ocr_last='';app.invalidate_turn();app.engine.reset_chat()
            app.root.event_generate('<<StoryContextChanged>>')
            if app.panel and app.panel.winfo_exists() and app.current_page=='settings':app.render_page('settings')
            win.destroy()
        except (ValueError,OSError) as error:messagebox.showinfo('任务进度',str(error),parent=win)
    row=ttk.Frame(footer);row.pack(fill='x',pady=4)
    ttk.Button(row,text='切换所选任务',command=toggle).pack(side='left')
    ttk.Button(row,text='清空选择',command=clear).pack(side='left',padx=6)
    ttk.Button(row,text='保存已完成任务',command=save,style='Primary.TButton').pack(side='right')
    query.trace_add('write',render);kind.trace_add('write',render);chapter.trace_add('write',render)
    tree.bind('<Double-1>',toggle);tree.bind('<space>',toggle);tree.bind('<<TreeviewSelect>>',describe)
    def context_changed(_=None):
        nonlocal baseline
        current=(store.progress_mode,frozenset(store.completed()),store.completed_id)
        changed=current!=baseline
        if changed:selected.clear();selected.update(current[1]);baseline=current
        render()
        if changed:status.set('主线进度已在其他窗口改变，已重新载入；请核对后再保存。')
    binding=app.root.bind('<<StoryContextChanged>>',context_changed,add='+')
    def destroyed(event):
        if event.widget is win:
            try:app.root.unbind('<<StoryContextChanged>>',binding)
            except tk.TclError:pass
    win.bind('<Destroy>',destroyed)
    win.bind('<Escape>',lambda _:win.destroy());render();return win
