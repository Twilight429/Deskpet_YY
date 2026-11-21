"""Exercise the scheduler and real HTTP transport against a local synthetic API.

The simulated due time avoids waiting six hours. This is not a live Huiji sync
test and supplies no real authorization record. Production data is untouched.
"""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from source_controller import SourceController
from story_store import StoryStore
from test_source_sync import grant_data


class Scenario:
    revision='1001'
    fail_body=False
    denied=False
    def __init__(self):self.requests=[]


def handler(scenario):
    class Api(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            query={key:values[0] for key,values in parse_qs(urlsplit(self.path).query).items()}
            scenario.requests.append(query)
            if scenario.denied:
                self.send_response(403);self.send_header('cf-mitigated','challenge');self.end_headers()
                self.wfile.write(b'<html>Local synthetic challenge</html>');return
            if query.get('list')=='categorymembers':
                result={'query':{'categorymembers':[{'title':'测试人物/经历','pageid':10,'ns':0,'type':'page'}]}}
            elif query.get('prop')=='info|categories':
                result={'query':{'pages':[{'title':'测试人物/经历','pageid':10,'lastrevid':int(scenario.revision),
                                         'categories':[{'title':'分类:剧情梗概'}]}]}}
            elif query.get('prop')=='revisions':
                if scenario.fail_body:
                    self.send_response(503);self.end_headers();self.wfile.write(b'Synthetic body failure');return
                result={'query':{'pages':[{'title':'测试人物/经历','pageid':10,'revisions':[{
                    'revid':int(scenario.revision),'timestamp':'2026-11-14T00:00:00Z',
                    'slots':{'main':{'content':'== 测试事件 ==\n同一剧情资料的修订 '+scenario.revision}}}]}]}}
            else:
                self.send_response(400);self.end_headers();return
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(json.dumps(result,ensure_ascii=False).encode())
    return Api


def finish(controller):
    thread=controller.thread
    assert thread is not None
    thread.join(20)
    assert not thread.is_alive(),'Synthetic source job timed out; do not start a duplicate.'


def main():
    scenario=Scenario();server=ThreadingHTTPServer(('127.0.0.1',0),handler(scenario))
    server_thread=threading.Thread(target=server.serve_forever,daemon=True);server_thread.start()
    result={'input_kind':'local_synthetic_mediawiki_http','live_huiji_requests':False,'simulated_due_time':True}
    try:
        with tempfile.TemporaryDirectory(prefix='sync-protocol-check-',dir=ROOT/'prototype') as folder:
            data=Path(folder);grant=data/'fixture-grant.json'
            grant.write_text(json.dumps({**grant_data(),'seed_pages':[]}),encoding='utf-8')
            player=StoryStore(data/'story.sqlite3');events=[];controller=None
            def emit(event):
                events.append(event)
                if event['kind'] in ('changed','finished'):
                    player.import_materials(controller.cache.reviewed_materials(),replace_source='huiji')
            origin='http://127.0.0.1:'+str(server.server_port)
            with patch('source_sync.ORIGIN',origin):
                controller=SourceController(data,emit)
                try:
                    controller.install_grant(grant);controller.configure(True,1)
                    controller.tick();finish(controller)
                    assert controller.cache.revision('测试人物/经历')=='1001'
                    chunk=controller.cache.list_chunks()[0]
                    controller.cache.review(chunk['id'],'chapter1-act5',player,'1001')
                    player.import_materials(controller.cache.reviewed_materials(),replace_source='huiji')
                    player.set_completed('chapter1-act5');assert len(player.eligible())==1
                    before=len(scenario.requests);controller.tick();assert len(scenario.requests)==before
                    result['initial_sync_and_not_due_scheduler']=True

                    scenario.revision='1002';scenario.fail_body=True;controller.next_run=0
                    controller.tick();finish(controller)
                    assert controller.cache.highest_revision(10)=='1002'
                    assert not player.all_materials() and controller.settings['automatic']
                    before=len(scenario.requests);controller.tick();assert len(scenario.requests)==before
                    result['failed_new_body_withdraws_old_material_and_waits']=True

                    scenario.revision='1001';scenario.fail_body=False;controller.next_run=0
                    before=sum(q.get('prop')=='revisions' for q in scenario.requests)
                    controller.tick();finish(controller)
                    assert controller.cache.state('last_run')['older_skipped']==1
                    assert sum(q.get('prop')=='revisions' for q in scenario.requests)==before
                    assert not player.all_materials()
                    result['old_metadata_does_not_restore_stale_review']=True

                    scenario.revision='1002';controller.next_run=0;controller.tick();finish(controller)
                    assert controller.cache.revision('测试人物/经历')=='1002'
                    assert not player.all_materials()
                    chunk=controller.cache.list_chunks()[0]
                    controller.cache.review(chunk['id'],'chapter1-act5',player,'1002')
                    player.import_materials(controller.cache.reviewed_materials(),replace_source='huiji')
                    assert len(player.eligible())==1 and '1002' in player.eligible()[0]['text']
                    with controller.cache.db() as db:assert db.execute('SELECT COUNT(*) FROM revisions').fetchone()[0]==2
                    result['recovery_requires_fresh_review_and_preserves_history']=True

                    scenario.denied=True;controller.next_run=0;controller.tick();finish(controller)
                    assert not controller.settings['automatic']
                    before=len(scenario.requests);controller.tick();assert len(scenario.requests)==before
                    assert len(player.eligible())==1
                    fresh=SourceController(data,lambda event:None)
                    try:assert not fresh.settings['automatic']
                    finally:fresh.close()
                    result['403_disables_retries_persistently_and_keeps_valid_offline_copy']=True
                    result['http_requests']=len(scenario.requests)
                finally:controller.close()
    finally:
        server.shutdown();server.server_close();server_thread.join(2)
    path=ROOT/'prototype/data/checks/sync-protocol.json';path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':main()
