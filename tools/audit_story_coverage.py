"""Report source acquisition and published excerpt coverage separately.

Reads only local files and a read-only player DB. Name candidates are never
promoted to approved mappings or whole-task completeness by this report.
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from audit_yakita_quest_mapping import audit
from collect_yakita_story import load_inputs
from story_ingestion_scope import ingestion_kind, load_scope, task_kinds, summarize_scope


def coverage(mapping,visible,materials):
    candidates={}
    metadata={}
    for item in mapping['items']:
        for match in item['matches']:
            if not match['visible']:continue
            sid=match['story_id']
            candidates.setdefault(sid,[]).append(item['catalog_id'])
            metadata[sid]=match
    published={}
    for material in materials:
        sid=material.get('source_story_id')
        if sid and material.get('reviewed') is True:
            published.setdefault(sid,[]).append(material)
    rows=[]
    for entry in visible:
        sid=entry['id'];meta=metadata.get(sid,{})
        excerpts=published.get(sid,[])
        acquired='detail_evidence' in meta
        # The mapping report includes details only under candidates. The caller
        # attaches separately verified events to cover unclassified side tasks.
        rows.append({'story_id':sid,'quest_id':entry['questId'],
            'name':meta.get('effective_name') or entry['name'],'kind':entry.get('kind','未分类'),
            'acquired':acquired,'catalog_candidates':sorted(set(candidates.get(sid,[]))),
            'published_excerpts':len(excerpts),'published_gates':sorted({m['available_after'] for m in excerpts}),
            'whole_task_review_complete':False})
    return rows


def summary_references(material):
    """Yield source IDs and evidence from current and first-generation packs."""
    if material.get("kind") != "summary" or material.get("reviewed") is not True:
        return
    references = material.get("source_evidence")
    if not isinstance(references, list):
        return
    for reference in references:
        if not isinstance(reference, dict):
            continue
        story_id = reference.get("story_id")
        if not isinstance(story_id, str) or not story_id:
            reference_id = reference.get("reviewed_reference_id")
            if not isinstance(reference_id, str):
                continue
            legacy = re.fullmatch(r"yakita-(\d+)-(?:[A-Za-z]+Chapters-)?c(\d+)-d\d+-\d+", reference_id)
            if not legacy:
                continue
            story_id = legacy[1]
            reference = {"chapter_index": int(legacy[2]), **reference}
        yield story_id, reference


def published_summary_links(materials, successes):
    """Count authored summaries with references to the pinned source records."""
    linked = {}
    for material in materials:
        for story_id, reference in summary_references(material):
            event = successes.get(story_id)
            if event and reference.get("detail_sha256") == event["sha256"]:
                linked.setdefault(story_id, set()).add(material["id"])
    return linked


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('manifest','manual-state','catalog','collection','story-db','output'):
        parser.add_argument('--'+key,required=True,type=Path)
    args=parser.parse_args()
    # audit validates all success files against pinned inputs, body hashes,
    # story IDs and quest IDs before any acquisition count is reported.
    mapping=audit(args.manifest,args.manual_state,args.catalog,args.collection)
    visible,fingerprint=load_inputs(args.manifest,args.manual_state)
    manifest_bytes=args.manifest.read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest()!=fingerprint['manifest_sha256']:
        raise ValueError('source manifest changed while preparing the scope report')
    manifest=json.loads(manifest_bytes)
    types=task_kinds(manifest)
    scope,scope_sha256=load_scope()
    visible=[{**s,'kind':types[s['id']]} for s in visible]
    # Use the very same complete event prefix the identity auditor validated;
    # it may grow during this audit, so cut at the matching digest boundary.
    events_raw=(args.collection/'events.jsonl').read_bytes()
    prefix=None;hasher=hashlib.sha256();offset=0
    for line in events_raw.splitlines(keepends=True):
        hasher.update(line);offset+=len(line)
        if hasher.hexdigest()==mapping['event_prefix_sha256']:
            prefix=events_raw[:offset];break
    if prefix is None:raise ValueError('validated event snapshot no longer available')
    successes={}
    for line in prefix.decode('utf-8').splitlines():
        event=json.loads(line)
        if event.get('event')=='success':successes[event['id']]=event
    with closing(sqlite3.connect(args.story_db.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        materials=[json.loads(row[0]) for row in db.execute('SELECT document FROM materials')]
    authored = published_summary_links(materials, successes)
    rows=coverage(mapping,visible,materials)
    for row in rows:
        event=successes.get(row['story_id'])
        row['acquired']=event is not None
        if event:
            row.update(detail_sha256=event['sha256'],empty_body=event['empty_body'],
                       chapter_count=event['chapter_count'],dialogue_count=event['dialogue_count'],
                       option_count=event['option_count'],source_arranged_complete=event['arrangedComplete'])
            evidence=mapping['collected_details'][row['story_id']]
            row['chapter_views']=evidence['chapter_views']
            row['default_chapter_source']=evidence['default_chapter_source']
            row['larger_alternate_view']=any(v.get('valid_structure') and v['chapter_count']>event['chapter_count']
                                              for v in row['chapter_views'].values())
        row['published_summaries']=len(authored.get(row['story_id'], ()))
        row['next_action']=('review_remaining_text' if row['published_excerpts'] or row['published_summaries'] else
                            'verify_mapping_and_review' if row['acquired'] and row['catalog_candidates'] else
                            'map_task_and_review' if row['acquired'] else 'acquire_detail')
        row['ingestion_kind']=ingestion_kind(row['story_id'],row['kind'],scope)
        row['in_current_ingestion_scope']=row['ingestion_kind'] in scope['allowed_task_kinds']
        if not row['in_current_ingestion_scope']:
            row['next_action']='deferred_by_user_scope'
    by_kind={}
    for row in rows:
        counter=by_kind.setdefault(row['kind'],Counter())
        counter['visible_records']+=1
        counter['acquired_records']+=int(row['acquired'])
        counter['records_with_published_excerpts']+=int(row['published_excerpts']>0)
        counter['records_with_published_summaries']+=int(row['published_summaries']>0)
        counter['published_excerpts']+=row['published_excerpts']
    report={'scope':'pinned visible source records, not all game tasks','full_story_complete':False,
        'snapshot_at_utc':datetime.now(timezone.utc).isoformat(),'inputs':fingerprint,
        'event_prefix_sha256':mapping['event_prefix_sha256'],'visible_records':len(rows),
        'acquired_records':sum(r['acquired'] for r in rows),
        'records_with_published_excerpts':sum(r['published_excerpts']>0 for r in rows),
        'published_yakita_excerpts':sum(r['published_excerpts'] for r in rows),
        'published_linked_summaries':len({material_id for ids in authored.values() for material_id in ids}),
        'records_with_larger_alternate_view':sum(r.get('larger_alternate_view',False) for r in rows),
        'player_materials_total':len(materials),'catalog_tasks':mapping['catalog_count'],
        'ingestion_scope_sha256':scope_sha256,'current_phase':summarize_scope(rows,scope),
        'by_kind':by_kind,'records':rows,
        'notes':['One or several excerpts do not prove a whole task was reviewed.',
                 'Authored summaries count distinct local materials with a pinned source link.',
                 'Catalog name candidates are not approved identity or progress mappings.']}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as target:
        json.dump(report,target,ensure_ascii=False,indent=2);target.write('\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('records','inputs','notes')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
