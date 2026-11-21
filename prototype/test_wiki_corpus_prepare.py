import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from tools.prepare_wiki_corpus import prepare,read_export,stage_cache
from source_sync import SourceError,SourceCache


def base36(value):
    digits='0123456789abcdefghijklmnopqrstuvwxyz';result=''
    while value:value,remainder=divmod(value,36);result=digits[remainder]+result
    return result or '0'


class WikiCorpusTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def export(self,name,rows,origin='https://wuwa.huijiwiki.com/wiki/首页'):
        ns='http://www.mediawiki.org/xml/export-0.11/';ET.register_namespace('',ns)
        def child(parent,name,text=None,**attributes):
            e=ET.SubElement(parent,'{'+ns+'}'+name,attributes);e.text=text;return e
        root=ET.Element('{'+ns+'}mediawiki');info=child(root,'siteinfo');child(info,'base',origin)
        for row in rows:
            page=child(root,'page');child(page,'title',row['title']);child(page,'id',str(row['id']));child(page,'ns',str(row.get('ns',0)))
            if row.get('redirect'):child(page,'redirect',title=row['redirect'])
            rev=child(page,'revision');child(rev,'id',str(row.get('rev',1)));child(rev,'text',row['text'])
            child(rev,'sha1',base36(int(hashlib.sha1(row['text'].encode()).hexdigest(),16)))
        path=self.root/name;ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True);return path
    def test_image_archives_and_redirects_are_not_narrative_chunks(self):
        path=self.export('input.xml',[{'id':1,'title':'档案回顾/甲','text':'{{档案回顾}}[[文件:图.png]]'},
            {'id':2,'title':'别名','redirect':'目标','text':'#REDIRECT [[目标]]'},
            {'id':3,'title':'甲/经历','text':'== 故事 ==\n甲在风中寻找同伴。'}])
        pages,inventory,chunks,report=prepare([path])
        self.assertEqual(report['image_only_archive_pages'],1)
        self.assertEqual(report['missing_redirect_targets'],['目标'])
        self.assertEqual([c['title'] for c in chunks],['甲/经历'])
        self.assertTrue(all(c['eligible_for_model'] is False and c['available_after'] is None for c in chunks))
    def test_latest_revision_wins_and_same_revision_conflict_fails(self):
        first=self.export('one.xml',[{'id':1,'title':'甲','text':'旧版','rev':1}])
        latest=self.export('two.xml',[{'id':1,'title':'甲','text':'新版','rev':2}])
        pages,*_=prepare([latest,first]);self.assertEqual(pages[0]['text'],'新版')
        conflict=self.export('three.xml',[{'id':1,'title':'甲','text':'冲突','rev':2}])
        with self.assertRaisesRegex(SourceError,'Conflicting'):prepare([latest,conflict])
    def test_foreign_origin_and_dtd_are_rejected(self):
        foreign=self.export('foreign.xml',[],origin='https://example.org/wiki/首页')
        with self.assertRaises(SourceError):read_export(foreign)
        path=self.root/'dtd.xml';path.write_text('<!DOCTYPE a [<!ENTITY a "text">]><a/>',encoding='utf-8')
        with self.assertRaises(SourceError):read_export(path)
    def test_bad_source_checksum_is_rejected(self):
        path=self.export('input.xml',[{'id':1,'title':'甲','text':'original'}])
        path.write_bytes(path.read_bytes().replace(b'original',b'changed'))
        with self.assertRaisesRegex(SourceError,'SHA-1'):read_export(path)
    def test_template_modules_are_kept_without_execution_or_publication(self):
        path=self.export('input.xml',[{'id':1,'title':'甲','text':'{{#invoke:模块|main}}'},
            {'id':2,'title':'模块:模块','ns':828,'text':'error("must not run")'}])
        pages,inventory,chunks,report=prepare([path])
        self.assertEqual(len(pages),2);self.assertEqual(len(chunks),1)
        self.assertEqual(chunks[0]['text'],'{{#invoke:模块|main}}')
        self.assertIn('contains_templates',next(row for row in inventory if row['title']=='甲')['flags'])
        self.assertFalse(report['eligible_for_model'])
    def test_directory_presence_does_not_claim_complete_story(self):
        path=self.export('input.xml',[{'id':1,'title':'甲','text':'正文'}])
        directory=self.root/'directory.json';directory.write_text(json.dumps({'title':'目录','pages':[{'title':'甲'},{'title':'乙'}]}),encoding='utf-8')
        *_,report=prepare([path],[directory])
        self.assertEqual(report['directory_coverage'][0]['missing'],['乙']);self.assertFalse(report['full_story_complete'])

    def test_projection_reports_missing_body_and_excludes_dynamic_directories(self):
        path=self.export('input.xml',[{'id':1,'title':'待补页','text':'{{世界观导航}}\n（待补充）'},
            {'id':2,'title':'目录','text':'{{Special:PrefixIndex/读物}}'},
            {'id':3,'title':'正文','text':'{{海床/旁白|风声响起}}'}])
        _,_,chunks,report=prepare([path])
        self.assertEqual(report['pages_without_extracted_text'],['待补页'])
        self.assertEqual([c['title'] for c in chunks],['正文'])
        self.assertEqual(report['parse_warnings'],{'projected_templates':1})
    def test_local_staging_does_not_publish_or_enable_network_sync(self):
        path=self.export('input.xml',[{'id':1,'title':'甲/经历','text':'== 故事 ==\n甲前往城门。'},
            {'id':2,'title':'档案回顾/甲','text':'[[文件:图.png]]'}])
        pages,inventory,*_=prepare([path]);db=self.root/'source.sqlite3'
        result=stage_cache(db,pages,inventory);cache=SourceCache(db)
        self.assertEqual(result['staged_pages'],1);self.assertFalse(result['network_settings_changed'])
        self.assertFalse(result['published_by_this_import'])
        self.assertEqual(cache.reviewed_materials(),[])
        self.assertFalse(cache.coverage()['full_story_complete'])
        self.assertFalse((self.root/'source-authorization.json').exists())

    def test_old_export_skips_known_stale_page_and_stages_other_valid_pages(self):
        path=self.export('input.xml',[{'id':1,'title':'甲/经历','text':'== 故事 ==\n原有正文'},
            {'id':2,'title':'乙/经历','text':'== 故事 ==\n新导入的独立页面'}])
        pages,inventory,*_=prepare([path]);db=self.root/'source.sqlite3'
        first=next(page for page in pages if page['title']=='甲/经历');cache=SourceCache(db)
        cache.put({'pageid':1,'title':first['title'],'revision':'1','wikitext':first['text']},{'人物经历'})
        cache.note_revision(first['title'],1,'2')
        result=stage_cache(db,pages,inventory)
        self.assertEqual(result['skipped']['older_revision'],1)
        self.assertEqual(result['staged_pages'],1)
        self.assertEqual(cache.highest_revision(1),'2')
        self.assertIsNone(cache.revision(first['title']))
        self.assertEqual(cache.revision('乙/经历'),'1')


if __name__=='__main__':unittest.main()
