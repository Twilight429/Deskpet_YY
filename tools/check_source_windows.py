"""Native OCR/source-window checks using isolated settings and synthetic sources."""
from pathlib import Path
import sys
import tempfile
import time
import json
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch,Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from pet_app import PetApp
from ocr_window import open_ocr_window
from source_window import open_source_window,open_review_window


def descendants(widget):
    for child in widget.winfo_children():
        yield child;yield from descendants(child)


def main():
    with tempfile.TemporaryDirectory(prefix='source-ui-check-',dir=ROOT/'prototype') as folder:
        app=PetApp(folder)
        try:
            app.root.withdraw()
            player_settings=Path(folder)/'ocr-player.json'
            player_settings.write_text(json.dumps({'player_name':'R1nZe','aliases':['RI nZe']}),encoding='utf-8')
            fake_capture=Mock();fake_capture.windows.return_value=[{'title':'OCR 测试窗口','hwnd':1}]
            with patch('ocr_window.WindowsCapture',return_value=fake_capture):
                ocr=open_ocr_window(app);ocr.withdraw();app.root.update()
                widgets=list(descendants(ocr));combos=[w for w in widgets if isinstance(w,ttk.Combobox)]
                picker=next(w for w in combos if any('OCR 测试窗口' in str(value) for value in w.cget('values')))
                picker.set(picker.cget('values')[0])
                entries=[w for w in widgets if isinstance(w,ttk.Entry) and not isinstance(w,ttk.Combobox)]
                assert entries[0].get()=='R1nZe' and entries[1].get()=='RI nZe'
                begin=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='开始')
                with patch.object(app.ocr,'start') as start,patch('pet_app.messagebox.showinfo') as errors:
                    begin.invoke();app.root.update();errors.assert_not_called();start.assert_called_once()
                    assert start.call_args.args[-2:] == ('R1nZe',['RI nZe'])
                saved=json.loads(player_settings.read_text(encoding='utf-8'))
                assert saved['player_name']=='R1nZe' and saved['aliases']==['RI nZe']
            assert not app.ocr.running
            ocr.destroy();app.root.update()
            win=open_source_window(app);win.withdraw();app.root.update()
            buttons=[w for w in descendants(win) if isinstance(w,ttk.Button)]
            start=next(w for w in buttons if w.cget('text')=='立即同步')
            assert str(start.cget('state'))=='disabled' and not app.sources.running
            page={'pageid':10,'title':'测试人物/经历','revision':'1','wikitext':'== 测试事件 ==\n她在雨中寻找线索。'}
            app.sources.cache.put(page,{'人物经历'})
            review=open_review_window(app);review.withdraw();app.root.update()
            widgets=list(descendants(review));tree=next(w for w in widgets if isinstance(w,ttk.Treeview))
            details=next(w for w in widgets if isinstance(w,tk.Text));gate=next(w for w in widgets if isinstance(w,ttk.Combobox))
            approve=next(w for w in widgets if isinstance(w,ttk.Button) and w.cget('text')=='确认校对并入库')
            assert not details.get('1.0','end').strip() and not app.story.all_materials()
            tree.selection_set(tree.get_children()[0]);tree.event_generate('<<TreeviewSelect>>');app.root.update()
            assert '雨中' in details.get('1.0','end')
            gate.set(app.story.quests['chapter1-act5']['label']);approve.invoke();app.root.update()
            assert len(app.story.all_materials())==1 and not app.story.eligible()
            app.story.set_completed('chapter1-act5');assert len(app.story.eligible())==1
            page['revision']='2';page['wikitext']+='\n后来出现了新线索。';app.sources.cache.put(page,{'人物经历'})
            app.events.put(('source',{'kind':'changed'}));app.poll_events();app.root.update()
            assert not app.story.eligible() and not app.story.all_materials()
            # Rebuild local raw text without a network grant or API client.
            with app.sources.cache.db() as db:
                db.execute("UPDATE pages SET parser_version='old-parser'")
                db.execute("UPDATE chunks SET text='old extraction'")
            rebuild=next(w for w in buttons if w.cget('text')=='重新整理本地原文')
            assert str(rebuild.cget('state'))=='normal' and not app.sources.grant_path.exists()
            with patch('source_sync.MediaWikiSource') as network:
                rebuild.invoke();deadline=time.monotonic()+5
                while app.sources.running and time.monotonic()<deadline:
                    app.root.update();time.sleep(.02)
                assert not app.sources.running;network.assert_not_called()
            app.poll_events();app.root.update()
            assert app.sources.cache.state('last_projection_rebuild')['status']=='success'
            assert '后来出现了新线索' in app.sources.cache.list_chunks()[0]['text']
            assert not app.story.all_materials() and not app.sources.settings['automatic']
            # Exercise the actual background XML importer without any real wiki
            # requests. The synthetic grant lives only in this temporary app.
            from test_source_export import write_export,page
            from test_source_sync import grant_data
            grant=Path(folder)/'test-grant.json'
            grant.write_text(json.dumps({**grant_data(),'seed_pages':[]}),encoding='utf-8')
            app.sources.install_grant(grant)
            exported=Path(folder)/'test-export.xml'
            write_export(exported,[page('测试导入人物/经历',80,'[[分类:剧情梗概]]\n== 测试片段 ==\n一段待审核的故事')])
            app.sources.import_export(exported)
            deadline=time.monotonic()+5
            while app.sources.running and time.monotonic()<deadline:
                app.root.update();time.sleep(.02)
            assert not app.sources.running
            app.poll_events();app.root.update()
            assert app.sources.cache.coverage()['last_run']['input_kind']=='local_mediawiki_xml'
            assert not app.sources.cache.coverage()['source_scope_complete']
            assert any(row['title']=='测试导入人物/经历' for row in app.sources.cache.list_chunks())
            assert not app.story.all_materials()
            for window in (review,win):window.destroy()
            print('Native OCR and source windows passed: nickname parameters, disabled network default, review, progress gates, revision withdrawal, grant-free local rebuild and background XML quarantine. No live requests or real capture.')
        finally:app.quit()


if __name__=='__main__':main()
