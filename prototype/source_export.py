"""Read an authorized local MediaWiki XML export through the same quarantine path.

The whole XML is validated into a disposable SQLite index before the live source
cache is touched. No URL in the export is fetched and no template is executed.
"""
import hashlib
import codecs
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from source_sync import AuthorizationRequired,ORIGIN,SourceError,SourceGrant


def wiki_categories(text):
    text=re.sub(r'<!--.*?-->|<nowiki\b[^>]*>.*?</nowiki>', '',text,flags=re.S|re.I)
    return sorted({'分类:'+match.strip() for match in re.findall(r'\[\[(?:分类|Category)\s*:\s*([^\]|]+)(?:\|[^\]]*)?\]\]',text,re.I)})


class CheckedReader:
    """Reject DTD/entities and bound input while hashing the actual parsed bytes."""
    def __init__(self,stream,cancel,max_bytes):
        self.stream=stream;self.cancel=cancel;self.max_bytes=max_bytes;self.size=0;self.tail=b'';self.sha=hashlib.sha256()
        self.decoder=codecs.getincrementaldecoder('utf-8-sig')('strict');self.header=b'';self.header_done=False
    def read(self,size=-1):
        if self.cancel.is_set():raise InterruptedError('导出包导入已停止。')
        value=self.stream.read(size)
        try:self.decoder.decode(value,final=not value)
        except UnicodeDecodeError:raise SourceError('导出文件需要 UTF-8 编码。') from None
        if not self.header_done:
            self.header+=value[:512-len(self.header)]
            if b'?>' in self.header or len(self.header)>=512 or not value:
                declared=re.search(br'<\?xml\b[^>]*\bencoding\s*=\s*[\'"]([^\'"]+)',self.header,re.I)
                if declared and declared[1].lower() not in (b'utf-8',b'utf8'):raise SourceError('导出文件需要 UTF-8 编码声明。')
                self.header_done=True
        self.size+=len(value)
        if self.size>self.max_bytes:raise SourceError('导出文件超过 512 MB，请分包导入。')
        scan=(self.tail+value).upper()
        if b'\0' in value or b'<!DOCTYPE' in scan or b'<!ENTITY' in scan:
            raise SourceError('只支持不含 DTD 或自定义实体的 UTF-8 XML 导出文件。')
        self.tail=scan[-16:];self.sha.update(value)
        return value


