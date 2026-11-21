"""Explicit scene confirmation for players currently part-way through a quest."""
import tkinter as tk
from tkinter import ttk,messagebox


def open_scene_window(app):
    store=app.story;win=tk.Toplevel(app.root);win.title('确认已看到的剧情片段');win.geometry('790x590');win.minsize(700,520)
    win.attributes('-topmost',app.topmost)
    frame=ttk.Frame(win,padding=12);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='只确认你实际看过的片段；候选小节标题也可能包含剧透。确认单片段不会完成整项任务。',wraplength=750).pack(anchor='w')
    status=tk.StringVar(value='输入人物或眼前事件查找。不会自动分析字幕或改变任务进度。')
    ttk.Label(frame,textvariable=status,wraplength=750).pack(anchor='w',pady=6)
    row=ttk.Frame(frame);row.pack(fill='x',pady=6)
    query=tk.StringVar();entry=ttk.Entry(row,textvariable=query);entry.pack(side='left',fill='x',expand=True)
    tabs=ttk.Notebook(frame);tabs.pack(fill='both',expand=True,pady=6)
    trees=[];rows=[{},{}]
    for title in ('查找待确认片段','已确认片段'):
        pane=ttk.Frame(tabs);tabs.add(pane,text=title)
        tree=ttk.Treeview(pane,columns=('section','quest'),selectmode='browse',height=7)
        tree.heading('#0',text='片段');tree.heading('section',text='小节');tree.heading('quest',text='所属任务')
        tree.column('#0',width=230);tree.column('section',width=230);tree.column('quest',width=260)
        bar=ttk.Scrollbar(pane,orient='vertical',command=tree.yview);bar.pack(side='right',fill='y')
        tree.configure(yscrollcommand=bar.set);tree.pack(fill='both',expand=True);trees.append(tree)
    details=tk.Text(frame,height=6,wrap='word');details.pack(fill='both',expand=True,pady=6);details.configure(state='disabled')
    buttons=ttk.Frame(frame);buttons.pack(fill='x',pady=6)
    def write(text):
        details.configure(state='normal');details.delete('1.0','end');details.insert('end',text);details.configure(state='disabled')
    def selected():
        tab=tabs.index(tabs.select());keys=trees[tab].selection()
        return rows[tab].get(keys[0]) if keys else None
    def update_actions(_=None):
        item=selected();tab=tabs.index(tabs.select())
        confirm.configure(state='normal' if item and tab==0 else 'disabled')
        revoke.configure(state='normal' if item and tab==1 else 'disabled')
        preview.configure(state='normal' if item else 'disabled')
        write(f"{item['title']} / {item['section']}\n所属任务：{item['quest_label']}\n来源：{item['source_url']}\n\n正文默认隐藏；可主动查看后核对是否已完整看到。" if item else '')
    def fill(index,items):
        tree=trees[index];tree.delete(*tree.get_children());rows[index].clear()
        for item in items:
            rows[index][item['id']]=item;tree.insert('','end',iid=item['id'],text=item['title'],values=(item['section'],item['quest_label']))
    def refresh(_=None):
        fill(0,[]);fill(1,store.confirmed_scenes());update_actions()
        status.set(f'主线起点：{store.progress_label}；请重新查找待确认的片段。')
    def search():
        if not query.get().strip():
            status.set('请先输入人物或眼前事件。');return
        items=store.scene_candidates(query.get());fill(0,items);tabs.select(0);update_actions()
        status.set(f'找到 {len(items)} 个符合前置进度的待确认片段。未校对、内测及更晚阶段的资料不会列出。')
    def from_subtitle():
        items=store.recent_subtitles(limit=1)
        if not items:raise ValueError('暂无近期字幕，可手动输入。')
        query.set(items[-1]['text']);search()
    def safe(fn):
        try:fn()
        except (ValueError,OSError) as error:messagebox.showinfo('片段确认',str(error),parent=win)
    def changed(clear_subtitles=False):
        if clear_subtitles:
            app.ocr.invalidate_context();store.clear_subtitles();app.ocr_last=''
        app.invalidate_turn();app.engine.reset_chat();app.root.event_generate('<<StoryContextChanged>>')
    def accept():
        item=selected()
        if item is None:return
        store.confirm_seen(item['id'],item['fingerprint']);changed()
        status.set('已确认该片段；任务完成进度保持原值，旧对话与语音引用已清除。')
    def remove():
        item=selected()
        if item is None:return
        store.unconfirm_seen(item['id']);changed(clear_subtitles=True)
        status.set('已撤销单片段确认，并清空相关旧会话与字幕。')
    def show_text():
        item=selected()
        if item:write(store.scene_preview(item['id'],item['fingerprint']))
    ttk.Button(row,text='查找',command=lambda:safe(search)).pack(side='left',padx=6)
    ttk.Button(row,text='用最近字幕查找',command=lambda:safe(from_subtitle)).pack(side='left')
    confirm=ttk.Button(buttons,text='确认我已看到该片段',command=lambda:safe(accept));confirm.pack(side='left')
    revoke=ttk.Button(buttons,text='撤销片段确认',command=lambda:safe(remove));revoke.pack(side='left',padx=6)
    preview=ttk.Button(buttons,text='查看正文（可能剧透）',command=lambda:safe(show_text));preview.pack(side='right')
    for tree in trees:tree.bind('<<TreeviewSelect>>',update_actions)
    tabs.bind('<<NotebookTabChanged>>',update_actions);entry.bind('<Return>',lambda _:safe(search))
    binding=app.root.bind('<<StoryContextChanged>>',refresh,add='+')
    def destroyed(event):
        if event.widget is win:
            try:app.root.unbind('<<StoryContextChanged>>',binding)
            except tk.TclError:pass
    win.bind('<Destroy>',destroyed);win.bind('<Escape>',lambda _:win.destroy());refresh();return win
