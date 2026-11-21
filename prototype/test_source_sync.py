"""Synthetic source fixtures only. No permission record or request to a real wiki."""
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
import urllib.error

from source_controller import SourceController
from source_parser import split_sections
from source_sync import AccessDenied,AuthorizationRequired,MediaWikiSource,SourceCache,SourceError,SourceGrant,WikiSynchronizer
from story_store import StoryStore


def grant_data():
    return {"enabled":True,"source":"huiji-wuwa","authorization_reference":"UNIT-TEST-FIXTURE-NOT-A-PERMISSION",
            "granted_by":"synthetic test fixture","allowed_uses":["bulk_read","local_retrieval","model_context"],
            "categories":["分类:剧情梗概"],"seed_pages":["测试任务目录"],"request_interval_seconds":1}


class FixtureSource:
    def __init__(self,grant):
        self.rev="1";self.calls=[];self.omit=False;self.missing=False;self.removed=False
    def members(self,category,cancel):
        self.calls.append(("members",category))
        if category=="分类:剧情梗概":
            yield [{"title":"甲/经历","pageid":1},{"title":"分类:时间线","ns":14},{"title":"分类:内测设定","ns":14}]
            yield [] if self.removed else [{"title":"乙/经历","pageid":2}]
        else:
            yield [{"title":"甲/经历","pageid":1},{"title":"分类:剧情梗概","ns":14}]
    def links(self,title,cancel):
        yield [{"title":"潮汐任务/测试任务"},{"title":"其他无关页面"}]
    def metadata(self,titles,cancel):
        return [{"title":title,"pageid":{"甲/经历":1,"乙/经历":2,"潮汐任务/测试任务":3}[title],"lastrevid":self.rev,
                 **({"missing":True} if self.missing and title=="甲/经历" else {})} for title in titles if not (self.omit and title=="乙/经历")]
    def page(self,page_id,cancel):
        self.calls.append(("page",page_id))
        title={1:"甲/经历",2:"乙/经历",3:"潮汐任务/测试任务"}[page_id]
        return {"pageid":page_id,"title":title,"revision":self.rev,"timestamp":"test","wikitext":"== 事件 ==\n人物在雨中寻找线索。"+self.rev}


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="source-test-",dir=Path(__file__).parent)
        self.base=Path(self.temp.name);self.path=self.base/"grant.json"
        self.path.write_text(json.dumps(grant_data(),ensure_ascii=False),encoding="utf-8")
        self.cache=SourceCache(self.base/"cache.sqlite3");self.story=StoryStore(self.base/"story.sqlite3")
        self.source=FixtureSource(None);self.sync=WikiSynchronizer(self.cache,self.path,lambda grant:self.source)
    def tearDown(self):self.temp.cleanup()
    def approve_all(self):
        for item in self.cache.list_chunks():self.cache.review(item["id"],"chapter1-act5",self.story,item["revision"])
    def test_no_grant_never_constructs_source(self):
        self.path.unlink();factory=Mock()
        with self.assertRaises(AuthorizationRequired):WikiSynchronizer(self.cache,self.path,factory).run()
        factory.assert_not_called()
    def test_disabled_example_cannot_activate(self):
        with self.assertRaises(AuthorizationRequired):SourceGrant.load(Path(__file__).parent/"story_resources"/"source-authorization.example.json")
    def test_malformed_grants_fail_cleanly(self):
        for value in ([],None,{**grant_data(),"allowed_uses":[{}]},{**grant_data(),"request_interval_seconds":"nan"},
                      {**grant_data(),"authorization_reference":3},{**grant_data(),"categories":[]}):
            with self.subTest(value=value):
                self.path.write_text(json.dumps(value),encoding="utf-8")
                with self.assertRaises(AuthorizationRequired):SourceGrant.load(self.path)
    def test_directory_pagination_cycles_and_seed_scope(self):
        run=self.sync.run();self.assertEqual(run["status"],"success");self.assertEqual(run["inventory_count"],3)
        self.assertEqual(run["fetched"],3)
        self.assertEqual(len([x for x in self.source.calls if x[0]=="members"]),2)
        self.assertEqual(self.cache.coverage()["pending_chunks"],3)
        self.assertEqual(self.cache.reviewed_materials(),[])
    def test_unchanged_pages_are_not_downloaded_again(self):
        self.sync.run();self.source.calls.clear()
        run=self.sync.run();self.assertEqual(run["unchanged"],3)
        self.assertFalse(any(x[0]=="page" for x in self.source.calls))
    def test_updated_revisions_invalidate_review_and_keep_raw_history(self):
        self.sync.run();self.approve_all();self.assertEqual(len(self.cache.reviewed_materials()),3)
        self.source.rev="2";self.sync.run()
        self.assertEqual(self.cache.reviewed_materials(),[])
        with self.cache.db() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0],6)

    def test_known_update_withdraws_review_before_failed_body_request(self):
        self.sync.run();self.approve_all()
        item=next(item for item in self.cache.list_chunks() if item['title']=='甲/经历')
        original=self.source.page;events=[];observed=[];self.source.rev='2'
        def fail_body(page_id,cancel):
            if page_id==1:
                observed.append('甲/经历' not in {m['title'] for m in self.cache.reviewed_materials()})
                raise SourceError('Synthetic download failure')
            return original(page_id,cancel)
        self.source.page=fail_body
        with self.assertRaises(SourceError):self.sync.run(callback=events.append)
        self.assertEqual(observed,[True])
        self.assertTrue(any(e.get('title')=='甲/经历' and e['kind']=='changed' for e in events))
        self.assertEqual(self.cache.highest_revision(1),'2')
        with self.assertRaises(ValueError):self.cache.review(item['id'],'chapter1-act5',self.story,item['revision'])
        with self.cache.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM revisions WHERE pageid=1').fetchone()[0],1)

    def test_observed_revision_survives_restart_and_rejects_old_body(self):
        page={'pageid':1,'title':'甲/经历','revision':'1','wikitext':'== 事件 ==\n原先的可靠文本'}
        self.cache.put(page,{'剧情梗概'});self.approve_all()
        self.assertTrue(self.cache.note_revision(page['title'],1,'2'))
        restored=SourceCache(self.cache.path)
        self.assertEqual(restored.highest_revision(1),'2')
        with self.assertRaises(SourceError):restored.put(page,{'剧情梗概'})
        self.assertEqual(restored.reviewed_materials(),[])
        self.assertTrue(restored.put({**page,'revision':'2','wikitext':'== 事件 ==\n更新后的正文'}, {'剧情梗概'}))
        self.assertEqual(restored.reviewed_materials(),[])

    def test_body_identity_or_revision_cannot_conflict_with_metadata(self):
        self.sync.run();self.approve_all();self.source.rev='2';original=self.source.page
        for replacement in ({'pageid':999},{'title':'其他/经历'},{'revision':'1'}):
            self.source.page=lambda page_id,cancel: {**original(page_id,cancel),**replacement} if page_id==1 else original(page_id,cancel)
            with self.assertRaises(SourceError):self.sync.run()
            self.assertNotIn('甲/经历',{m['title'] for m in self.cache.reviewed_materials()})
        with self.cache.db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM revisions WHERE pageid=999').fetchone()[0],0)

    def test_older_metadata_after_failed_update_cannot_restore_review(self):
        self.sync.run();self.approve_all();self.cache.note_revision('甲/经历',1,'2')
        run=self.sync.run()
        self.assertGreaterEqual(run['older_skipped'],1)
        self.assertNotIn('甲/经历',{m['title'] for m in self.cache.reviewed_materials()})
        self.assertEqual(self.cache.highest_revision(1),'2')

    def test_newer_body_is_kept_when_metadata_lags_behind(self):
        self.sync.run();self.source.rev='2';original=self.source.page
        self.source.page=lambda page_id,cancel:{**original(page_id,cancel),'revision':'3'}
        self.sync.run();self.approve_all();self.source.calls.clear()
        run=self.sync.run()
        self.assertEqual(run['older_skipped'],3)
        self.assertFalse(any(call[0]=='page' for call in self.source.calls))
        self.assertEqual(len(self.cache.reviewed_materials()),3)

    def test_connection_failure_without_update_evidence_preserves_offline_reviews(self):
        self.sync.run();self.approve_all()
        self.source.members=Mock(side_effect=SourceError('Synthetic offline failure'))
        with self.assertRaises(SourceError):self.sync.run()
        self.assertEqual(len(self.cache.reviewed_materials()),3)

    def test_recreated_page_withdraws_previous_identity_before_body_arrives(self):
        page={'pageid':1,'title':'甲/经历','revision':'1','wikitext':'== 事件 ==\n旧身份正文'}
        self.cache.put(page,{'剧情梗概'});self.approve_all()
        self.assertTrue(self.cache.note_revision(page['title'],99,'2'))
        self.assertEqual(self.cache.reviewed_materials(),[])
        self.assertEqual(self.cache.highest_revision(1,page['title']),'2')
        with self.assertRaises(SourceError):self.cache.put(page,{'剧情梗概'})
        self.cache.put({**page,'pageid':99,'revision':'2','wikitext':'== 事件 ==\n新身份正文'}, {'剧情梗概'})
        self.assertEqual({row['pageid'] for row in self.cache.list_chunks()},{99})

    def test_offline_recreated_page_cannot_leave_orphaned_approved_chunks(self):
        page={'pageid':1,'title':'甲/经历','revision':'1','wikitext':'== 事件 ==\n旧身份正文'}
        self.cache.put(page,{'剧情梗概'});self.approve_all()
        self.cache.put({**page,'pageid':99,'revision':'2','wikitext':'== 事件 ==\n新身份正文'}, {'剧情梗概'})
        self.assertEqual(self.cache.reviewed_materials(),[])
        with self.cache.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM chunks WHERE pageid=1 AND active=1').fetchone()[0],0)

    def test_stale_inventory_metadata_does_not_retire_absent_offline_page(self):
        self.sync.run();self.approve_all();self.source.removed=True;self.source.rev='0'
        run=self.sync.run()
        self.assertFalse(run['scope_reconciled'])
        self.assertIn('乙/经历',{m['title'] for m in self.cache.reviewed_materials()})

    def test_empty_inventory_cannot_silently_clear_the_existing_source_library(self):
        self.sync.run();self.approve_all()
        self.source.members=lambda category,cancel:iter([[]]);self.source.links=lambda title,cancel:iter([[]])
        run=self.sync.run()
        self.assertEqual(run['status'],'partial');self.assertFalse(run['scope_reconciled'])
        self.assertEqual(len(self.cache.reviewed_materials()),3)

    def test_unexpected_processing_failure_has_terminal_run_status(self):
        self.sync.run();self.approve_all();self.source.rev='2'
        self.source.page=Mock(side_effect=RuntimeError('Synthetic implementation failure'))
        with self.assertRaises(SourceError):self.sync.run()
        run=self.cache.state('last_run')
        self.assertEqual(run['status'],'error');self.assertEqual(run['error_type'],'RuntimeError')
        self.assertNotIn('Synthetic implementation failure',run['message'])

    def test_moved_page_update_withdraws_old_title_before_download(self):
        page={'pageid':1,'title':'旧标题/经历','revision':'1','wikitext':'== 事件 ==\n已有故事'}
        self.cache.put(page,{'剧情梗概'});self.approve_all()
        self.assertTrue(self.cache.note_revision('新标题/经历',1,'2'))
        self.assertEqual(self.cache.reviewed_materials(),[])
        self.cache.put({**page,'title':'新标题/经历','revision':'2','wikitext':'== 事件 ==\n更新后的故事'}, {'剧情梗概'})
        self.approve_all()
        self.assertFalse(self.cache.note_revision('新标题/经历',1,'2'))
        self.assertEqual(len(self.cache.reviewed_materials()),1)
        with self.assertRaises(SourceError):self.cache.put(page,{'剧情梗概'})

    def test_parser_upgrade_rebuilds_same_revision_without_downloading(self):
        self.sync.run();self.approve_all();self.source.calls.clear()
        with self.cache.db() as db:
            original=db.execute('SELECT pageid,revision,raw,sha256 FROM revisions ORDER BY pageid').fetchall()
            db.execute("UPDATE pages SET parser_version='old-parser'")
            db.execute("UPDATE chunks SET text='old parser output'")
        events=[];run=self.sync.run(callback=events.append)
        self.assertEqual(run['reparsed'],3)
        self.assertFalse(any(call[0]=='page' for call in self.source.calls))
        self.assertEqual(self.cache.reviewed_materials(),[])
        self.assertEqual(len([e for e in events if e['kind']=='changed']),3)
        self.assertTrue(all('old parser output' not in row['text'] and row['gate'] is None for row in self.cache.list_chunks()))
        with self.cache.db() as db:
            self.assertEqual(db.execute('SELECT pageid,revision,raw,sha256 FROM revisions ORDER BY pageid').fetchall(),original)
        self.assertEqual(self.sync.run()['reparsed'],0)

    def test_legacy_database_adds_parser_version_and_rebuilds(self):
        self.sync.run()
        with self.cache.db() as db:db.execute('ALTER TABLE pages DROP COLUMN parser_version')
        cache=SourceCache(self.cache.path)
        self.assertTrue(cache.reparse('甲/经历'))
        self.assertFalse(cache.reparse('甲/经历'))
        self.assertFalse(cache.reparse('不存在的页面'))

    def test_review_of_stale_projection_is_rejected_even_at_same_revision(self):
        self.sync.run();item=self.cache.list_chunks()[0]
        with self.assertRaisesRegex(ValueError,'提取结果已更新'):
            self.cache.review(item['id'],'chapter1-act5',self.story,item['revision'],expected_text='stale text')
        self.assertEqual(self.cache.reviewed_materials(),[])
        self.cache.review(item['id'],'chapter1-act5',self.story,item['revision'],expected_text=item['text'])
        self.assertEqual(len(self.cache.reviewed_materials()),1)

    def test_old_parser_approvals_are_hidden_before_offline_rebuild(self):
        self.sync.run();self.approve_all();item=self.cache.list_chunks()[0]
        with self.cache.db() as db:db.execute("UPDATE pages SET parser_version='old-parser'")
        self.assertEqual(self.cache.reviewed_materials(),[])
        self.assertEqual(self.cache.coverage()['reviewed_mapped_chunks'],0)
        with self.assertRaisesRegex(ValueError,'重新整理'):
            self.cache.review(item['id'],'chapter1-act5',self.story,item['revision'],expected_text=item['text'])

    def test_startup_rebuilds_old_cache_without_grant_or_network(self):
        folder=self.base/'offline-controller';cache=SourceCache(folder/'sources/huiji.sqlite3')
        cache.put({'pageid':1,'title':'本地/经历','revision':'1','wikitext':'{{Color|red|本地正文}}'},{'剧情梗概'})
        item=cache.list_chunks()[0];cache.review(item['id'],'chapter1-act5',self.story)
        cache.state('last_run',{'status':'partial','marker':'network history remains'})
        with cache.db() as db:
            original=db.execute('SELECT * FROM revisions').fetchall()
            db.execute("UPDATE pages SET parser_version='old-parser'")
            db.execute("UPDATE chunks SET text='stale projection'")
        events=[]
        with patch('source_sync.MediaWikiSource') as network:
            controller=SourceController(folder,events.append)
            controller.thread.join(3)
            self.assertFalse(controller.running);network.assert_not_called()
        self.assertFalse(controller.grant_path.exists());self.assertFalse(controller.settings['automatic'])
        self.assertEqual(cache.list_chunks()[0]['text'],'本地正文')
        self.assertFalse(cache.list_chunks()[0]['reviewed']);self.assertEqual(cache.reviewed_materials(),[])
        self.assertEqual(cache.state('last_projection_rebuild')['status'],'success')
        self.assertEqual(cache.state('last_projection_rebuild')['reparsed'],1)
        self.assertEqual(cache.state('last_run'),{'status':'partial','marker':'network history remains'})
        self.assertTrue(any(event['kind']=='changed' for event in events))
        with cache.db() as db:self.assertEqual(db.execute('SELECT * FROM revisions').fetchall(),original)
        controller.close()
    def test_missing_page_retires_approved_chunks(self):
        self.sync.run();self.approve_all();self.source.missing=True
        run=self.sync.run();self.assertEqual(run["status"],"partial")
        self.assertNotIn("甲/经历",[m['title'] for m in self.cache.reviewed_materials()])
    def test_metadata_omission_is_not_a_success(self):
        self.source.omit=True;run=self.sync.run()
        self.assertEqual(run["status"],"partial");self.assertEqual(run["metadata_missing"],["乙/经历"])
        self.assertFalse(self.cache.coverage()["source_scope_complete"])
    def test_removed_category_page_retires_approved_chunks(self):
        self.sync.run();self.approve_all();self.source.removed=True;self.sync.run()
        self.assertNotIn("乙/经历",[m['title'] for m in self.cache.reviewed_materials()])
    def test_moved_page_is_not_retired_with_its_previous_title(self):
        first={'pageid':99,'title':'旧标题','revision':'1','wikitext':'== 事件 ==\n内容'}
        self.cache.put(first,{'剧情梗概'})
        self.cache.put({**first,'title':'新标题'}, {'剧情梗概'})
        self.cache.reconcile({'新标题'})
        self.assertEqual([row['title'] for row in self.cache.list_chunks()],['新标题'])
    def test_category_change_without_revision_change_revokes_review(self):
        self.sync.run();self.approve_all()
        self.assertTrue(self.cache.update_categories('甲/经历',{'剧情梗概','内测设定'}))
        self.assertNotIn('甲/经历',[row['title'] for row in self.cache.reviewed_materials()])
        item=next(row for row in self.cache.list_chunks() if row['title']=='甲/经历')
        with self.assertRaisesRegex(ValueError,'内测'):self.cache.review(item['id'],'chapter1-act5',self.story)
        self.assertEqual(self.cache.coverage()['excluded_chunks'],1)
        self.assertEqual(self.cache.coverage()['pending_chunks'],0)
    def test_review_must_use_known_gate_and_current_revision(self):
        self.sync.run();item=self.cache.list_chunks()[0]
        with self.assertRaises(ValueError):self.cache.review(item['id'],"unmapped",self.story)
        with self.assertRaises(ValueError):self.cache.review(item['id'],"chapter1-act5",self.story,"stale")
    def test_same_revision_cannot_silently_accept_different_content(self):
        content={'pageid':1,'title':'甲','revision':'2','wikitext':'原内容'}
        self.cache.put(content,{'剧情梗概'})
        with self.assertRaises(SourceError):self.cache.put({**content,'wikitext':'被替换的内容'},{'剧情梗概'})
        self.assertEqual(self.cache.list_chunks()[0]['text'],'原内容')
    def test_approved_material_is_still_progress_gated(self):
        self.sync.run();self.approve_all()
        self.story.import_materials(self.cache.reviewed_materials(),replace_source="huiji")
        self.assertEqual(self.story.eligible(),[])
        self.story.set_completed("chapter1-act5");self.assertEqual(len(self.story.eligible()),3)
        self.source.rev="2";self.sync.run()
        self.story.import_materials(self.cache.reviewed_materials(),replace_source="huiji")
        self.assertEqual(self.story.eligible(),[])
    def test_scope_coverage_does_not_claim_full_game(self):
        self.sync.run();self.approve_all();report=self.cache.coverage()
        self.assertTrue(report["source_scope_complete"]);self.assertFalse(report["full_story_complete"])
    def test_cancelled_run_resumes_cached_pages_on_next_run(self):
        cancel=threading.Event()
        def callback(event):
            if event["kind"]=="changed":cancel.set()
        with self.assertRaises(InterruptedError):self.sync.run(cancel,callback)
        self.assertEqual(self.cache.coverage()['last_run']['status'],'cancelled')
        run=self.sync.run();self.assertEqual(run['unchanged'],1);self.assertEqual(run['fetched'],2)
    def test_limit_cannot_report_complete(self):
        with self.assertRaises(SourceError):self.sync.run(max_pages=1)
        self.assertFalse(self.cache.coverage()['last_run']['inventory_complete'])
    def test_offline_export_preserves_provenance(self):
        self.sync.run();self.approve_all();path=self.base/'materials.json'
        self.assertEqual(self.cache.export_reviewed(path),3)
        self.assertEqual(self.story.import_pack(path),3)
        self.assertTrue(all(m['source_revision']=='1' and m['source_url'].startswith('https://wuwa.huijiwiki.com/') for m in self.story.all_materials()))
    def test_controller_default_and_scheduler_never_request_without_grant(self):
        controller=SourceController(self.base/'controller',Mock());controller.sync=Mock()
        controller.tick();controller.sync.run.assert_not_called()
        with self.assertRaises(AuthorizationRequired):controller.configure(True)
        with self.assertRaises(AuthorizationRequired):controller.start()
        controller.close()
    def test_scheduler_uses_existing_grant_and_does_not_overlap(self):
        controller=SourceController(self.base/'controller',Mock());controller.install_grant(self.path)
        controller.sync=Mock();controller.sync.run.return_value={'status':'success','fetched':0,'unchanged':3}
        controller.configure(True,6);controller.tick();controller.thread.join(2);controller.tick()
        controller.sync.run.assert_called_once();controller.close()

    def test_access_denial_disables_automatic_retries(self):
        controller=SourceController(self.base/'controller',Mock());controller.install_grant(self.path)
        controller.configure(True);controller.sync=Mock();controller.sync.run.side_effect=AccessDenied('HTTP 403')
        controller.tick();controller.thread.join(2)
        self.assertFalse(controller.settings['automatic'])
        controller.tick();controller.sync.run.assert_called_once();controller.close()


