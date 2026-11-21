"""Preview or collect visible Yakita story details into an isolated audit directory."""
import argparse
import gzip
import hashlib
import json
import math
import os
from http.client import IncompleteRead
from pathlib import Path
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request

ORIGIN = 'https://mc.yakitahome.com'
UA = 'Project-YY-story-collector/1.0 (local research)'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_inputs(manifest_path, manual_path):
    mbytes = Path(manifest_path).read_bytes()
    sbytes = Path(manual_path).read_bytes()
    manifest = json.loads(mbytes)
    manual = json.loads(sbytes)
    overrides = manual.get('manualVisibility', {})
    if not isinstance(overrides, dict):
        raise ValueError('manualVisibility must be an object')
    selected, seen = [], set()
    for kind in manifest['storyTypes']:
        for group in kind.get('groups', []):
            for story in group.get('stories', []):
                sid = str(story['id'])
                if not sid.isdecimal() or sid in seen:
                    raise ValueError('invalid or duplicate story id')
                seen.add(sid)
                quest = str(story.get('questId', ''))
                # JavaScript Boolean semantics for JSON values.
                value = overrides.get(quest) if quest in overrides and quest else (story.get('visibility') or {}).get('hidden', False)
                hidden = value is not None and value is not False and value != 0 and value != ''
                if not hidden:
                    selected.append({'id': sid, 'questId': quest, 'name': story.get('name', '')})
    return selected, {'manifest_sha256': digest(mbytes), 'manual_state_sha256': digest(sbytes),
                      'sourceVersion': manifest.get('sourceVersion')}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ResponseData(bytes):
    """A bounded body with non-sensitive HTTP diagnostics."""
    def __new__(cls, data, info):
        obj = super().__new__(cls, data)
        obj.http_info = info
        return obj


class DataError(ValueError):
    """A corrupt JSON body; distinct from access and identity failures."""


def fetch(url, limit):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    req = Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
    with opener.open(req, timeout=30) as response:
        if response.status != 200:
            raise ValueError('unexpected HTTP status ' + str(response.status))
        if 'application/json' not in response.headers.get('Content-Type', '').lower():
            raise ValueError('unexpected content type or challenge')
        info = {'status': response.status, **{key: response.headers.get(key)
                for key in ('Content-Type', 'Content-Length', 'Content-Encoding')}}
        try:
            data = response.read(limit + 1)
        except IncompleteRead as exc:
            data = exc.partial
            info['read_error'] = 'IncompleteRead'
    if len(data) > limit:
        raise ValueError('response exceeds byte limit')
    return ResponseData(data, info)


def inspect_chapters(detail, source=None):
    """Validate one explicit view without pretending views share indices/order."""
    keys = ('displayChapters', 'chapters', 'taskChapters')
    present = [k for k in keys if k in detail]
    if not present or any(not isinstance(detail[k], list) for k in present):
        raise ValueError('missing or invalid chapter arrays')
    if source is not None and (source not in (*keys,'runtimeChapters') or not isinstance(detail.get(source),list)):
        raise ValueError('unknown or missing explicit chapter view')
    selected = source or next((k for k in keys if detail.get(k)), present[-1])
    chapters = detail[selected]
    dialogues = options = 0
    has_text = False
    def has_content(item):
        localized = item.get('texts')
        return bool(str(item.get('text') or '').strip()) or (
            isinstance(localized, dict) and any(str(v or '').strip() for v in localized.values()))
    for chapter in chapters:
        if not isinstance(chapter, dict) or not isinstance(chapter.get('dialogues', []), list):
            raise ValueError('invalid chapter structure')
        for dialogue in chapter.get('dialogues', []):
            if not isinstance(dialogue, dict) or not isinstance(dialogue.get('options', []), list):
                raise ValueError('invalid dialogue structure')
            if any(not isinstance(option, dict) for option in dialogue.get('options', [])):
                raise ValueError('invalid option structure')
            dialogues += 1
            options += len(dialogue.get('options', []))
            has_text = has_text or has_content(dialogue) or any(has_content(o) for o in dialogue.get('options', []))
    return {'chapter_source':selected,'chapter_count':len(chapters),'dialogue_count':dialogues,
            'option_count':options,'empty_body':not has_text}


