"""Prepare review-only transcript nodes from locally collected Yakita details."""
import argparse
import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from collect_yakita_story import load_inputs, validate, inspect_chapters

LIMIT = 128 * 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def prepare(collection, manifest, manual_state, catalog, crosswalk, snapshot_successes=False, chapter_source=None):
    root = Path(collection)
    stories, fingerprint = load_inputs(manifest, manual_state)
    if read_json(root / 'inputs.json') != fingerprint:
        raise ValueError('collection input fingerprints differ')
    visible = {x['id']: x for x in stories}
    successes = {}
    event_bytes=(root / 'events.jsonl').read_bytes()
    if snapshot_successes:
        # An active writer may have appended only part of its last event. Pin
        # the last complete prefix; subsequent events belong to a later snapshot.
        event_bytes=event_bytes[:event_bytes.rfind(b'\n')+1]
    for line in event_bytes.decode('utf-8').splitlines():
        event = json.loads(line)
        if event.get('event') == 'success':
            sid = str(event['id'])
            if sid in successes:
                raise ValueError('duplicate success record: ' + sid)
            successes[sid] = event
    files = {p.name[:-8]: p for p in root.glob('*.json.gz')}
    if set(successes)-set(files) or (not snapshot_successes and set(files)!=set(successes)):
        raise ValueError('gzip files and success records differ')
    not_in_snapshot=len(set(files)-set(successes))
    files={sid:files[sid] for sid in successes}
    if set(files) - set(visible):
        raise ValueError('collected story is not in final visible selection')
    catalog_data = read_json(catalog)
    crosswalk_data = read_json(crosswalk)
    quest_ids = {q['id'] for q in catalog_data['quests']}
    mapping = {}
    for item in crosswalk_data['items']:
        qid = item['quest_id']
        if qid not in quest_ids:
            raise ValueError('crosswalk refers to unknown catalog id')
        for match in item.get('matches', []):
            mapping.setdefault(str(match['story_id']), []).append({
                'quest_id': qid, 'basis': 'crosswalk_name_match',
                'matched_name': match.get('name'), 'catalog_label': item.get('label')})
    # Validate every input before returning any output.
    documents = []
    for sid, file in files.items():
        event = successes[sid]
        if str(event.get('questId', '')) != visible[sid]['questId']:
            raise ValueError('success record quest identity mismatch: ' + sid)
        try:
            with gzip.open(file, 'rb') as f:
                raw = f.read(LIMIT + 1)
            if len(raw) > LIMIT or len(raw) != event['bytes'] or sha(raw) != event['sha256']:
                raise ValueError('raw length or hash mismatch')
            meta = validate(raw, sid, visible[sid]['questId'])
        except (OSError, EOFError, ValueError) as exc:
            raise ValueError('invalid stored detail: ' + sid) from exc
        detail = json.loads(raw)
        if chapter_source is not None:
            default_source=meta['chapter_source']
            meta.update(inspect_chapters(detail,chapter_source))
            if chapter_source!=default_source:
                stats=detail.get('runtimeChapterStats') if chapter_source=='runtimeChapters' else None
                meta['flowOrderRiskCount']=stats.get('flowOrderRiskCount') if isinstance(stats,dict) else None
                meta['arrangedComplete']=None
        chapters = detail[meta['chapter_source']]
        documents.append((sid, raw, event, detail, chapters, meta))
    fragments = []
    for sid, raw, event, detail, chapters, meta in documents:
        matches = mapping.get(sid, [])
        for index, chapter in enumerate(chapters):
            fragments.append({
                'id': 'yakita-' + sid + ('-'+chapter_source if chapter_source else '') + '-' + str(index),
                'story_id': sid, 'quest_id': visible[sid]['questId'],
                'story_name': visible[sid]['name'], 'chapter_index': index,
                'chapter_source': meta['chapter_source'],
                # Retain the original object, including dialogues, options, flow,
                # jump targets and source paths; do not infer a linear branch.
                'chapter_raw': chapter,
                'mapping_candidates': matches,
                'mapping_status': 'ambiguous' if len({m['quest_id'] for m in matches}) > 1 else ('candidate' if matches else 'unmatched'),
                'source_url': event['url'], 'source_revision': 'unknown',
                'source_detail_sha256': sha(raw),
                'chapter_sha256': sha(json.dumps(chapter, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')),
                'source_version': fingerprint.get('sourceVersion'),
                'arrangedComplete': meta['arrangedComplete'],
                'flowOrderRiskCount': meta['flowOrderRiskCount'],
                'reviewed': False, 'eligible_for_model': False,
            })
    report = {'status': 'preview', 'reviewed': False, 'eligible_for_model': False,
              'documents': len(documents), 'fragments': len(fragments),
              'empty_documents': sum(not chapters for _, _, _, _, chapters, _ in documents),
              'input_fingerprints': fingerprint,
              'catalog_sha256': sha(Path(catalog).read_bytes()),
              'crosswalk_sha256': sha(Path(crosswalk).read_bytes()),
              'snapshot_at_utc':datetime.now(timezone.utc).isoformat(),
              'event_prefix_sha256':sha(event_bytes),
              'snapshot_successes':snapshot_successes,
              'files_outside_event_snapshot':not_in_snapshot,
              'visible_selection_count':len(visible),
              'requested_chapter_source':chapter_source,
              'mapping_is_automatic_approval': False}
    return fragments, report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--collection', required=True, type=Path)
    p.add_argument('--manifest', required=True, type=Path)
    p.add_argument('--manual-state', required=True, type=Path)
    p.add_argument('--catalog', required=True, type=Path)
    p.add_argument('--crosswalk', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--snapshot-successes', action='store_true', help='pin complete success events while collection continues')
    p.add_argument('--chapter-source',choices=('displayChapters','chapters','taskChapters','runtimeChapters'),help='explicit alternate view; indices are not interchangeable')
    args = p.parse_args()
    fragments, report = prepare(args.collection, args.manifest, args.manual_state, args.catalog, args.crosswalk, args.snapshot_successes, args.chapter_source)
    args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / 'fragments.jsonl').open('w', encoding='utf-8') as f:
        for item in fragments:
            f.write(json.dumps(item, ensure_ascii=False) + '\n')
    (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
