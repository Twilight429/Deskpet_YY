"""Audit catalog-to-story name candidates offline; never approve a mapping."""
import argparse
import gzip
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from datetime import datetime, timezone
from collect_yakita_story import load_inputs, validate, inspect_chapters

CIRCLED = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳'


def norm(value):
    return unicodedata.normalize('NFC', str(value or '')).strip()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def filehash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(manifest_path, manual_path, catalog_path, collection):
    manifest, manual, catalog = read(manifest_path), read(manual_path), read(catalog_path)
    selected, fingerprints = load_inputs(manifest_path, manual_path)
    visible = {x['id'] for x in selected}
    root = Path(collection)
    if read(root/'inputs.json') != fingerprints:
        raise ValueError('collection fingerprints differ from inputs')
    names = manual.get('manualNames', {})
    records = []
    for typ in manifest['storyTypes']:
        for group in typ.get('groups', []):
            for s in group.get('stories', []):
                sid, qid = str(s['id']), str(s.get('questId',''))
                raw = norm(s.get('name'))
                override = norm(names[qid]) if qid in names else None
                # UI uses manualName only when non-empty.
                effective = override or raw
                records.append({'story_id':sid,'quest_id':qid,'raw_name':raw,
                                'manual_name':override,'effective_name':effective,
                                'kind':s.get('typeDescription'),'visible':sid in visible,
                                'raw_visibility':s.get('visibility'),
                                'manual_visibility_present':qid in manual.get('manualVisibility', {}),
                                'manual_visibility':manual.get('manualVisibility', {}).get(qid),
                                'versionTag':s.get('versionTag'),'source':s.get('source')})
    successes = {}
    event_bytes=(root/'events.jsonl').read_bytes()
    event_bytes=event_bytes[:event_bytes.rfind(b'\n')+1]
    for line in event_bytes.decode('utf-8').splitlines():
        e=json.loads(line)
        if e.get('event')=='success':
            sid=str(e['id'])
            if sid in successes: raise ValueError('duplicate success: '+sid)
            successes[sid]=e
    rec_by_id={r['story_id']:r for r in records}
    for sid,e in successes.items():
        if sid not in visible: raise ValueError('success not visible: '+sid)
        if str(e.get('questId','')) != rec_by_id[sid]['quest_id']: raise ValueError('event quest mismatch')
        try:
            with gzip.open(root/(sid+'.json.gz'),'rb') as f: raw=f.read(128*1024*1024+1)
            if len(raw)!=e['bytes'] or hashlib.sha256(raw).hexdigest()!=e['sha256']:
                raise ValueError('detail hash mismatch')
            default_meta=validate(raw,sid,rec_by_id[sid]['quest_id'])
        except (OSError,EOFError,ValueError) as exc:
            raise ValueError('invalid detail '+sid) from exc
        detail=json.loads(raw); meta=detail.get('taskMeta') or {}
        if not isinstance(meta,dict):raise ValueError('invalid taskMeta')
        views={}
        for view in ('displayChapters','chapters','taskChapters','runtimeChapters'):
            if view not in detail:continue
            try:views[view]={'valid_structure':True,**inspect_chapters(detail,view)}
            except ValueError as exc:views[view]={'valid_structure':False,'error':str(exc)}
        rec_by_id[sid]['detail_evidence']={'detail_sha256':e['sha256'],'url':e['url'],
            'arrangedComplete':e.get('arrangedComplete'), 'taskName':meta.get('taskName'),
            'default_chapter_source':default_meta['chapter_source'],'chapter_views':views,
            'predecessors':meta.get('predecessors'), 'allPredecessors':meta.get('allPredecessors'),
            'successors':meta.get('successors'), 'allSuccessors':meta.get('allSuccessors')}
    findings=[]
    for quest in catalog['quests']:
        aliases=[]
        source_name = quest.get('source_title','').split('/',1)[-1]
        # The two stable prologue IDs represent separate sub-tasks in one page.
        extra = [] if quest['id'] in ('prologue-1', 'prologue-2') else [source_name]
        for alias in [*quest.get('aliases',[]), *extra]:
            alias=norm(alias)
            if alias and alias not in aliases: aliases.append(alias)
        matches=[]
        for r in records:
            evidence=[]
            for which in ('raw_name','manual_name'):
                name=r[which]
                if not name:continue
                for alias in aliases:
                    if name==alias: evidence.append({'field':which,'relation':'exact','alias':alias})
                    elif len(name)>len(alias) and name.startswith(alias) and name[len(alias):] in CIRCLED:
                        evidence.append({'field':which,'relation':'numbered_segment','alias':alias,'suffix':name[len(alias):]})
            if evidence: matches.append({**r,'name_evidence':evidence})
        visible_matches=[x for x in matches if x['visible']]
        exact=[x for x in visible_matches if any(e['relation']=='exact' for e in x['name_evidence'])]
        segments=[x for x in visible_matches if any(e['relation']=='numbered_segment' for e in x['name_evidence'])]
        # Same name and type evidence is still provisional; multiple names and segments
        # require detail comparison and never prove whole-act completeness.
        status='unmatched' if not matches else ('hidden_only' if not visible_matches else
                'ambiguous_multiple' if len(visible_matches)>1 else 'candidate')
        findings.append({'catalog_id':quest['id'],'label':quest['label'],'kind':quest.get('kind'),
                         'aliases':aliases,'status':status,'matches':matches,
                         'multiple_visible_segments':len(segments)>1,
                         'suggested_certain':False,'reviewed':False,'approved':False})
    owners = {}
    for item in findings:
        for match in item['matches']:
            owners.setdefault(match['story_id'], set()).add(item['catalog_id'])
    for item in findings:
        item['cross_catalog_conflicts'] = [
            {'story_id': match['story_id'], 'catalog_ids': sorted(owners[match['story_id']])}
            for match in item['matches'] if len(owners[match['story_id']]) > 1]
    return {'status':'offline_audit','reviewed':False,'approved':False,
            'snapshot_at_utc':datetime.now(timezone.utc).isoformat(),
            'event_prefix_sha256':hashlib.sha256(event_bytes).hexdigest(),
            'inputs':{**fingerprints,'catalog_sha256':filehash(catalog_path)},
            'record_count':len(records),'visible_count':len(visible),
            'catalog_count':len(findings),'detail_count':len(successes),
            'collected_details':{sid:rec_by_id[sid]['detail_evidence'] for sid in successes},
            'summary':{s:sum(x['status']==s for x in findings) for s in ('candidate','ambiguous_multiple','hidden_only','unmatched')},
            'notes':['所有名称匹配均为候选；版本仅为来源属性，不推断解锁。',
                     '多段匹配不证明覆盖整幕，须对照详情节点与前后任务证据。'],
            'items':findings}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for x in ('manifest','manual-state','catalog','collection','output'):p.add_argument('--'+x,required=True,type=Path)
    a=p.parse_args();result=audit(a.manifest,a.manual_state,a.catalog,a.collection)
    with a.output.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('items','collected_details')},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