def validate(data, story_id, quest_id=None):
    # HTML/challenge responses must never be skipped as ordinary damaged data.
    if data.lstrip().lower().startswith((b'<!doctype', b'<html')):
        raise ValueError('unexpected HTML or challenge response')
    try:
        detail = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError(str(exc)) from exc
    if not isinstance(detail, dict) or str(detail.get('id')) != story_id:
        raise ValueError('detail id mismatch')
    if quest_id and str(detail.get('questId')) != quest_id:
        raise ValueError('detail questId mismatch')
    view=inspect_chapters(detail)
    rv = detail.get('rebuildV2') or {}
    if not isinstance(rv, dict):
        raise ValueError('invalid rebuildV2 structure')
    override = rv.get('manualOverride') or {}
    stats = detail.get('displayChapterStats') or {}
    if not isinstance(override, dict) or not isinstance(stats, dict):
        raise ValueError('invalid review or chapter statistics structure')
    return {'arrangedComplete': override.get('arrangedComplete') is True,
            'versionTag': detail.get('versionTag'), **view,
            'flowOrderRiskCount': stats.get('flowOrderRiskCount'),
            'project_reviewed': False}


def append_event(path, event):
    with path.open('a', encoding='utf-8') as f:
        f.write(json.dumps(event, ensure_ascii=False) + '\n')
        f.flush()
        os.fsync(f.fileno())


