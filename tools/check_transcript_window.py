"""Exercise the real native preview window with isolated local inputs only."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from transcript_window import open_transcript_window
from test_transcript_preview import sample


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def main():
    root=tk.Tk();root.withdraw();errors=[]
    root.report_callback_exception=lambda *error:errors.append(str(error))
    with tempfile.TemporaryDirectory(prefix='transcript-ui-') as directory:
        folder=Path(directory)
        data=folder/'fragments.jsonl'
        rows=[{**sample(),'id':'chapter-'+str(i),'story_name':'测试任务'+str(i)} for i in range(205)]
        data.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),encoding='utf-8')
        invalid=folder/'bad.jsonl';invalid.write_text('{}\n',encoding='utf-8')
        app=SimpleNamespace(root=root,topmost=False,data_dir=folder)
        def wait_for(predicate):
            deadline=time.monotonic()+5
            while not predicate() and time.monotonic()<deadline:
                root.update();time.sleep(.01)
            assert predicate(), 'UI operation did not complete'
        try:
            win=open_transcript_window(app);win.withdraw();root.update()
            widgets=list(children(win))
            buttons={str(w.cget('text')):w for w in widgets if isinstance(w,ttk.Button)}
            tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            detail=next(w for w in widgets if isinstance(w,tk.Text))
            entry=next(w for w in widgets if isinstance(w,ttk.Entry))
            with patch('transcript_window.filedialog.askopenfilename',return_value=str(data)):
                buttons['打开本机预览'].invoke()
                wait_for(lambda:len(tree.get_children())==200)
            buttons['下一页'].invoke();root.update();assert len(tree.get_children())==5
            buttons['上一页'].invoke();root.update();assert len(tree.get_children())==200
            entry.insert(0,'秧秧');buttons['查找'].invoke();root.update();assert len(tree.get_children())==200
            tree.selection_set(tree.get_children()[0]);tree.event_generate('<<TreeviewSelect>>');root.update()
            content=detail.get('1.0','end')
            assert '备选 1' in content and '备选 2' in content and '不进入对话' in content
            with patch('transcript_window.filedialog.askopenfilename',return_value=str(invalid)),patch('transcript_window.messagebox.showinfo') as message:
                buttons['打开本机预览'].invoke()
                wait_for(lambda:message.called)
                assert len(tree.get_children())==200
            # Destroying a parent cancels polling while an unfinished worker returns.
            finish=threading.Event();started=threading.Event()
            def slow(_):
                started.set();finish.wait(3);return rows
            with patch('transcript_window.filedialog.askopenfilename',return_value=str(data)),patch('transcript_window.load_preview',side_effect=slow):
                buttons['打开本机预览'].invoke()
                assert started.wait(1)
                win.destroy();finish.set()
                for _ in range(15):root.update();time.sleep(.01)
            assert not errors,errors
            assert sorted(p.name for p in folder.iterdir())==['bad.jsonl','fragments.jsonl']
            result={'passed':True,'rows':205,'pagination':True,'speaker_search':True,
                    'branch_labels':True,'bad_load_preserves_view':True,
                    'close_during_load':True,'local_data_files_unchanged':True,
                    'live_network_or_player_database_used':False}
            out=ROOT/'prototype/data/checks/transcript-window.json'
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            print(json.dumps(result))
        finally:root.destroy()


if __name__=='__main__':main()
