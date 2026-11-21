"""Native view of character events already revealed by player progress."""
import tkinter as tk
from tkinter import ttk

from character_story import TIMELINES


def open_character_story_window(app):
    window = tk.Toplevel(app.root)
    window.title("人物剧情 · 回顾")
    window.geometry("750x530")
    window.minsize(620, 420)
    window.attributes("-topmost", app.topmost)
    body = ttk.Frame(window, padding=12)
    body.pack(fill="both", expand=True)

    controls = ttk.Frame(body)
    controls.pack(fill="x")
    ttk.Label(controls, text="人物").pack(side="left", padx=(0, 6))
    picker = ttk.Combobox(controls, values=list(TIMELINES), state="readonly", width=14)
    picker.pack(side="left")
    picker.current(0)
    ttk.Label(controls, text="按剧情揭晓顺序回顾已解锁的经历").pack(side="left", padx=10)
    status = tk.StringVar()
    ttk.Label(body, textvariable=status, wraplength=640).pack(anchor="w", pady=8)

    rows = ttk.Frame(body)
    rows.pack(fill="x")
    table = ttk.Treeview(rows, columns=("task",), selectmode="browse", height=8)
    table.heading("#0", text="经历")
    table.heading("task", text="剧情出处")
    table.column("#0", width=320)
    table.column("task", width=295)
    table.pack(side="left", fill="x", expand=True)
    scrollbar = ttk.Scrollbar(rows, orient="vertical", command=table.yview)
    scrollbar.pack(side="right", fill="y")
    table.configure(yscrollcommand=scrollbar.set)
    details = tk.Text(body, wrap="word", state="disabled", height=10)
    details.pack(fill="both", expand=True, pady=(8, 0))
    events = []

    def show(text):
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.insert("1.0", text)
        details.configure(state="disabled")

    def select(_=None):
        selected = table.selection()
        if not selected:
            return
        event = events[int(selected[0])]
        sources = "\n".join(f"{item['title']}\n{item['url']}" for item in event["sources"])
        show(f"{event['summary']}\n\n{event['task']}\n{sources}")

    def refresh(_=None):
        table.delete(*table.get_children())
        show("")
        events[:] = app.story.character_timeline(picker.get())
        for index, event in enumerate(events):
            table.insert("", "end", iid=str(index), text=event["title"], values=(event["task"],))
        status.set(f"剧情进度 · {app.story.progress_label}")
        if not events:
            show("在当前确认的进度里，暂时没有可回顾的经历。")

    binding = app.root.bind("<<StoryContextChanged>>", refresh, add="+")

    def unbind(event):
        if event.widget is window:
            try:
                app.root.unbind("<<StoryContextChanged>>", binding)
            except tk.TclError:
                pass

    picker.bind("<<ComboboxSelected>>", refresh)
    table.bind("<<TreeviewSelect>>", select)
    window.bind("<Destroy>", unbind)
    refresh()
    return window