def atomic_bytes(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def run(manifest_path, manual_path, output, execute=False, interval=2.0, limit=32*1024*1024,
        fetcher=fetch, sleeper=time.sleep, clock=time.monotonic,
        continue_on_data_errors=False, retry_failed=False):
    if not math.isfinite(interval) or interval < 2 or isinstance(limit, bool) or not isinstance(limit, int) or not 0 < limit <= 128*1024*1024:
        raise ValueError('interval must be finite and >= 2; limit must be an integer from 1 to 128 MiB')
    stories, fingerprint = load_inputs(manifest_path, manual_path)
    if not execute:
        return {'mode': 'preview', 'visible_count': len(stories), 'inputs': fingerprint, 'stories': stories}
    root = Path(output)
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / 'inputs.json'
    if config_path.exists():
        if json.loads(config_path.read_text(encoding='utf-8')) != fingerprint:
            raise ValueError('input fingerprints do not match previous run')
    else:
        if any(root.iterdir()):
            raise ValueError('nonempty output directory without input fingerprints')
        atomic_bytes(config_path, (json.dumps(fingerprint, ensure_ascii=False, indent=2)+'\n').encode())
    events = root / 'events.jsonl'
    def checkpoint(status, count, error=None):
        value = {'kind': 'checkpoint', 'status': status, 'visible_count': len(stories),
                 'completed_count': count, 'failed_count': len(failed),
                 'failed_ids': sorted(failed), 'inputs': fingerprint,
                 'at_utc': datetime.now(timezone.utc).isoformat(), 'error': error}
        atomic_bytes(root / 'progress.json', (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode())
    # Validate durable success records and files before making any request.
    completed, failed = {}, {}
    if events.exists():
        for line in events.read_text(encoding='utf-8').splitlines():
            e = json.loads(line)
            if e.get('event') == 'success':
                completed[e['id']] = e
                failed.pop(e['id'], None)
            elif e.get('event') == 'error':
                failed[e['id']] = e
    visible_ids = {s['id'] for s in stories}
    if (set(completed) | set(failed)) - visible_ids:
        raise ValueError('event record outside visible selection')
    story_lookup = {s['id']: s for s in stories}
    for sid, e in completed.items():
        path = root / (sid + '.json.gz')
        try:
            with gzip.open(path, 'rb') as f: data = f.read(limit + 1)
            if len(data) != e['bytes'] or len(data) > limit or digest(data) != e['sha256']:
                raise ValueError('content hash or size mismatch')
            validate(data, sid, story_lookup[sid]['questId'])
        except (OSError, EOFError, ValueError, json.JSONDecodeError) as exc:
            checkpoint('stopped', len(completed), 'stored detail invalid: ' + sid)
            raise ValueError('stored detail invalid: ' + sid) from exc
    if failed and not retry_failed:
        if not continue_on_data_errors or any(e.get('error_kind') != 'data_error' for e in failed.values()):
            checkpoint('stopped', len(completed), 'previous failures require explicit --retry-failed')
            raise ValueError('previous failures require explicit --retry-failed')
    # Explicit retry permits one new attempt, never an internal retry loop.
    skip_failed = set() if retry_failed else set(failed)
    checkpoint('running', len(completed))
    last_request = None
    # A resumed process cannot know when a previous process last sent a request.
    # Wait before its first request as well, preserving the minimum across restarts.
    if any(story['id'] not in completed for story in stories):
        sleeper(interval)
    for story in stories:
        sid = story['id']
        if sid in completed or sid in skip_failed:
            continue
        if last_request is not None:
            delay = interval - (clock() - last_request)
            if delay > 0: sleeper(delay)
        url = ORIGIN + '/api/story-archive/detail/' + sid
        stamp = datetime.now(timezone.utc).isoformat()
        append_event(events, {'event': 'request', 'id': sid, 'url': url, 'at_utc': stamp})
        last_request = clock()
        data = None
        try:
            data = fetcher(url, limit)
            if len(data) > limit: raise ValueError('response exceeds byte limit')
            info = getattr(data, 'http_info', {})
            length = info.get('Content-Length')
            if info.get('read_error') or (length and length.isdecimal() and int(length) != len(data)):
                raise DataError('incomplete HTTP body')
            metadata = validate(data, sid, story['questId'])
            atomic_bytes(root / (sid + '.json.gz'), gzip.compress(data, mtime=0))
            e = {'event': 'success', 'id': sid, 'questId': story['questId'], 'url': url,
                 'at_utc': datetime.now(timezone.utc).isoformat(), 'bytes': len(data),
                 'sha256': digest(data), **metadata,
                 'sourceVersion': fingerprint['sourceVersion']}
            append_event(events, e)
            completed[sid] = e
            failed.pop(sid, None)
            checkpoint('running', len(completed))
        except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError) as exc:
            e = {'event': 'error', 'id': sid, 'url': url,
                 'at_utc': datetime.now(timezone.utc).isoformat(),
                 'error': str(exc), 'error_kind': 'data_error' if isinstance(exc, DataError) else 'request_or_validation_error'}
            if data is not None:
                quarantine = root / 'quarantine'
                quarantine.mkdir(exist_ok=True)
                number = sum(1 for _ in quarantine.glob(sid + '-*.json.gz')) + 1
                name = sid + '-' + str(number) + '.json.gz'
                atomic_bytes(quarantine / name, gzip.compress(data, mtime=0))
                e.update({'response_file': 'quarantine/' + name, 'bytes': len(data),
                          'sha256': digest(data), 'http': getattr(data, 'http_info', {})})
            append_event(events, e)
            failed[sid] = e
            if isinstance(exc, DataError) and continue_on_data_errors:
                checkpoint('running', len(completed), str(exc))
                continue
            checkpoint('stopped', len(completed), str(exc))
            raise
    status = 'partial' if failed else 'complete'
    checkpoint(status, len(completed))
    return {'mode': 'execute', 'status': status, 'visible_count': len(stories),
            'completed_count': len(completed), 'failed_count': len(failed),
            'failed_ids': sorted(failed), 'inputs': fingerprint}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest', required=True, type=Path)
    p.add_argument('--manual-state', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--execute', action='store_true')
    p.add_argument('--interval', type=float, default=2.0)
    p.add_argument('--max-bytes', type=int, default=32*1024*1024)
    p.add_argument('--preview-list', type=Path, help='write preview selection to a JSON file')
    p.add_argument('--retry-failed', action='store_true', help='explicitly attempt previously failed records once')
    p.add_argument('--continue-on-data-errors', action='store_true', help='quarantine corrupt JSON and continue; access/identity failures still stop')
    args = p.parse_args()
    result = run(args.manifest, args.manual_state, args.output, args.execute,
                 args.interval, args.max_bytes, retry_failed=args.retry_failed,
                 continue_on_data_errors=args.continue_on_data_errors)
    if not args.execute:
        stories = result.pop('stories')
        if args.preview_list:
            args.preview_list.write_text(json.dumps(stories, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