class ParserTests(unittest.TestCase):
    def test_explanatory_notes_survive_and_gallery_filenames_do_not(self):
        rows=split_sections(1,'测试','<ref name="a"/>叙述<ref name="a">解释[[术语|含义]]。</ref><ref name="a"/>\n<gallery>\nFile:noise.png|图注\n</gallery>\n结束')
        self.assertIn('（注：解释含义。）',rows[0]['text'])
        self.assertTrue(rows[0]['text'].startswith('（注：解释含义。）叙述（注：'))
        self.assertEqual(rows[0]['text'].count('（注：解释含义。）'),3)
        self.assertNotIn('noise.png',rows[0]['text']);self.assertIn('结束',rows[0]['text'])

    def test_nested_sections_keep_paths_and_warn_about_templates(self):
        rows=split_sections(1,"测试","引言\n== 第一幕 ==\n[[秧秧|她]]在雨中。\n=== 线索 ===\n{{复杂模板|内容}}\n== 第二幕 ==\n后续")
        self.assertEqual([r['section'] for r in rows],["简介","第一幕","第一幕 / 线索","第二幕"])
        self.assertIn("她在雨中",rows[1]['text']);self.assertEqual(rows[2]['parse_warning'],'contains_templates')
        self.assertTrue(all(not r['reviewed'] for r in rows))
    def test_duplicate_headings_have_unique_stable_ids_and_text_is_bounded(self):
        text="== 甲 ==\n"+'字'*6500+"\n== 甲 ==\n另一个事件"
        first=split_sections(42,'测试',text);self.assertEqual(len(first),4)
        self.assertEqual(len({r['id'] for r in first}),4)
        self.assertTrue(all(len(r['text'])<=3000 for r in first))
        self.assertEqual(first,split_sections(42,'测试',text))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.grant=SourceGrant('unit-test','synthetic',('分类:剧情梗概',),(),1)
        self.cancel=Mock();self.cancel.is_set.return_value=False;self.cancel.wait.return_value=False
    def source(self,responses):
        opener=Mock();opener.open.side_effect=[io.BytesIO(json.dumps(x).encode()) for x in responses]
        return MediaWikiSource(self.grant,opener),opener
    def test_category_api_follows_all_continuations(self):
        source,opener=self.source([{'query':{'categorymembers':[{'title':'甲'}]},'continue':{'cmcontinue':'next','continue':'-||'}},
                                   {'query':{'categorymembers':[{'title':'乙'}]}}])
        self.assertEqual([x['title'] for batch in source.members('分类:剧情梗概',self.cancel) for x in batch],['甲','乙'])
        self.assertIn('cmcontinue=next',opener.open.call_args.args[0].full_url)
    def test_repeated_continuation_fails(self):
        response={'query':{'categorymembers':[]},'continue':{'cmcontinue':'same'}}
        source,_=self.source([response,response])
        with self.assertRaises(SourceError):list(source.members('分类:剧情梗概',self.cancel))
    def test_access_denial_stops_without_retry(self):
        opener=Mock();opener.open.side_effect=urllib.error.HTTPError('test',403,'Forbidden',{},io.BytesIO())
        with self.assertRaisesRegex(SourceError,'403'):MediaWikiSource(self.grant,opener).query({},self.cancel)
        opener.open.assert_called_once()
    def test_challenge_is_distinct_and_does_not_expose_cookie(self):
        opener=Mock();opener.open.side_effect=urllib.error.HTTPError('test',403,'Forbidden',
            {'cf-mitigated':'challenge','cf-ray':'unit-ray','Set-Cookie':'private-value'},io.BytesIO(b'<html/>'))
        with self.assertRaisesRegex(AccessDenied,'Cloudflare') as caught:
            MediaWikiSource(self.grant,opener).query({},self.cancel)
        self.assertIn('unit-ray',str(caught.exception));self.assertNotIn('private-value',str(caught.exception))
        opener.open.assert_called_once()
    def test_html_challenge_with_200_still_disables_access(self):
        opener=Mock();opener.open.return_value=io.BytesIO(b'<html>/cdn-cgi/challenge-platform/</html>')
        with self.assertRaises(AccessDenied):MediaWikiSource(self.grant,opener).query({},self.cancel)
    def test_non_object_json_stops_cleanly(self):
        source,_=self.source([[]])
        with self.assertRaisesRegex(SourceError,'JSON'):source.query({},self.cancel)
    def test_normalized_redirect_chain_resolves_and_merges_across_batches(self):
        titles=['old_name']+['filler'+str(i) for i in range(39)]+['alias']
        source,opener=self.source([
            {'query':{'normalized':[{'from':'old_name','to':'Old name'}],
                'redirects':[{'from':'Old name','to':'目标'}],
                'pages':[{'title':'目标','pageid':1,'lastrevid':2,'categories':[{'title':'分类:剧情梗概'}]}]}},
            {'query':{'redirects':[{'from':'alias','to':'目标'}],
                'pages':[{'title':'目标','pageid':1,'lastrevid':2,'categories':[{'title':'分类:人物'}]}]}}])
        rows=source.metadata(titles,self.cancel)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['requested_titles'],['old_name','alias'])
        self.assertEqual(len(rows[0]['categories']),2)
        self.assertIn('redirects=1',opener.open.call_args.args[0].full_url)
    def test_normalized_titles_preserve_requested_mapping(self):
        source,_=self.source([{'query':{'normalized':[{'from':'foo_bar','to':'Foo bar'}], 'pages':[{'title':'Foo bar','pageid':1,'lastrevid':2}]}}])
        self.assertEqual(source.metadata(['foo_bar'],self.cancel)[0]['requested_titles'],['foo_bar'])
    def test_category_metadata_continuations_are_merged(self):
        source,opener=self.source([{'query':{'pages':[{'pageid':1,'title':'甲','lastrevid':2,'categories':[{'title':'分类:剧情梗概'}]}]},'continue':{'clcontinue':'1|x','continue':'||'}},
                                   {'query':{'pages':[{'pageid':1,'title':'甲','lastrevid':2,'categories':[{'title':'分类:内测设定'}]}]}}])
        rows=source.metadata(['甲'],self.cancel)
        self.assertEqual(len(rows),1);self.assertEqual(len(rows[0]['categories']),2)
        self.assertIn('clcontinue=',opener.open.call_args.args[0].full_url)
    def test_prefix_index_uses_allpages_continuation(self):
        source,opener=self.source([{'query':{'allpages':[{'title':'档案回顾/甲'}]},'continue':{'apcontinue':'档案回顾/乙'}},
                                   {'query':{'allpages':[{'title':'档案回顾/乙'}]}}])
        self.assertEqual([p['title'] for batch in source.prefix_pages('档案回顾/',self.cancel) for p in batch],['档案回顾/甲','档案回顾/乙'])
        self.assertIn('apcontinue=',opener.open.call_args.args[0].full_url)


if __name__=='__main__':unittest.main()
