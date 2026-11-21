"""Authorized read-only MediaWiki sync, revision cache and quarantine review.

No access restrictions are bypassed. An authorization record is mandatory for
bulk reads; the default shipped configuration cannot activate synchronization.
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
import hashlib
import json
import math
import re
from pathlib import Path
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from source_parser import PARSER_VERSION,split_sections

ORIGIN="https://wuwa.huijiwiki.com"


class SourceError(RuntimeError):pass
class AuthorizationRequired(SourceError):pass
class AccessDenied(SourceError):pass


@dataclass(frozen=True)
class SourceGrant:
    reference:str
    granted_by:str
    categories:tuple
    seed_pages:tuple
    interval:float=2.0
    page_prefixes:tuple=()

    @classmethod
    def load(cls,path):
        try:
            if Path(path).stat().st_size>65536:raise AuthorizationRequired("授权记录超过大小限制。")
        except OSError:raise AuthorizationRequired("尚未提供可用的数据授权记录，灰机批量同步未启用。") from None
        try:data=json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError,ValueError):raise AuthorizationRequired("尚未提供可用的数据授权记录，灰机批量同步未启用。") from None
        required_usage={"bulk_read","local_retrieval","model_context"}
        if not isinstance(data,dict):raise AuthorizationRequired("授权记录需要是 JSON 对象。")
        uses=data.get("allowed_uses",[])
        if (data.get("enabled") is not True or data.get("source")!="huiji-wuwa"
                or not isinstance(uses,list) or not all(isinstance(x,str) for x in uses)
                or not required_usage.issubset(uses)
                or not isinstance(data.get("authorization_reference"),str) or not data["authorization_reference"].strip()
                or not isinstance(data.get("granted_by"),str) or not data["granted_by"].strip()):
            raise AuthorizationRequired("需要站方授权依据及批量读取、检索和模型上下文用途的范围记录。")
        categories=data.get("categories",[]);seeds=data.get("seed_pages",[])
        prefixes=data.get('page_prefixes',[])
        if (not isinstance(categories,list) or not categories or not all(isinstance(x,str) and x.startswith("分类:") for x in categories)
                or not isinstance(seeds,list) or not all(isinstance(x,str) for x in seeds)
                or not isinstance(prefixes,list) or not all(isinstance(x,str) and x.strip() and len(x)<=200 for x in prefixes)):
            raise AuthorizationRequired("授权记录缺少明确的来源分类范围。")
        try:interval=float(data.get("request_interval_seconds",2))
        except (ValueError,TypeError):raise AuthorizationRequired("请求间隔需要是有限数值。") from None
        if not math.isfinite(interval) or interval>3600:raise AuthorizationRequired("请求间隔需要是有限数值。")
        return cls(str(data["authorization_reference"]),str(data["granted_by"]),tuple(categories),tuple(seeds),max(1,interval),tuple(prefixes))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None


def _challenge(headers, raw):
    headers = headers or {}
    marked = any(key.lower()=='cf-mitigated' and str(value).lower()=='challenge'
                 for key,value in headers.items())
    return marked or bool(re.search(br'challenge-platform|cf_chl|cf-chl',raw[:65536],re.I))


def _denied_message(status, headers, raw):
    kind='Cloudflare 验证页' if _challenge(headers,raw) else '访问拒绝'
    ray=next((str(value) for key,value in (headers or {}).items() if key.lower()=='cf-ray'),'')
    evidence=f'；请求标识 {ray}' if re.fullmatch(r'[A-Za-z0-9-]{1,100}',ray) else ''
    return f'灰机返回 HTTP {status}（{kind}{evidence}），已停止读取；请使用站方提供的正常接口访问方式。'


class MediaWikiSource:
    provenance={'input_kind':'mediawiki_api','inventory_basis':'configured categories and prefixes through public MediaWiki query API'}
    def __init__(self,grant,opener=None):
        if not isinstance(grant,SourceGrant):raise AuthorizationRequired("批量读取前需要数据授权记录。")
        self.grant=grant;self.last_request=0
        self.opener=opener or urllib.request.build_opener(NoRedirect())

    def query(self,params,cancel):
        if cancel.is_set():raise InterruptedError("同步已停止。")
        wait=max(0,self.grant.interval-(time.monotonic()-self.last_request))
        if cancel.wait(wait):raise InterruptedError("同步已停止。")
        query={"action":"query","format":"json","formatversion":"2","maxlag":"5",**params}
        if query["action"]!="query":raise SourceError("同步器只支持只读 query 接口。")
        url=ORIGIN+"/api.php?"+urllib.parse.urlencode(query)
        req=urllib.request.Request(url,headers={"User-Agent":"DeskpetYY/0.4 (authorized read-only corpus sync)","Accept":"application/json"})
        self.last_request=time.monotonic()
        try:
            with self.opener.open(req,timeout=25) as response:
                raw=response.read(5*1024*1024+1)
                headers=getattr(response,'headers',{})
                status=getattr(response,'code',200)
            if _challenge(headers,raw):raise AccessDenied(_denied_message(status,headers,raw))
            if len(raw)>5*1024*1024:raise SourceError("来源响应过大，请减少单批读取范围。")
            result=json.loads(raw)
            if not isinstance(result,dict):raise SourceError('来源未返回 JSON 对象，已保留缓存并停止本轮读取。')
            if "error" in result:raise SourceError("来源接口拒绝或暂时无法执行该读取，请检查访问权限与服务状态。")
            return result
        except urllib.error.HTTPError as error:
            try:
                status=error.code;headers=error.headers;raw=error.read(65536)
            finally:error.close()
            if status in (401,403) or _challenge(headers,raw):raise AccessDenied(_denied_message(status,headers,raw)) from None
            raise SourceError(f"来源暂时不可读（HTTP {status}），保留缓存等待后续同步。") from None
        except (urllib.error.URLError,OSError,ValueError):
            raise SourceError("来源连接或返回格式异常，保留已有缓存。") from None

    def members(self,category,cancel):
        token={};seen=set()
        while True:
            data=self.query({"list":"categorymembers","cmtitle":category,"cmtype":"page|subcat","cmprop":"ids|title|type","cmlimit":"100",**token},cancel)
            yield data.get("query",{}).get("categorymembers",[])
            token=data.get("continue",{})
            if not token:return
            signature=json.dumps(token,sort_keys=True)
            if signature in seen:raise SourceError("来源分页游标重复，不能确认目录完整。")
            seen.add(signature)

    def links(self,title,cancel):
        token={};seen=set()
        while True:
            data=self.query({"prop":"links","titles":title,"plnamespace":"0","pllimit":"100",**token},cancel)
            for page in data.get("query",{}).get("pages",[]):
                yield page.get("links",[])
            token=data.get("continue",{})
            if not token:return
            signature=json.dumps(token,sort_keys=True)
            if signature in seen:raise SourceError("来源链接分页重复。")
            seen.add(signature)

    def prefix_pages(self,prefix,cancel):
        token={};seen=set()
        while True:
            data=self.query({'list':'allpages','apnamespace':'0','apprefix':prefix,'aplimit':'100',**token},cancel)
            yield data.get('query',{}).get('allpages',[])
            token=data.get('continue',{})
            if not token:return
            signature=json.dumps(token,sort_keys=True)
            if signature in seen:raise SourceError('来源前缀目录分页重复。')
            seen.add(signature)

    def metadata(self,titles,cancel):
        result={}
        for offset in range(0,len(titles),40):
            token={};seen=set();pages={};aliases={}
            while True:
                data=self.query({"prop":"info|categories","cllimit":"500","redirects":"1","titles":"|".join(titles[offset:offset+40]),**token},cancel)
                query=data.get("query",{})
                aliases.update({x["from"]:x["to"] for x in query.get("normalized",[])+query.get('redirects',[])})
                for page in query.get("pages",[]):
                    previous=pages.get(page['title'],{})
                    categories={c['title']:c for c in previous.get('categories',[])+page.get('categories',[])}
                    pages[page['title']]={**previous,**page,'categories':list(categories.values())}
                token=data.get('continue',{})
                if not token:break
                signature=json.dumps(token,sort_keys=True)
                if signature in seen:raise SourceError("来源分类元数据分页重复。")
                seen.add(signature)
            for page in pages.values():
                def resolve(title):
                    seen=set()
                    while title in aliases:
                        if title in seen:raise SourceError('来源标题映射循环，已停止目录归并。')
                        seen.add(title);title=aliases[title]
                    return title
                requested=[title for title in titles[offset:offset+40] if resolve(title)==page.get("title")]
                previous=result.get(page['title'],{})
                categories={c['title']:c for c in previous.get('categories',[])+page.get('categories',[])}
                result[page['title']]={**previous,**page,'categories':list(categories.values()),
                    'requested_titles':list(dict.fromkeys(previous.get('requested_titles',[])+requested))}
        return list(result.values())

    def page(self,page_id,cancel):
        data=self.query({"prop":"revisions","pageids":str(page_id),"rvprop":"ids|timestamp|content","rvslots":"main"},cancel)
        pages=data.get("query",{}).get("pages",[])
        if not pages or pages[0].get("missing"):return None
        page=pages[0];revision=page["revisions"][0]
        content=revision.get("slots",{}).get("main",{})
        return {"pageid":page["pageid"],"title":page["title"],"revision":str(revision["revid"]),
                "timestamp":revision.get("timestamp"),"wikitext":content.get("content",content.get("*",""))}


class SourceCache:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS pages (title TEXT PRIMARY KEY, pageid INTEGER, revision TEXT,
                    categories TEXT, state TEXT NOT NULL, fetched REAL, checked REAL);
                CREATE TABLE IF NOT EXISTS revisions (pageid INTEGER, revision TEXT, title TEXT, raw TEXT, sha256 TEXT,
                    fetched REAL, PRIMARY KEY(pageid,revision));
                CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY,pageid INTEGER,revision TEXT,title TEXT,section TEXT,
                    text TEXT,categories TEXT,reviewed INTEGER DEFAULT 0,gate TEXT,active INTEGER DEFAULT 1,warning TEXT);
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY,value TEXT);
            """)
            if 'parser_version' not in {row[1] for row in db.execute('PRAGMA table_info(pages)')}:
                db.execute("ALTER TABLE pages ADD COLUMN parser_version TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=10)
        try:
            with db:yield db
        finally:db.close()

    def state(self,key,value=None):
        with self.db() as db:
            if value is not None:
                db.execute("INSERT OR REPLACE INTO state VALUES (?,?)",(key,json.dumps(value,ensure_ascii=False)))
                return value
            row=db.execute("SELECT value FROM state WHERE key=?",(key,)).fetchone()
            return json.loads(row[0]) if row else None

    @staticmethod
    def _highwater(db,page_id,observed=None,title=None):
        key='revision_highwater:'+str(page_id)
        row=db.execute('SELECT value FROM state WHERE key=?',(key,)).fetchone()
        saved=json.loads(row[0]) if row else None
        values=[saved,observed,*[r[0] for r in db.execute('SELECT revision FROM pages WHERE pageid=?',(page_id,))]]
        title_saved=None;title_key='title_revision_highwater:'+title if title is not None else None
        if title_key:
            row=db.execute('SELECT value FROM state WHERE key=?',(title_key,)).fetchone()
            title_saved=json.loads(row[0]) if row else None
            values.extend([title_saved,*[r[0] for r in db.execute('SELECT revision FROM pages WHERE title=?',(title,))]])
        valid=[v for v in values if isinstance(v,str) and v.isdecimal()]
        newest=max(valid,key=int) if valid else None
        if observed is not None and newest is not None and newest!=saved:
            db.execute('INSERT OR REPLACE INTO state VALUES (?,?)',(key,json.dumps(newest)))
        if title_key and observed is not None and newest is not None and newest!=title_saved:
            db.execute('INSERT OR REPLACE INTO state VALUES (?,?)',(title_key,json.dumps(newest)))
        return newest

    def highest_revision(self,page_id,title=None):
        with self.db() as db:return self._highwater(db,page_id,title=title)

    def note_revision(self,title,page_id,revision):
        """Withdraw known-stale approvals before a possibly slow/failed download."""
        if not revision.isdecimal():return False
        with self.db() as db:
            newest=self._highwater(db,page_id,revision,title)
            row=db.execute('SELECT pageid,revision,state,title FROM pages WHERE title=?',(title,)).fetchone()
            if row is None:
                row=db.execute('''SELECT pageid,revision,state,title FROM pages WHERE pageid=?
                    AND state<>'out_of_scope' ORDER BY CAST(revision AS INTEGER) DESC LIMIT 1''',(page_id,)).fetchone()
            if row and (row[0]!=page_id or row[3]!=title or (row[1] and row[1].isdecimal() and int(row[1])<int(newest))):
                db.execute("UPDATE pages SET state='stale',checked=? WHERE title=?",(time.time(),row[3]))
                db.execute('UPDATE chunks SET reviewed=0,gate=NULL WHERE pageid=?',(row[0],))
                if row[0]!=page_id:db.execute('UPDATE chunks SET active=0 WHERE pageid=?',(row[0],))
                return True
        return False

    def put(self,page,categories):
        sections=split_sections(page["pageid"],page["title"],page["wikitext"])
        now=time.time()
        with self.db() as db:
            known=self._highwater(db,page['pageid'],title=page['title'])
            if known and page['revision'].isdecimal() and int(page['revision'])<int(known):
                raise SourceError('正文修订落后于已经确认的来源修订，已保留缓存但不恢复旧审核。')
            digest=hashlib.sha256(page['wikitext'].encode()).hexdigest()
            historical=db.execute('SELECT sha256 FROM revisions WHERE pageid=? AND revision=?',(page['pageid'],page['revision'])).fetchone()
            if historical and historical[0]!=digest:raise SourceError('同一页面修订对应了不同正文，已保留原缓存并停止。')
            self._highwater(db,page['pageid'],page['revision'],page['title'])
            old=db.execute("SELECT revision,parser_version,pageid FROM pages WHERE title=?",(page["title"],)).fetchone()
            changed=old is None or old!=(page["revision"],PARSER_VERSION,page["pageid"])
            db.execute("INSERT OR IGNORE INTO revisions VALUES (?,?,?,?,?,?)",(page["pageid"],page["revision"],page["title"],page["wikitext"],digest,now))
            db.execute("INSERT OR REPLACE INTO pages(title,pageid,revision,categories,state,fetched,checked,parser_version) VALUES (?,?,?,?,?,?,?,?)",
                       (page["title"],page["pageid"],page["revision"],json.dumps(sorted(categories),ensure_ascii=False),"ready",now,now,PARSER_VERSION))
            if changed:
                if old and old[2]!=page['pageid']:
                    db.execute('UPDATE chunks SET active=0,reviewed=0,gate=NULL WHERE pageid=?',(old[2],))
                db.execute("UPDATE chunks SET active=0,reviewed=0 WHERE pageid=?",(page["pageid"],))
                for item in sections:
                    db.execute("INSERT OR REPLACE INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (item["id"],page["pageid"],page["revision"],item["title"],item["section"],item["text"],json.dumps(sorted(categories),ensure_ascii=False),0,None,1,item["parse_warning"]))
        return changed

    def reparse(self,title):
        """Rebuild stale projections from exact cached raw text, without a request."""
        with self.db() as db:
            row=db.execute('''SELECT p.pageid,p.revision,r.raw,p.categories FROM pages p
                JOIN revisions r ON r.pageid=p.pageid AND r.revision=p.revision
                WHERE p.title=? AND p.state='ready' AND p.parser_version<>?''',(title,PARSER_VERSION)).fetchone()
        if row is None:return False
        pageid,revision,raw,categories=row
        return self.put({'pageid':pageid,'revision':revision,'title':title,'wikitext':raw},json.loads(categories))

    def outdated_titles(self):
        with self.db() as db:
            return [row[0] for row in db.execute(
                "SELECT title FROM pages WHERE state='ready' AND parser_version<>? ORDER BY title",(PARSER_VERSION,))]

    def mark(self,title,state,page_id=None):
        with self.db() as db:
            previous=db.execute("SELECT pageid FROM pages WHERE title=?",(title,)).fetchone()
            db.execute("INSERT INTO pages(title,pageid,state,checked) VALUES (?,?,?,?) ON CONFLICT(title) DO UPDATE SET state=excluded.state,checked=excluded.checked",(title,page_id,state,time.time()))
            if state=="missing" and previous:
                db.execute("UPDATE chunks SET active=0,reviewed=0 WHERE title=?",(title,))

    def update_categories(self,title,categories):
        serialized=json.dumps(sorted(categories),ensure_ascii=False)
        with self.db() as db:
            previous=db.execute("SELECT categories FROM pages WHERE title=?",(title,)).fetchone()
            changed=bool(previous and previous[0]!=serialized)
            db.execute("UPDATE pages SET categories=?,checked=? WHERE title=?",(serialized,time.time(),title))
            if changed:
                db.execute("UPDATE chunks SET categories=?,reviewed=0,gate=NULL WHERE title=? AND active=1",(serialized,title))
        return changed

    def revision(self,title):
        with self.db() as db:
            row=db.execute("SELECT revision FROM pages WHERE title=? AND state='ready'",(title,)).fetchone()
            return row[0] if row else None

    def coverage(self):
        with self.db() as db:
            pages=dict(db.execute("SELECT state,COUNT(*) FROM pages GROUP BY state"))
            chunks=db.execute('''SELECT c.categories,c.reviewed,c.gate,p.parser_version FROM chunks c
                LEFT JOIN pages p ON p.pageid=c.pageid AND p.title=c.title WHERE c.active=1''').fetchall()
            active=len(chunks)
            excluded=sum('内测设定' in json.loads(categories) for categories,_,_,_ in chunks)
            reviewed=sum(bool(approved and gate is not None and version==PARSER_VERSION and '内测设定' not in json.loads(categories)) for categories,approved,gate,version in chunks)
            empty=db.execute("SELECT COUNT(*) FROM pages p WHERE p.state='ready' AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.pageid=p.pageid AND c.active=1)").fetchone()[0]
        run=self.state("last_run") or {}
        return {"pages":pages,"active_chunks":active,"reviewed_mapped_chunks":reviewed,"excluded_chunks":excluded,"full_story_complete":False,
                "pending_chunks":active-reviewed-excluded,"pages_without_text":empty,"last_run":run,
                "source_scope_complete":bool(run.get("status")=="success" and run.get("inventory_complete") and run.get("inventory_count",0)>0
                                and run.get('input_kind')!='local_mediawiki_xml'
                                and not pages.get("error") and not pages.get("missing") and not empty and active-excluded>0 and active-excluded==reviewed)}

    def list_chunks(self):
        with self.db() as db:
            db.row_factory=sqlite3.Row
            return [dict(row) for row in db.execute('''SELECT c.*,p.state AS source_state,p.parser_version FROM chunks c
                JOIN pages p ON p.pageid=c.pageid AND p.title=c.title
                WHERE c.active=1 ORDER BY c.title,c.section,c.id''')]

    def reconcile(self,titles):
        """Only retire absent pages after a complete inventory and metadata pass."""
        with self.db() as db:
            for title,page_id in db.execute("SELECT title,pageid FROM pages").fetchall():
                if title not in titles:
                    db.execute("UPDATE pages SET state='out_of_scope',checked=? WHERE title=?",(time.time(),title))
                    db.execute("UPDATE chunks SET active=0,reviewed=0 WHERE title=?",(title,))

    def review(self,chunk_id,gate,story,expected_revision=None,expected_text=None):
        if gate not in story.quests:raise ValueError("先导入并校对对应任务目录，再设置解锁条件。")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute('''SELECT c.revision,c.categories,c.text,p.state,p.parser_version FROM chunks c
                JOIN pages p ON p.pageid=c.pageid AND p.title=c.title WHERE c.id=? AND c.active=1''',(chunk_id,)).fetchone()
            if not row:raise ValueError("该片段已失效，请查看当前版本。")
            if row[3]!='ready':raise ValueError('来源修订待更新或核验尚未完成，不能重新批准旧正文。')
            if row[4]!=PARSER_VERSION:raise ValueError('本地正文需要重新整理，请完成后再阅读和审核。')
            if expected_revision is not None and row[0]!=expected_revision:raise ValueError("审核期间来源已更新，请刷新后重新阅读。")
            if expected_text is not None and row[2]!=expected_text:raise ValueError("审核期间正文提取结果已更新，请刷新后重新阅读。")
            if '内测设定' in json.loads(row[1]):raise ValueError("内测设定默认排除，不能发布到剧情对话。")
            db.execute("UPDATE chunks SET reviewed=1,gate=? WHERE id=?",(gate,chunk_id))

    def review_many(self,approvals,story,review_file_sha256=None,withdrawals=()):
        """Approve a fully validated batch atomically against exact current text."""
        if not isinstance(approvals,list) or len(approvals)>10000:raise ValueError('审核批次格式或大小异常。')
        if review_file_sha256 is not None and not re.fullmatch('[0-9a-f]{64}',review_file_sha256):raise ValueError('审核报告哈希异常。')
        if not isinstance(withdrawals,(list,tuple)) or len(withdrawals)>10000:raise ValueError('撤回批次格式异常。')
        updates=[];seen=set();audit={};revoked=[]
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for approval in approvals:
                if not isinstance(approval,dict):raise ValueError('审核项必须是对象。')
                key=approval.get('id');gate=approval.get('gate')
                if not isinstance(key,str) or key in seen or not isinstance(gate,str) or gate not in story.quests:
                    raise ValueError('审核项包含重复片段或未知任务。')
                seen.add(key)
                row=db.execute('''SELECT c.revision,c.categories,c.text,c.warning,p.parser_version
                    FROM chunks c JOIN pages p ON p.pageid=c.pageid AND p.title=c.title
                    WHERE c.id=? AND c.active=1 AND p.state='ready' ''',(key,)).fetchone()
                if row is None:raise ValueError('审核期间片段已失效，请重新读取。')
                revision,categories,text,warning,version=row
                if (revision!=approval.get('source_revision') or
                        hashlib.sha256(text.encode()).hexdigest()!=approval.get('text_sha256') or version!=PARSER_VERSION):
                    raise ValueError('审核期间修订或提取正文已更新，请重新核对。')
                if '内测设定' in json.loads(categories) or warning not in ('projected_templates','needs_progress_review') or '{{' in text:
                    raise ValueError('批量审核不能批准内测或含未展开模板的片段。')
                required=approval.get('required_tasks',[]);kind=approval.get('kind','source_excerpt')
                if (kind not in ('source_excerpt','summary','analysis','inference') or not isinstance(required,list)
                        or not all(isinstance(q,str) and q in story.quests for q in required)
                        or len(required)!=len(set(required))):
                    raise ValueError('审核项包含未知资料性质或无效的联合解锁任务。')
                if any(story.quests[q].get('unresolved_requires') for q in [gate,*required]):
                    raise ValueError('联合解锁任务仍有未核实前置，不能批量批准。')
                updates.append((gate,key))
                audit[key]={'gate':gate,'source_revision':revision,'text_sha256':approval['text_sha256'],
                            'reviewer':approval.get('reviewer','unspecified'),
                            'reason':approval.get('reason',''),'review_method':'ai_assisted',
                            'review_file_sha256':review_file_sha256,'kind':kind,'required_tasks':sorted(required)}
            for item in withdrawals:
                if not isinstance(item,dict) or not isinstance(item.get('id'),str) or item['id'] in seen:
                    raise ValueError('撤回记录重复或与批准项冲突。')
                key=item['id'];seen.add(key)
                row=db.execute('SELECT revision,text FROM chunks WHERE id=? AND active=1',(key,)).fetchone()
                if (row is None or row[0]!=item.get('source_revision') or
                        hashlib.sha256(row[1].encode()).hexdigest()!=item.get('text_sha256')):
                    raise ValueError('撤回期间正文已变化，请重新核对。')
                revoked.append((key,))
            db.executemany('UPDATE chunks SET reviewed=1,gate=? WHERE id=?',updates)
            db.executemany('UPDATE chunks SET reviewed=0,gate=NULL WHERE id=?',revoked)
            previous=db.execute("SELECT value FROM state WHERE key='batch_review_log'").fetchone()
            log=json.loads(previous[0]) if previous else {};log.update(audit)
            for key, in revoked:log.pop(key,None)
            db.execute("INSERT OR REPLACE INTO state VALUES ('batch_review_log',?)",(json.dumps(log,ensure_ascii=False),))
        return len(updates)

    def reviewed_materials(self):
        with self.db() as db:
            rows=db.execute('''SELECT c.id,c.title,c.section,c.text,c.categories,c.gate,c.revision FROM chunks c
                JOIN pages p ON p.pageid=c.pageid AND p.title=c.title
                WHERE c.active=1 AND c.reviewed=1 AND c.gate IS NOT NULL AND p.parser_version=?''',(PARSER_VERSION,)).fetchall()
        items=[];review_log=self.state('batch_review_log') or {}
        for key,title,section,text,categories,gate,revision in rows:
            if '内测设定' in json.loads(categories):continue
            labels=set(json.loads(categories))
            if title.endswith('/经历'):labels.add('人物经历')
            audit=review_log.get(key,{})
            assisted=(audit.get('source_revision')==revision and audit.get('gate')==gate and
                      audit.get('text_sha256')==hashlib.sha256(text.encode()).hexdigest())
            kind=audit.get('kind','source_excerpt') if assisted else ('analysis' if title.startswith('考据/') else 'source_excerpt')
            items.append({"id":key,"title":title,"section":section,"text":text,"categories":sorted(labels),
                          "characters":[title.split('/')[0]] if title.endswith('/经历') else [],"terms":[],"quests":[gate],"available_after":gate,
                          "kind":kind,"perspective":"reported","reviewed":True,"managed_source":"huiji",
                          "source_url":ORIGIN+"/wiki/"+urllib.parse.quote(title,safe="/"),"source_revision":revision,
                          "review_method":'ai_assisted' if assisted else 'unspecified',
                          "review_file_sha256":audit.get('review_file_sha256') if assisted else None})
            if assisted and audit.get('required_tasks'):
                items[-1]['required_tasks']=audit['required_tasks']
                items[-1]['quests']=sorted({gate,*audit['required_tasks']})
            if '时间线' in labels and (heading:=re.search(r'^卡片标题：(.+)$',text,re.M)):
                items[-1]['display_title']=heading[1]
        return items

    def export_reviewed(self,path):
        items=self.reviewed_materials()
        Path(path).write_text(json.dumps({"schema_version":1,"materials":items},ensure_ascii=False,indent=2),encoding="utf-8")
        return len(items)


class LocalProjectionRebuild:
    """Re-extract exact cached raw revisions, without grants or HTTP clients."""
    def __init__(self,cache):self.cache=cache

    def run(self,cancel,callback):
        run={'input_kind':'local_projection_rebuild','status':'running','reparsed':0,'fetched':0,'unchanged':0}
        try:
            for title in self.cache.outdated_titles():
                if cancel.is_set():raise InterruptedError()
                if self.cache.reparse(title):
                    run['reparsed']+=1;callback({'kind':'changed','title':title})
            run['status']='success';return run
        except InterruptedError:
            run['status']='cancelled';raise
        except Exception:
            run['status']='error';raise
        finally:self.cache.state('last_projection_rebuild',run)


class WikiSynchronizer:
    def __init__(self,cache,grant_path,source_factory=MediaWikiSource):
        self.cache=cache;self.grant_path=Path(grant_path);self.source_factory=source_factory
        self.lock=threading.Lock()

    def run(self,cancel=None,callback=lambda event:None,max_pages=10000):
        cancel=cancel or threading.Event()
        grant=SourceGrant.load(self.grant_path)  # Must fail BEFORE any source construction/request.
        if not self.lock.acquire(blocking=False):raise SourceError("同步已经在运行。")
        run={"started":time.time(),"status":"running","inventory_complete":False,"inventory_count":0,"scope_reconciled":False,"fetched":0,"reparsed":0,"unchanged":0,"older_skipped":0,"errors":0,"authorization_reference":grant.reference}
        self.cache.state("last_run",run)
        source=None
        try:
            source=self.source_factory(grant)
            for key in ('input_kind','input_sha256','inventory_basis'):
                value=getattr(source,'provenance',{}).get(key)
                if value is not None:run[key]=value
            todo=list(grant.categories);visited=set();inventory={};empty=[]
            while todo:
                if cancel.is_set():raise InterruptedError("同步已停止。")
                category=todo.pop(0)
                if category in visited or category=="分类:内测设定":continue
                visited.add(category);count=0
                for batch in source.members(category,cancel):
                    count+=len(batch)
                    for item in batch:
                        if item.get("type")=="subcat" or item.get("ns")==14:
                            todo.append(item["title"])
                        else:inventory.setdefault(item["title"],set()).add(category.removeprefix("分类:"))
                    if len(inventory)>max_pages:raise SourceError("目录超过本轮上限，覆盖不完整，不能标记全量完成。")
                    self.cache.state("inventory",{title:sorted(cats) for title,cats in inventory.items()})
                if not count:empty.append(category)
                callback({"kind":"status","text":f"已遍历 {len(visited)} 个分类，发现 {len(inventory)} 页"})
            for seed in grant.seed_pages:
                for batch in source.links(seed,cancel):
                    for item in batch:
                        if re_task_title(item["title"]):inventory.setdefault(item["title"],set()).add("任务")
                        elif any(item['title'].startswith(prefix) for prefix in grant.page_prefixes):
                            inventory.setdefault(item['title'],set()).add('档案回顾' if item['title'].startswith('档案回顾/') else '来源目录')
                    if len(inventory)>max_pages:raise SourceError("任务目录超过本轮上限。")
            for prefix in grant.page_prefixes:
                for batch in source.prefix_pages(prefix,cancel):
                    for item in batch:
                        if not item['title'].startswith(prefix):raise SourceError('来源返回了配置前缀之外的页面。')
                        kind='任务' if re_task_title(item['title']) else ('档案回顾' if item['title'].startswith('档案回顾/') else '来源目录')
                        inventory.setdefault(item['title'],set()).add(kind)
                    if len(inventory)>max_pages:raise SourceError('前缀目录超过本轮页面上限。')
            run.update(inventory_complete=True,inventory_count=len(inventory),categories=sorted(visited),empty_categories=empty)
            self.cache.state("inventory",{title:sorted(cats) for title,cats in inventory.items()})
            resolved=set();canonical=set();handled_ids=set()
            for page in source.metadata(sorted(inventory),cancel):
                if cancel.is_set():raise InterruptedError("同步已停止。")
                title=page["title"]
                requested=page.get("requested_titles",[title])
                requested=[item for item in requested if item in inventory]
                if not requested:raise SourceError("来源元数据包含目录外页面，无法确认对应关系。")
                resolved.update(requested);canonical.add(title)
                categories=set().union(*(inventory[item] for item in requested))
                categories.update(c['title'].removeprefix('分类:') for c in page.get('categories',[]) if c.get('title','').startswith('分类:'))
                if page.get("missing"):
                    if getattr(source,'missing_is_deletion',True):self.cache.mark(title,"missing")
                    run["errors"]+=1;continue
                if page["pageid"] in handled_ids:continue
                handled_ids.add(page["pageid"])
                revision=str(page.get("lastrevid",""))
                cached=self.cache.revision(title)
                known=self.cache.highest_revision(page['pageid'],title)
                if revision.isdecimal() and known and int(revision)<int(known):
                    run['older_skipped']+=1;continue
                if self.cache.note_revision(title,page['pageid'],revision):
                    callback({'kind':'changed','title':title,'url':ORIGIN+'/wiki/'+urllib.parse.quote(title,safe='/')})
                if revision and cached==revision:
                    metadata_changed=self.cache.update_categories(title,categories)
                    reparsed=self.cache.reparse(title)
                    if reparsed:run['reparsed']+=1
                    if metadata_changed or reparsed:
                        callback({"kind":"changed","title":title,"url":ORIGIN+"/wiki/"+urllib.parse.quote(title,safe="/")})
                    run["unchanged"]+=1;continue
                try:
                    content=source.page(page["pageid"],cancel)
                    if content is None:
                        if getattr(source,'missing_is_deletion',True):self.cache.mark(title,"missing",page["pageid"])
                        run["errors"]+=1;continue
                    if content['pageid']!=page['pageid'] or content['title']!=title:
                        raise SourceError('来源正文与刚取得的页面标识不一致，已停止本轮更新。')
                    if revision.isdecimal() and (not str(content['revision']).isdecimal() or int(content['revision'])<int(revision)):
                        raise SourceError('来源正文落后于刚取得的修订元数据，等待后续一致结果。')
                    if self.cache.put(content,categories):
                        callback({"kind":"changed","title":title,"url":ORIGIN+"/wiki/"+urllib.parse.quote(title,safe="/")})
                    run["fetched"]+=1
                except SourceError:
                    self.cache.mark(title,"error",page["pageid"]);run["errors"]+=1
                    raise
                callback({"kind":"status","text":f"已更新 {run['fetched']} 页，未变化 {run['unchanged']} 页"})
            omitted=set(inventory)-resolved
            for title in omitted:self.cache.mark(title,"error")
            run["errors"]+=len(omitted);run["metadata_missing"]=sorted(omitted)
            if (not omitted and not run['errors'] and not run['older_skipped'] and inventory and not empty
                    and getattr(source,'authoritative_inventory',True)):
                self.cache.reconcile(canonical);run['scope_reconciled']=True
            run["status"]="success" if not run["errors"] and not run['older_skipped'] and inventory and not empty else "partial"
            return run
        except InterruptedError:
            run["status"]="cancelled";raise
        except Exception as error:
            run["status"]="error";run['error_type']=type(error).__name__
            run["message"]=str(error) if isinstance(error,SourceError) else '来源数据或本地处理异常，已保留缓存并停止本轮同步。'
            if isinstance(error,SourceError):raise
            raise SourceError(run['message']) from None
        finally:
            try:
                if source is not None and hasattr(source,'close'):source.close()
            finally:
                run["finished"]=time.time();self.cache.state("last_run",run);self.lock.release()


def re_task_title(title):
    return any(title.startswith(kind+"/") for kind in ("潮汐任务","伴星任务","纪闻任务","危行任务","活动任务","道引任务","日常任务","异闻任务"))