class MediaWikiExportSource:
    authoritative_inventory=False  # A file may be only one part of a larger export.
    missing_is_deletion=False
    def __init__(self,path,grant,work_dir,cancel=None,max_pages=100000):
        if not isinstance(grant,SourceGrant):raise AuthorizationRequired('导入来源资料前需要实际许可范围记录。')
        self.grant=grant;self.cancel=cancel or threading.Event();self.temp=None;self.db=None
        path=Path(path)
        if path.stat().st_size>512*1024*1024:raise SourceError('导出文件超过 512 MB，请分包导入。')
        work_dir=Path(work_dir);work_dir.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='source-export-',dir=work_dir)
        if not Path(self.temp.name).resolve().is_relative_to(work_dir.resolve()):
            raise SourceError('导入暂存目录无效。')
        try:
            self.db=sqlite3.connect(Path(self.temp.name)/'export.sqlite3')
            self.db.executescript('''
                CREATE TABLE pages (pageid INTEGER PRIMARY KEY,title TEXT UNIQUE,ns INTEGER,revision TEXT,timestamp TEXT,raw TEXT,categories TEXT);
                CREATE TABLE memberships (category TEXT,title TEXT,ns INTEGER,pageid INTEGER,PRIMARY KEY(category,title));
            ''')
            with path.open('rb') as raw:
                stream=CheckedReader(raw,self.cancel,512*1024*1024)
                count=self._index(stream,max_pages)
            self.provenance={'input_kind':'local_mediawiki_xml','input_sha256':stream.sha.hexdigest(),
                             'inventory_basis':'pages present in this export only; not verified against current live wiki'}
            self.page_count=count;self.db.commit()
        except (ET.ParseError,ValueError,sqlite3.IntegrityError) as error:
            self.close();raise SourceError('导出包结构错误、编号重复或缺少有效修订，未修改现有来源缓存。') from None
        except Exception:
            self.close();raise

    def _index(self,stream,max_pages):
        root=None;ns='';valid_site=False;count=0;latest=None;page_element=None
        for event,element in ET.iterparse(stream,events=('start','end')):
            if root is None:
                root=element
                if not re.fullmatch(r'\{https?://www\.mediawiki\.org/xml/export-0\.\d+/\}mediawiki',root.tag):
                    raise SourceError('不是支持的 MediaWiki XML 导出格式。')
                ns=root.tag.split('}')[0]+'}'
            local=element.tag.removeprefix(ns)
            if event=='start':
                if local=='page':
                    if not valid_site:raise SourceError('导出包缺少本来源站点信息，或页面出现在站点信息之前。')
                    latest=None;page_element=element
                continue
            if local=='siteinfo':
                base=element.findtext(ns+'base','')
                url=urlsplit(base)
                if (url.scheme not in ('http','https') or url.hostname!=urlsplit(ORIGIN).hostname or url.username or url.password):
                    raise SourceError('导出包站点与授权记录中的鸣潮灰机来源不一致。')
                valid_site=True;root.remove(element)
            elif local=='revision' and page_element is not None:
                if page_element.findtext(ns+'ns','') not in ('0','14'):
                    page_element.remove(element);continue
                revision=element.findtext(ns+'id','')
                if not revision.isdecimal() or int(revision)<=0:raise SourceError('导出包缺少真实修订号。')
                # Export 0.11 can put non-main content in <content>; a direct
                # revision <text> is the main slot. Never select an auxiliary slot.
                text=element.find(ns+'text')
                model=element.findtext(ns+'model','wikitext')
                if text is None:
                    for content in element.findall(ns+'content'):
                        if content.findtext(ns+'role','')=='main':
                            text=content.find(ns+'text');model=content.findtext(ns+'model','wikitext');break
                readable=text is not None and 'deleted' not in text.attrib and 'location' not in text.attrib and len(text)==0
                body=(text.text or '') if readable else ''
                if len(body.encode('utf-8'))>5*1024*1024:raise SourceError('单页修订超过 5 MB，请缩小来源范围。')
                if latest is None or int(revision)>int(latest['revision']):
                    latest={'revision':revision,'timestamp':element.findtext(ns+'timestamp',''),'raw':body,'readable':readable,'model':model}
                page_element.remove(element)
            elif local=='page':
                title=element.findtext(ns+'title','').strip();key=element.findtext(ns+'id','')
                namespace=element.findtext(ns+'ns','')
                if not title or not key.isdecimal() or not namespace.lstrip('-').isdecimal():
                    raise SourceError('导出包页面缺少标题、命名空间、编号或修订。')
                count+=1
                if count>max_pages:raise SourceError('导出包超过页面数量上限。')
                pageid=int(key);namespace=int(namespace)
                if pageid<=0:raise SourceError('页面编号无效。')
                if namespace not in (0,14):
                    root.remove(element);page_element=None;continue
                if latest is None or not latest['readable']:raise SourceError('导出包包含不可读取的最新主内容修订。')
                if latest['model']!='wikitext':raise SourceError('当前只支持正文及分类页的 wikitext 内容模型。')
                categories=wiki_categories(latest['raw'])
                self.db.execute('INSERT INTO pages VALUES (?,?,?,?,?,?,?)',(pageid,title,namespace,latest['revision'],latest['timestamp'],latest['raw'],json.dumps(categories,ensure_ascii=False)))
                if namespace in (0,14):
                    self.db.executemany('INSERT INTO memberships VALUES (?,?,?,?)',[(c,title,namespace,pageid) for c in categories])
                root.remove(element);page_element=None
        if not valid_site or not count:raise SourceError('导出包没有可用的站点及页面。')
        return count

    def _cancel(self,cancel):
        if cancel.is_set():raise InterruptedError('导出包导入已停止。')

    def members(self,category,cancel):
        cursor=self.db.execute('SELECT title,ns,pageid FROM memberships WHERE category=? ORDER BY title',(category,))
        while True:
            self._cancel(cancel);rows=cursor.fetchmany(100)
            if not rows:return
            yield [{'title':title,'ns':ns,'pageid':key,'type':'subcat' if ns==14 else 'page'} for title,ns,key in rows]

    def links(self,title,cancel):
        self._cancel(cancel);row=self.db.execute('SELECT raw FROM pages WHERE title=?',(title,)).fetchone()
        if row is None:raise SourceError('导出包缺少授权记录指定的任务目录页。')
        text=re.sub(r'<!--.*?-->|<nowiki\b[^>]*>.*?</nowiki>','',row[0],flags=re.S|re.I)
        titles=sorted({name.split('#')[0].strip() for name in re.findall(r'\[\[([^\]|]+)(?:\|[^\]]*)?\]\]',text)})
        for offset in range(0,len(titles),100):
            self._cancel(cancel);yield [{'title':name} for name in titles[offset:offset+100]]

    def metadata(self,titles,cancel):
        rows=[]
        for title in titles:
            self._cancel(cancel);row=self.db.execute('SELECT pageid,revision,categories FROM pages WHERE title=? AND ns=0',(title,)).fetchone()
            rows.append({'title':title,'pageid':row[0],'lastrevid':row[1],'categories':[{'title':name} for name in json.loads(row[2])]} if row else {'title':title,'missing':True})
        return rows

    def prefix_pages(self,prefix,cancel):
        escaped=prefix.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        cursor=self.db.execute("SELECT title,pageid FROM pages WHERE ns=0 AND title LIKE ? ESCAPE '\\' ORDER BY title",(escaped,))
        while True:
            self._cancel(cancel);rows=cursor.fetchmany(100)
            if not rows:return
            yield [{'title':title,'pageid':key} for title,key in rows]

    def page(self,page_id,cancel):
        self._cancel(cancel);row=self.db.execute('SELECT title,revision,timestamp,raw FROM pages WHERE pageid=? AND ns=0',(page_id,)).fetchone()
        return {'pageid':page_id,'title':row[0],'revision':row[1],'timestamp':row[2],'wikitext':row[3]} if row else None

    def close(self):
        if self.db is not None:self.db.close();self.db=None
        if self.temp is not None:self.temp.cleanup();self.temp=None
