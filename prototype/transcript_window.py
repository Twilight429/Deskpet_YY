"""Native organizer-only browser for local, unapproved transcript previews."""
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from transcript_preview import load_preview, searchable, render_chapter, chapter_title


def open_transcript_window(app):
    win = tk.Toplevel(app.root)
    win.title('补充剧情预览 · 整理者使用')
    win.geometry('960x720')
    win.minsize(760, 560)
    win.attributes('-topmost', app.topmost)
    frame = ttk.Frame(win, padding=12)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text='整理用，可能包含后续剧情。这里只查看本机待审原文；不会修改进度或加入对话。', wraplength=900).pack(anchor='w')
    status = tk.StringVar(value='请打开已生成的章节预览文件。')
    ttk.Label(frame, textvariable=status, wraplength=900).pack(anchor='w', pady=6)
    toolbar = ttk.Frame(frame)
    toolbar.pack(fill='x', pady=4)
    query = tk.StringVar()
    ttk.Label(toolbar, text='人物 / 任务 / 原文').pack(side='left')
    entry = ttk.Entry(toolbar, textvariable=query)
    entry.pack(side='left', fill='x', expand=True, padx=6)
    treebox = ttk.Frame(frame)
    treebox.pack(fill='x', pady=6)
    tree = ttk.Treeview(treebox, columns=('chapter', 'mapping'), selectmode='browse', height=9)
    for key, label, width in [('#0', '任务', 270), ('chapter', '章节', 390), ('mapping', '任务对应', 150)]:
        tree.heading(key, text=label)
        tree.column(key, width=width)
    tree.pack(side='left', fill='x', expand=True)
    scrollbar = ttk.Scrollbar(treebox, orient='vertical', command=tree.yview)
    scrollbar.pack(side='right', fill='y')
    tree.configure(yscrollcommand=scrollbar.set)
    paging = ttk.Frame(frame)
    paging.pack(fill='x')
    body = ttk.Frame(frame)
    body.pack(fill='both', expand=True)
    detail = tk.Text(body, wrap='word', state='disabled')
    detail.pack(side='left', fill='both', expand=True)
    scroll = ttk.Scrollbar(body, orient='vertical', command=detail.yview)
    scroll.pack(side='right', fill='y')
    detail.configure(yscrollcommand=scroll.set)
    rows, index, shown = [], {}, {}
    results = queue.Queue()
    busy, generation, timer, closed, page = False, 0, None, False, 0
    page_size = 200
    def clear_detail():
        detail.configure(state='normal')
        detail.delete('1.0', 'end')
        detail.configure(state='disabled')
    def search(reset=True):
        nonlocal page
        if reset:
            page = 0
        tree.delete(*tree.get_children())
        shown.clear()
        clear_detail()
        term = query.get().strip().casefold()
        matches = [row for row in rows if not term or term in index[row['id']]]
        labels = {'candidate':'名称候选', 'ambiguous':'多个候选', 'unmatched':'未匹配'}
        start = page * page_size
        for number, row in enumerate(matches[start:start+page_size]):
            key = str(number)
            shown[key] = row
            tree.insert('', 'end', iid=key, text=row.get('story_name', ''),
                        values=(chapter_title(row), labels.get(row.get('mapping_status'), '待核对')))
        previous.configure(state='normal' if page else 'disabled')
        following.configure(state='normal' if start + page_size < len(matches) else 'disabled')
        status.set(f'预览快照共 {len(rows)} 个章节；匹配 {len(matches)} 个，显示 {start+1 if matches else 0}–{min(start+page_size, len(matches))}。均未发布。')
    def change_page(delta):
        nonlocal page
        page = max(0, page + delta)
        search(reset=False)
    previous = ttk.Button(paging, text='上一页', command=lambda:change_page(-1), state='disabled')
    previous.pack(side='left')
    following = ttk.Button(paging, text='下一页', command=lambda:change_page(1), state='disabled')
    following.pack(side='left', padx=6)
    def select(_=None):
        if tree.selection() and tree.selection()[0] in shown:
            text = render_chapter(shown[tree.selection()[0]])
            detail.configure(state='normal')
            detail.delete('1.0', 'end')
            detail.insert('end', text)
            detail.configure(state='disabled')
    def choose():
        nonlocal busy, generation
        if busy:
            return
        path = filedialog.askopenfilename(parent=win, title='打开本机待审章节预览',
                initialdir=Path(app.data_dir)/'source-probes'/'yakita-collection',
                filetypes=[('章节预览', '*.jsonl')])
        if not path:
            return
        busy = True
        generation += 1
        current = generation
        open_button.configure(state='disabled')
        status.set('正在读取本机预览，不访问网站……')
        def worker():
            try:
                loaded = load_preview(path)
                results.put((current, loaded, {row['id']:searchable(row) for row in loaded}, None))
            except (OSError, ValueError, RecursionError) as error:
                results.put((current, None, None, str(error)))
        threading.Thread(target=worker, daemon=True).start()
    def poll():
        nonlocal busy, rows, index, timer
        try:
            current, loaded, terms, error = results.get_nowait()
            if current == generation:
                busy = False
                open_button.configure(state='normal')
                if error:
                    status.set('文件读取失败，原有预览保留。')
                    messagebox.showinfo('补充剧情预览', error, parent=win)
                else:
                    rows, index = loaded, terms
                    search()
        except queue.Empty:
            pass
        timer = win.after(100, poll)
    ttk.Button(toolbar, text='查找', command=search).pack(side='left', padx=4)
    open_button = ttk.Button(toolbar, text='打开本机预览', command=choose)
    open_button.pack(side='left')
    entry.bind('<Return>', lambda _:search())
    tree.bind('<<TreeviewSelect>>', select)
    def cleanup(event=None):
        nonlocal generation, closed
        if (event is not None and event.widget is not win) or closed:
            return
        closed = True
        generation += 1
        if timer:
            try:
                win.after_cancel(timer)
            except tk.TclError:
                pass
    def close():
        cleanup()
        win.destroy()
    win.bind('<Destroy>', cleanup, add='+')
    win.protocol('WM_DELETE_WINDOW', close)
    win.bind('<Escape>', lambda _:close())
    poll()
    return win
