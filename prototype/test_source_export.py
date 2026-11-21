"""Local XML fixtures, not content fetched from an actual wiki."""
import io
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from source_controller import SourceController
from source_export import CheckedReader,MediaWikiExportSource,wiki_categories
from source_sync import AuthorizationRequired,SourceCache,SourceError,SourceGrant,WikiSynchronizer
from story_store import StoryStore
from test_source_sync import grant_data


def page(title,key,text,ns=0,revision=1):
    return {'title':title,'pageid':key,'ns':ns,'revisions':[(revision,text)]}


def write_export(path,pages,version='0.11',site='https://wuwa.huijiwiki.com/wiki/首页'):
    ET.register_namespace('',f'http://www.mediawiki.org/xml/export-{version}/')
    prefix='{http://www.mediawiki.org/xml/export-'+version+'/}'
    root=ET.Element(prefix+'mediawiki',{'version':version})
    info=ET.SubElement(root,prefix+'siteinfo');ET.SubElement(info,prefix+'base').text=site
    for item in pages:
        row=ET.SubElement(root,prefix+'page')
        for key,value in (('title',item['title']),('ns',item['ns']),('id',item['pageid'])):ET.SubElement(row,prefix+key).text=str(value)
        for number,text in item['revisions']:
            rev=ET.SubElement(row,prefix+'revision');ET.SubElement(rev,prefix+'id').text=str(number)
            ET.SubElement(rev,prefix+'timestamp').text='2026-11-12T00:00:00Z'
            ET.SubElement(rev,prefix+'model').text=item.get('model','wikitext')
            body=ET.SubElement(rev,prefix+'text')
            if text is None:body.set('deleted','deleted')
            else:body.text=text
            if item.get('location'):body.set('location',item['location'])
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix='source-export-test-')
        self.base=Path(self.temp.name);self.path=self.base/'export.xml';self.grant_path=self.base/'grant.json'
        self.grant_path.write_text(json.dumps(grant_data(),ensure_ascii=False),encoding='utf-8')
        self.grant=SourceGrant.load(self.grant_path);self.cache=SourceCache(self.base/'cache.sqlite3')
        self.story=StoryStore(self.base/'story.sqlite3')
    def tearDown(self):self.temp.cleanup()
    def source(self):return MediaWikiExportSource(self.path,self.grant,self.base/'imports')
    def sync(self):return WikiSynchronizer(self.cache,self.grant_path,lambda grant:MediaWikiExportSource(self.path,grant,self.base/'imports')).run()
    def fixtures(self):
        return [page('甲/经历',1,'== 相遇 ==\n她在雨中寻找线索。[[分类:剧情梗概]]'),
                page('分类:时间线',20,'[[分类:剧情梗概]]',ns=14),
                page('往事',2,'[[分类:时间线]]\n== 事件 ==\n很久以前的事情。'),
                page('测试任务目录',3,'[[潮汐任务/测试任务]]'),
                page('潮汐任务/测试任务',4,'== 阶段 ==\n寻找信标。'),
                page('无关页面',5,'不在允许范围的正文。')]
    def test_export_uses_same_quarantine_and_does_not_fetch_urls(self):
        write_export(self.path,self.fixtures())
        with patch.object(socket.socket,'connect',side_effect=AssertionError('network')):
            run=self.sync()
        self.assertEqual(run['status'],'success');self.assertEqual(run['fetched'],3)
        self.assertEqual(run['input_kind'],'local_mediawiki_xml');self.assertEqual(len(run['input_sha256']),64)
        self.assertEqual(self.cache.reviewed_materials(),[])
        self.assertNotIn('无关页面',[r['title'] for r in self.cache.list_chunks()])
        self.assertEqual(list((self.base/'imports').iterdir()),[])
    def test_latest_revision_selected_even_when_export_order_is_not_chronological(self):
        item=page('甲/经历',1,'')
        item['revisions']=[(12,'[[分类:剧情梗概]]\n最新内容'),(3,None),(7,'旧版本')]
        write_export(self.path,[item])
        source=self.source()
        try:self.assertEqual(source.page(1,threading.Event())['wikitext'],'[[分类:剧情梗概]]\n最新内容')
        finally:source.close()
    def test_latest_deleted_content_fails_before_cache_mutation(self):
        item=page('甲/经历',1,'');item['revisions']=[(1,'旧内容'),(2,None)]
        write_export(self.path,[item])
        with self.assertRaises(SourceError):self.sync()
        self.assertEqual(self.cache.list_chunks(),[])
    def test_namespace_modules_are_not_interpreted_as_story(self):
        items=self.fixtures()+[{**page('Module:测试',99,'return {}',ns=828),'model':'Scribunto'}]
        write_export(self.path,items);self.assertEqual(self.sync()['fetched'],3)
    def test_partial_exports_merge_without_retiring_previous_parts(self):
        self.grant_path.write_text(json.dumps({**grant_data(),'seed_pages':[]}),encoding='utf-8')
        write_export(self.path,[page('甲/经历',1,'[[分类:剧情梗概]]\n第一部分')]);self.sync()
        write_export(self.path,[page('乙/经历',2,'[[分类:剧情梗概]]\n第二部分')]);self.sync()
        self.assertEqual({r['title'] for r in self.cache.list_chunks()},{'甲/经历','乙/经历'})
    def test_missing_file_link_does_not_claim_page_deleted_from_site(self):
        write_export(self.path,self.fixtures());self.sync()
        for row in self.cache.list_chunks():self.cache.review(row['id'],'chapter1-act5',self.story)
        write_export(self.path,[page('甲/经历',1,'[[分类:剧情梗概]]\n新版',revision=2),page('测试任务目录',3,'[[潮汐任务/测试任务]]')])
        self.assertEqual(self.sync()['status'],'partial')
        self.assertIn('潮汐任务/测试任务',[r['title'] for r in self.cache.reviewed_materials()])
    def test_older_export_does_not_overwrite_newer_cached_revision(self):
        self.grant_path.write_text(json.dumps({**grant_data(),'seed_pages':[]}),encoding='utf-8')
        write_export(self.path,[page('甲/经历',1,'[[分类:剧情梗概]]\n新版本',revision=10)]);self.sync()
        write_export(self.path,[page('甲/经历',1,'[[分类:剧情梗概]]\n旧版本',revision=2)])
        self.assertEqual(self.sync()['older_skipped'],1)
        self.assertEqual(self.cache.revision('甲/经历'),'10')
    def test_truncated_xml_and_wrong_site_do_not_touch_cache(self):
        write_export(self.path,self.fixtures());self.path.write_bytes(self.path.read_bytes()[:-10])
        with self.assertRaises(SourceError):self.sync()
        self.assertEqual(self.cache.list_chunks(),[])
        write_export(self.path,self.fixtures(),site='https://other.example/wiki/Home')
        with self.assertRaises(SourceError):self.sync()
        self.assertEqual(self.cache.list_chunks(),[])
    def test_duplicate_page_numbers_are_rejected(self):
        write_export(self.path,[page('甲',1,'正文'),page('乙',1,'正文')])
        with self.assertRaises(SourceError):self.source()
    def test_export_without_grant_does_not_open_file(self):
        with self.assertRaises(AuthorizationRequired):MediaWikiExportSource('missing-file',None,self.base/'imports')
        controller=SourceController(self.base/'controller',lambda e:None)
        with self.assertRaises(AuthorizationRequired):controller.import_export(self.path)
        controller.close()
    def test_dtd_or_external_content_reference_is_not_followed(self):
        self.path.write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY x SYSTEM "file:///secret">]><x>&x;</x>',encoding='utf-8')
        with self.assertRaisesRegex(SourceError,'DTD'):self.source()
        item={**page('甲',1,''),'location':'https://other.example/private'};write_export(self.path,[item])
        with self.assertRaises(SourceError):self.source()
    def test_scope_does_not_claim_all_live_category_pages_are_in_export(self):
        write_export(self.path,self.fixtures());self.sync()
        for row in self.cache.list_chunks():self.cache.review(row['id'],'chapter1-act5',self.story)
        self.assertFalse(self.cache.coverage()['source_scope_complete'])
        self.assertFalse(self.cache.coverage()['full_story_complete'])
    def test_cancellation_and_page_limit_leave_no_live_fragments(self):
        write_export(self.path,self.fixtures());cancel=threading.Event();cancel.set()
        with self.assertRaises(InterruptedError):MediaWikiExportSource(self.path,self.grant,self.base/'imports',cancel)
        with self.assertRaises(SourceError):MediaWikiExportSource(self.path,self.grant,self.base/'imports',max_pages=1)
        self.assertEqual(self.cache.list_chunks(),[])
    def test_category_examples_inside_comments_or_nowiki_do_not_change_scope(self):
        self.assertEqual(wiki_categories('<!-- [[分类:内测设定]] --><nowiki>[[Category:甲]]</nowiki>[[分类:世界观|排序]]'),['分类:世界观'])
    def test_authorized_archive_prefix_imports_real_subpages_only(self):
        settings={**grant_data(),'seed_pages':[],'page_prefixes':['档案回顾/']}
        self.grant_path.write_text(json.dumps(settings),encoding='utf-8')
        write_export(self.path,self.fixtures()+[page('档案回顾/测试第一幕',50,'一段任务梗概')])
        self.sync();self.assertIn('档案回顾/测试第一幕',[r['title'] for r in self.cache.list_chunks()])
        row=next(r for r in self.cache.list_chunks() if r['title']=='档案回顾/测试第一幕')
        self.assertIn('档案回顾',json.loads(row['categories']))
        self.assertNotIn('任务',json.loads(row['categories']))
    def test_checked_reader_rejects_split_declaration(self):
        reader=CheckedReader(io.BytesIO(b'<!DOCTYPE something>'),threading.Event(),100)
        reader.read(4)
        with self.assertRaises(SourceError):reader.read(8)
    def test_only_utf8_bytes_and_encoding_declarations_are_accepted(self):
        for body in (b'<?xml version="1.0" encoding="ISO-8859-1"?><x/>',b'\xff\xfe<\0x\0/\0>\0'):
            reader=CheckedReader(io.BytesIO(body),threading.Event(),1000)
            with self.assertRaises(SourceError):reader.read()
    def test_auxiliary_slot_is_not_substituted_for_main_text(self):
        write_export(self.path,[page('甲',1,'主内容')]);tree=ET.parse(self.path);root=tree.getroot();ns=root.tag.split('}')[0]+'}'
        revision=root.find('.//'+ns+'revision');content=ET.SubElement(revision,ns+'content')
        ET.SubElement(content,ns+'role').text='auxiliary';ET.SubElement(content,ns+'text').text='辅助内容'
        tree.write(self.path,encoding='utf-8',xml_declaration=True)
        source=self.source()
        try:self.assertEqual(source.page(1,threading.Event())['wikitext'],'主内容')
        finally:source.close()


if __name__=='__main__':unittest.main()
