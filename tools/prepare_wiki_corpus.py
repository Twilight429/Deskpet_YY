"""Prepare local wiki exports for inspection, without network or publication."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import threading
from urllib.parse import quote,urlsplit
import xml.etree.ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'prototype'))
from source_export import CheckedReader,wiki_categories
from source_parser import PARSER_VERSION,split_sections
from source_sync import ORIGIN,SourceError,SourceCache


def read_export(path):
    pages=[];namespace=None;valid_site=False
    with Path(path).open('rb') as raw:
        reader=CheckedReader(raw,threading.Event(),512*1024*1024)
        for event,element in ET.iterparse(reader,events=('start','end')):
            if namespace is None:
                if not re.fullmatch(r'\{https?://www\.mediawiki\.org/xml/export-0\.\d+/\}mediawiki',element.tag):
                    raise SourceError('Unsupported MediaWiki export namespace')
                namespace=element.tag.split('}')[0]+'}'
            if event!='end':continue
            local=element.tag.removeprefix(namespace)
            if local=='siteinfo':
                base=element.findtext(namespace+'base','')
                if urlsplit(base).scheme!='https' or urlsplit(base).netloc!=urlsplit(ORIGIN).netloc:
                    raise SourceError('Export is not from the configured wiki')
                valid_site=True
            if local!='page':continue
            if not valid_site:raise SourceError('Missing source site information')
            title=element.findtext(namespace+'title','');pageid=element.findtext(namespace+'id','')
            ns=element.findtext(namespace+'ns','')
            if not title or not pageid.isdecimal() or not ns.isdecimal():raise SourceError('Invalid page identity')
            revisions=element.findall(namespace+'revision')
            if not revisions:raise SourceError('Page has no revision')
            for revision in revisions:
                revid=revision.findtext(namespace+'id','');body=revision.find(namespace+'text')
                if not revid.isdecimal() or body is None or 'deleted' in body.attrib or 'location' in body.attrib or len(body):
                    raise SourceError('Unreadable revision')
                text=body.text or '';sha1=revision.findtext(namespace+'sha1','')
                encoded=text.encode('utf-8')
                if sha1 and int(sha1,36)!=int(hashlib.sha1(encoded).hexdigest(),16):
                    raise SourceError('Revision SHA-1 does not match its text')
                redirect=element.find(namespace+'redirect')
                pages.append({'title':title,'pageid':int(pageid),'namespace':int(ns),'revision':revid,
                    'timestamp':revision.findtext(namespace+'timestamp',''),'text':text,
                    'sha1':sha1,'sha256':hashlib.sha256(encoded).hexdigest(),
                    'redirect':redirect.get('title') if redirect is not None else None,
                    'source_url':ORIGIN+'/wiki/'+quote(title,safe='/'),
                    'categories':wiki_categories(text),'input_file':str(path)})
            element.clear()
    if not valid_site:raise SourceError('Missing source site information')
    return pages,{'file':str(path),'bytes':reader.size,'sha256':reader.sha.hexdigest()}


def prepare(paths,directories=()):
    merged={};inputs=[]
    for path in paths:
        rows,info=read_export(path);inputs.append(info)
        for row in rows:
            previous=merged.get(row['pageid'])
            if previous and previous['revision']==row['revision'] and previous['sha256']!=row['sha256']:
                raise SourceError('Conflicting text for the same page revision')
            if previous is None or int(row['revision'])>int(previous['revision']):merged[row['pageid']]=row
    pages=sorted(merged.values(),key=lambda row:row['title']);by_title={p['title']:p for p in pages}
    if len(by_title)!=len(pages):raise SourceError('Duplicate current page title')
    chunks=[];inventory=[];empty=[]
    for page in pages:
        raw=page['text'];files=re.findall(r'\[\[(?:文件|File|Image)\s*:\s*([^\]|]+)',raw,re.I)
        flags=[]
        if page['redirect']:flags.append('redirect')
        if page['title'].startswith('档案回顾/') and files:flags.append('needs_media_transcription')
        if re.search(r'\{\{\s*(?:Special:PrefixIndex|特殊:前缀索引)/',raw,re.I):flags.append('needs_directory_expansion')
        if '{{' in raw:flags.append('contains_templates')
        if '分类:内测设定' in page['categories']:flags.append('excluded_beta')
        if page['namespace']==0 and not set(flags)&{'redirect','needs_media_transcription','needs_directory_expansion','excluded_beta'}:
            extracted=split_sections(page['pageid'],page['title'],raw)
            if not extracted:empty.append(page['title']);flags.append('no_extracted_text')
            for chunk in extracted:
                chunks.append({**chunk,'source_url':page['source_url'],'source_revision':page['revision'],
                    'source_sha256':page['sha256'],'available_after':None,'eligible_for_model':False})
        inventory.append({key:value for key,value in page.items() if key!='text'}|
                         {'chars':len(raw),'media_files':files,'flags':flags,'reviewed':False,'eligible_for_model':False})
    coverage=[]
    for path in directories:
        directory=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        targets=[p['title'] for p in directory['pages']]
        missing=[title for title in targets if title not in by_title]
        coverage.append({'directory':directory['title'],'targets':len(targets),'present':len(targets)-len(missing),'missing':missing})
    report={'kind':'wiki_corpus_preview_v1','prepared_at_utc':datetime.now(timezone.utc).isoformat(),
        'inputs':inputs,'pages':len(pages),'namespaces':dict(Counter(p['namespace'] for p in pages)),
        'main_pages':sum(p['namespace']==0 for p in pages),'preview_chunks':len(chunks),
        'parser_version':PARSER_VERSION,'parse_warnings':dict(Counter(c['parse_warning'] for c in chunks)),
        'pages_without_extracted_text':empty,
        'image_only_archive_pages':sum('needs_media_transcription' in p['flags'] for p in inventory),
        'missing_redirect_targets':sorted({p['redirect'] for p in pages if p['redirect'] and p['redirect'].split('#')[0] not in by_title}),
        'directory_coverage':coverage,'full_story_complete':False,'reviewed':False,'eligible_for_model':False}
    return pages,inventory,chunks,report


def stage_cache(path,pages,inventory,directories=()):
    """Stage downloaded text locally; this grants no network or model access."""
    cache=SourceCache(path);flags={row['pageid']:set(row['flags']) for row in inventory}
    memberships={}
    for directory in directories:
        data=json.loads(Path(directory).read_text(encoding='utf-8-sig'))
        label=data['title'].removeprefix('分类:')
        for item in data['pages']:memberships.setdefault(item['title'],set()).add(label)
    staged=0;skipped=Counter()
    for page in pages:
        blocked=flags[page['pageid']]&{'redirect','needs_media_transcription','needs_directory_expansion','excluded_beta'}
        if page['namespace']!=0:skipped['non_narrative_namespace']+=1;continue
        if blocked:
            skipped.update(blocked);continue
        categories={name.removeprefix('分类:') for name in page['categories']}
        categories.update(memberships.get(page['title'],set()))
        previous=cache.revision(page['title'])
        known=cache.highest_revision(page['pageid'],page['title'])
        if known and known.isdecimal() and int(known)>int(page['revision']):
            skipped['older_revision']+=1;continue
        if previous==page['revision']:cache.update_categories(page['title'],categories)
        cache.put({'pageid':page['pageid'],'title':page['title'],'revision':page['revision'],
                   'timestamp':page['timestamp'],'wikitext':page['text']},categories)
        staged+=1
    coverage=cache.coverage()
    result={'input_kind':'browser_special_export','staged_pages':staged,'skipped':dict(skipped),
            'parser_version':PARSER_VERSION,'active_chunks':coverage['active_chunks'],
            'pages_without_text':coverage['pages_without_text'],
            'new_content_requires_review':True,'published_by_this_import':False,'network_settings_changed':False}
    cache.state('last_browser_export',result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exports',type=Path,nargs='+');parser.add_argument('--directory',type=Path,action='append',default=[])
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--stage-cache',type=Path,help='另写入本地待审核缓存，不启用网络同步或发布到对话')
    args=parser.parse_args()
    pages,inventory,chunks,report=prepare(args.exports,args.directory)
    args.output.mkdir(parents=True,exist_ok=False)
    for name,rows in (('pages.jsonl',pages),('inventory.jsonl',inventory),('preview-chunks.jsonl',chunks)):
        (args.output/name).write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),encoding='utf-8')
    if args.stage_cache:report['local_staging']=stage_cache(args.stage_cache,pages,inventory,args.directory)
    (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))


if __name__=='__main__':main()
