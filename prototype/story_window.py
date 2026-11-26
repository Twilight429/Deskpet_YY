"""Native material search/import and manual subtitle probe for the first retrieval stage."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from story_store import RESOURCES

KIND_LABELS={'source_excerpt':'网站摘录','summary':'整理梗概','analysis':'作者解读','inference':'推测'}
PERSPECTIVE_LABELS={'witnessed':'亲历','reported':'转述','unknown':'未注明'}


def open_story_window(app):
    store = app.story
    win = tk.Toplevel(app.root)
    win.title("剧情素材 · 检索与校对")
    win.geometry("760x600")
    win.attributes("-topmost", app.topmost)
    frame = ttk.Frame(win, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="选人物可浏览已解锁的经历，也可输入事件或设定检索。",wraplength=720).pack(anchor="w")
    status = tk.StringVar(value=f"进度：{store.progress_label} · 已导入 {len(store.all_materials())} 个片段")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=6)
    row = ttk.Frame(frame)
    row.pack(fill="x", pady=6)
    category = tk.StringVar(value="全部分类")
    category_picker = ttk.Combobox(row, textvariable=category, state="readonly", width=15,
                                  values=["全部分类"] + [c for c in store.categories if c != "内测设定"])
    category_picker.pack(side="left", padx=(0, 6))
    query = tk.StringVar()
    entry = ttk.Entry(row, textvariable=query)
    entry.pack(side="left", fill="x", expand=True)
    character_row = ttk.Frame(frame)
    character_row.pack(fill="x")
    ttk.Label(character_row, text="人物").pack(side="left", padx=(0, 6))
    character = tk.StringVar()
    character_picker = ttk.Combobox(character_row, textvariable=character, state="readonly", width=22)
    character_picker.pack(side="left")
    results_frame = ttk.Frame(frame)
    tree = ttk.Treeview(results_frame, columns=("task", "category"), selectmode="browse", height=6)
    tree.heading("#0", text="片段")
    tree.heading("task", text="开放进度")
    tree.heading("category", text="分类")
    tree.column("#0", width=310)
    tree.column("task", width=215)
    tree.column("category", width=140)
    scrollbar = ttk.Scrollbar(results_frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)
    tree.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")
    details = tk.Text(frame, wrap="word", height=12)
    hits = {}

    def clear_view():
        hits.clear()
        for item in tree.get_children():
            tree.delete(item)
        details.configure(state="normal")
        details.delete("1.0","end")
        details.configure(state="disabled")

    def refresh_characters():
        names = ["全部人物", *store.available_characters()]
        character_picker.configure(values=names)
        if character.get() not in names:
            character_picker.current(0)

    def context_changed(_=None):
        clear_view()
        refresh_characters()
        status.set(f"进度：{store.progress_label} · 已导入 {len(store.all_materials())} 个片段；请重新检索。")

    binding=app.root.bind("<<StoryContextChanged>>",context_changed,add="+")
    def unbind(event):
        if event.widget is win:
            try:app.root.unbind("<<StoryContextChanged>>",binding)
            except tk.TclError:pass
    win.bind("<Destroy>",unbind)

    def search():
        clear_view()
        selected_category = "" if category.get() == "全部分类" else category.get()
        selected_character = "" if character_picker.current() <= 0 else character.get()
        if selected_character and not query.get().strip():
            materials = store.character_materials(selected_character, selected_category)
            empty_reason = "此分类暂无该人物的已解锁资料。"
        else:
            result = store.retrieve(query.get(), limit=20, category=selected_category, character=selected_character)
            materials = result["materials"]
            empty_reason = result["reason"]
        for i, hit in enumerate(materials):
            key = str(i)
            hits[key] = hit
            tree.insert("", "end", iid=key, text=hit.get('display_title',hit["title"]),
                        values=(store.quests[hit["available_after"]]["label"], "、".join(hit["categories"])))
        status.set(f"找到 {len(hits)} 个可用片段。" if hits else empty_reason)

    def select(_=None):
        selection = tree.selection()
        if not selection or selection[0] not in hits:
            return
        hit = hits[selection[0]]
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.insert("end", f"{hit['title']} / {hit['section']}\n来源：{hit['source_url']}\n"
                              f"需完成：{'、'.join(store.quests[q]['label'] for q in [hit['available_after'],*hit.get('required_tasks',[])])}\n"
                              f"资料性质：{KIND_LABELS[hit['kind']]} · 视角：{PERSPECTIVE_LABELS[hit['perspective']]}\n"
                              f"资料模式：{'固定版本' if hit.get('imported_snapshot') else '来源缓存' if hit.get('managed_source') else '本地资料'} · 来源修订：{hit.get('source_revision','unknown')}\n"
                              f"审核方式：{'AI辅助审核' if hit.get('review_method')=='ai_assisted' else '未注明'}\n\n{hit['text']}")
        details.configure(state="disabled")

    def load_pack(path):
        try:
            count = store.import_pack(Path(path))
            app.invalidate_turn()
            app.engine.reset_chat()
            app.root.event_generate("<<StoryContextChanged>>")
            search()
            status.set(f"已导入 {count} 个片段；未校对或尚未解锁内容不会进入回复，旧对话已清空。")
        except (ValueError, OSError) as error:
            messagebox.showinfo("素材导入", str(error), parent=win)

    def import_pack():
        path = filedialog.askopenfilename(parent=win, title="导入已整理的剧情素材", filetypes=[("素材 JSON", "*.json")])
        if path:
            load_pack(path)

    ttk.Button(row, text="检索", command=search, style="Primary.TButton").pack(side="left", padx=6)
    ttk.Button(row, text="导入素材包", command=import_pack).pack(side="left")
    pilot_row=ttk.Frame(frame)
    pilot_row.pack(fill="x",pady=(0,4))
    ttk.Button(pilot_row,text="导入「欲知天将雨」试点",command=lambda:load_pack(RESOURCES/"pilots"/"rewinding_raindrops.json")).pack(side="left")
    from source_window import open_source_window
    ttk.Button(pilot_row,text="来源同步与覆盖",command=lambda:open_source_window(app)).pack(side="right")
    ttk.Label(pilot_row,text="梗概资料；按所选进度开放，不含全部台词。").pack(side="left",padx=8)
    from scene_window import open_scene_window
    ttk.Button(frame,text='确认已看到的单个片段',command=lambda:open_scene_window(app)).pack(anchor='w',pady=(0,4))
    entry.bind("<Return>", lambda _: search())
    character_picker.bind("<<ComboboxSelected>>", lambda _: search())
    category_picker.bind("<<ComboboxSelected>>", lambda _: search())
    refresh_characters()
    footer = ttk.Frame(frame)
    footer.pack(side="bottom", fill="x")
    results_frame.pack(fill="x", pady=6)
    tree.bind("<<TreeviewSelect>>", select)
    details.pack(fill="both", expand=True)
    ttk.Label(footer, text="字幕接入口测试：手动粘贴一条已看到的字幕；不会自动解锁任务。").pack(anchor="w", pady=(8, 4))
    row = ttk.Frame(footer)
    row.pack(fill="x")
    subtitle = ttk.Entry(row)
    subtitle.pack(side="left", fill="x", expand=True)

    def cache_subtitle():
        if store.append_subtitle(subtitle.get()):
            app.invalidate_turn()
            status.set("字幕已加入最近上下文，后续提问会结合它检索。")
        subtitle.delete(0, "end")
    ttk.Button(row, text="缓存字幕", command=lambda: app.safe(cache_subtitle)).pack(side="left", padx=(6, 0))
    return win
