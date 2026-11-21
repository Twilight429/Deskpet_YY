"""Audit browser-visible story captures locally; never fetch or publish text."""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit


def source_url(value):
    if not isinstance(value,str):raise ValueError('missing URL')
    url=urlsplit(value)
    if url.scheme!='https' or url.netloc!='wuwa.huijiwiki.com' or not url.path.startswith('/wiki/') or url.query or url.fragment:
        raise ValueError('unexpected source URL')
    return unquote(url.path[len('/wiki/'):]).replace('_',' ')


def fingerprint(text):
    raw=text.encode('utf-16-le');value=2166136261
    for offset in range(0,len(raw),2):
        value=((value^(raw[offset]+256*raw[offset+1]))*16777619)&0xffffffff
    return len(raw)//2,f'{value:08x}'


def audit(folder):
    expected=set();captured={};directories=set();errors=[];unchecked=[];records=[]
    for path in sorted(Path(folder).glob('*.json')):
        if path.name in ('audit.json','collection-index.json'):continue
        try:
            data=json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(data,dict):raise ValueError('record must be an object')
            if data.get('kind')=='collection_index':continue
            identity=source_url(data.get('url'))
            if data.get('kind')=='directory':
                pages=data.get('pages')
                if not isinstance(pages,list):raise ValueError('directory has no pages list')
                targets=[source_url(item.get('url')) for item in pages]
                if len(set(targets))!=len(targets):raise ValueError('duplicate directory entries')
                if data.get('listed_count',len(targets))!=len(targets):raise ValueError('directory count mismatch')
                expected.update(targets);directories.add(identity);continue
            if data.get('source_kind')!='browser_visible_text':raise ValueError('unexpected source kind')
            if data.get('reviewed') is not False or data.get('eligible_for_model') is not False:
                raise ValueError('capture must remain unreviewed and unpublished')
            if data.get('title','').replace('_',' ')!=identity:raise ValueError('title does not match URL')
            stamp=datetime.fromisoformat(data.get('collected_at_utc','').replace('Z','+00:00'))
            if stamp.tzinfo is None:raise ValueError('capture time has no timezone')
            text=data.get('text')
            if not isinstance(text,str) or len(text.strip())<20:raise ValueError('no substantive text')
            if identity in captured:raise ValueError('duplicate page capture')
            length,digest=fingerprint(text)
            if 'source_text_fnv1a32' not in data or 'source_text_utf16_length' not in data:
                unchecked.append(path.name)
            elif (data['source_text_utf16_length'],data['source_text_fnv1a32'])!=(length,digest):
                raise ValueError('saved text differs from browser fingerprint')
            captured[identity]=path.name
            records.append({'file':path.name,'title':identity,'chars':len(text),
                'sha256':hashlib.sha256(text.encode('utf-8')).hexdigest()})
        except (ValueError,TypeError,KeyError,AttributeError,OSError) as error:
            errors.append({'file':path.name,'error':str(error)})
    missing=sorted(expected-set(captured)-directories)
    return {'kind':'browser_capture_audit','directory_targets':len(expected),
            'captured_text_pages':len(captured),'verified_text_pages':len(captured)-len(unchecked),
            'captured_directory_pages':len(directories),'missing_targets':missing,
            'unchecked_fingerprints':unchecked,'errors':errors,'records':records,
            'inventory_accounted_for':bool(expected) and not missing and not errors and not unchecked,
            'full_story_complete':False,'eligible_for_model':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args();result=audit(args.folder)
    rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:args.output.write_text(rendered,encoding='utf-8')
    print(json.dumps({key:value for key,value in result.items() if key not in ('records','missing_targets')},ensure_ascii=True))
    return 1 if result['errors'] else 0


if __name__=='__main__':raise SystemExit(main())
