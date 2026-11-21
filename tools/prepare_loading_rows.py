"""Split inspected loading-screen tables into review-only rows, offline.

Only the 图片/标题/文本 table shape is supported. Unknown layouts are held,
not flattened across future plot entries. Does not change the source cache.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from source_parser import readable
from wiki_projection import TAG


def digest(data):return hashlib.sha256(data).hexdigest()


def cells(line):
    result=[];start=i=0;stack=[]
    while i<len(line):
        tag=TAG.match(line,i)
        if tag:i=tag.end();continue
        if line.startswith('[[',i):stack.append(']]');i+=2;continue
        if line.startswith('{{',i):stack.append('}}');i+=2;continue
        if stack and line.startswith(stack[-1],i):i+=2;stack.pop();continue
        if not stack and line.startswith('||',i):
            result.append(line[start:i]);i+=2;start=i;continue
        i+=1
    result.append(line[start:])
    return result


def strip_attributes(cell):
    match=re.match(r'^\s*((?:(?:rowspan|colspan|style|class|align|valign)\s*=\s*(?:"[^"]*"|\x27[^\x27]*\x27|[^\s|]+)\s*)+)\|\s*(.*)$',cell,re.S)
    return (match[2],match[1]) if match else (cell,'')


def extract(raw):
    if raw.count('{|')!=1 or raw.count('|}')!=1:
        raise ValueError('expected one unnested loading table')
    lines=raw.splitlines();start=next(i for i,l in enumerate(lines) if l.startswith('{|'))
    end=next(i for i,l in enumerate(lines) if l.startswith('|}'))
    if end<=start or not any(re.fullmatch(r'!\s*图片\s*!!\s*标题\s*!!\s*文本\s*',line) for line in lines[start+1:end]):
        raise ValueError('loading table header not recognized')
    groups=[];group=[]
    for line in lines[start+1:end]:
        if line.startswith('|-'):
            if group:groups.append(group)
            group=[]
        else:group.append(line)
    if group:groups.append(group)
    rows=[];span=0
    for group in groups:
        if not group or all(not line.strip() or line.startswith('!') for line in group):continue
        row_raw='\n'.join(group);parts=[]
        for line in group:
            if line.startswith('|'):
                parts.extend(cells(line[1:]))
            elif parts:parts[-1]+='\n'+line
        held=None;attrs=[];values=[]
        for part in parts:
            value,attributes=strip_attributes(part);values.append(value);attrs.append(attributes)
        if any('colspan' in a for a in attrs):held='colspan requires separate review'
        if len(values)==3:
            if span:held='rowspan layout conflict'
            match=re.search(r'rowspan\s*=\s*["\x27]?(\d+)',attrs[0])
            span=int(match[1]) if match else 1
            name,text=values[1:]
        elif len(values)==2 and span>0:name,text=values
        else:
            held=held or 'ambiguous column count'
            name=text=''
        span=max(0,span-1)
        title=readable(name).strip();body=readable(text).strip()
        if not title or not body:held=held or 'missing title or text'
        if '{{' in body or '{{' in title:held=held or 'unknown template'
        rows.append({'row_index':len(rows),'row_raw':row_raw,'row_sha256':digest(row_raw.encode('utf-8')),
                     'title':title,'text':body,'parse_state':'held' if held else 'extracted',
                     'hold_reason':held,'reviewed':False,'eligible_for_model':False})
    return rows


def prepare(cache,titles):
    result=[]
    with closing(sqlite3.connect(Path(cache).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        for title in titles:
            if not title.startswith('加载页面/'):raise ValueError('only loading-screen pages are supported')
            found=db.execute('''SELECT p.pageid,p.revision,r.raw,r.sha256,p.state FROM pages p JOIN revisions r
                ON p.pageid=r.pageid AND p.revision=r.revision WHERE p.title=?''',(title,)).fetchone()
            if not found or found[4]!='ready':raise ValueError('current ready raw page is missing: '+title)
            pageid,revision,raw,expected,_=found
            if digest(raw.encode('utf-8'))!=expected:raise ValueError('raw page fingerprint changed')
            for row in extract(raw):
                result.append({**row,'id':f'loading-{pageid}-r{row["row_index"]}',
                    'source_title':title,'pageid':pageid,'source_revision':revision,'page_sha256':expected})
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,required=True)
    selection=parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--title',action='append')
    selection.add_argument('--all-loading-pages',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();titles=args.title;failures=[];rows=[]
    if args.all_loading_pages:
        with closing(sqlite3.connect(args.cache.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            titles=[row[0] for row in db.execute("SELECT title FROM pages WHERE title LIKE '加载页面/%' AND state='ready' ORDER BY title")]
        for title in titles:
            try:rows.extend(prepare(args.cache,[title]))
            except ValueError as error:failures.append({'title':title,'error':str(error)})
    else:rows=prepare(args.cache,titles)
    args.output.mkdir(parents=True,exist_ok=False)
    with (args.output/'rows.jsonl').open('w',encoding='utf-8') as target:
        for row in rows:target.write(json.dumps(row,ensure_ascii=False)+'\n')
    report={'source_pages':titles,'unsupported_pages':failures,'rows':len(rows),'held':sum(r['parse_state']=='held' for r in rows),
            'reviewed':False,'eligible_for_model':False,'source_cache_modified':False}
    (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
