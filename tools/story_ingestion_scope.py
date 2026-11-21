"""User-selected task scope for fixed transcript publication and reporting."""
import hashlib
import json
from pathlib import Path

SCOPE_PATH = Path(__file__).resolve().parents[1] / 'prototype/story_resources/story_ingestion_scope.json'


def load_scope():
    raw = SCOPE_PATH.read_bytes()
    policy = json.loads(raw)
    if not isinstance(policy, dict) or policy.get('schema_version') != 1:
        raise ValueError('invalid story ingestion scope')
    for field in ('allowed_task_kinds', 'deferred_task_kinds'):
        values = policy.get(field)
        if (not isinstance(values, list) or not values
                or any(not isinstance(v, str) or not v.strip() for v in values)
                or len(set(values)) != len(values)):
            raise ValueError('invalid story ingestion scope: ' + field)
    if set(policy['allowed_task_kinds']) & set(policy['deferred_task_kinds']):
        raise ValueError('overlapping allowed and deferred story kinds')
    overrides = policy.get('source_kind_overrides', {})
    if (not isinstance(overrides, dict)
            or any(not story_id.isdecimal() or kind not in policy['deferred_task_kinds']
                   for story_id, kind in overrides.items())):
        raise ValueError('story kind overrides must identify deferred source records')
    return policy, hashlib.sha256(raw).hexdigest()


def task_kinds(manifest):
    # Source labels are taken from the fingerprinted manifest, not editable
    # review metadata or a task's title/progress gate.
    return {str(story['id']): story.get('typeDescription') or kind.get('typeDescription') or '未分类'
            for kind in manifest['storyTypes'] for group in kind.get('groups', [])
            for story in group.get('stories', [])}


def ingestion_kind(story_id, source_kind, policy):
    return policy.get('source_kind_overrides', {}).get(story_id, source_kind)


def summarize_scope(rows, policy):
    allowed = set(policy['allowed_task_kinds'])
    included, deferred = [], []
    for row in rows:
        kind = ingestion_kind(row.get('story_id'), row['kind'], policy)
        (included if kind in allowed else deferred).append((row, kind))
    reached_by_excerpts = sum(row['published_excerpts'] > 0 for row, _ in included)
    published = [(row, kind) for row, kind in included
                 if row['published_excerpts'] or row.get('published_summaries', 0)]
    records_by_kind = {kind: sum(effective_kind == kind for _, effective_kind in included)
                       for kind in policy['allowed_task_kinds']}
    published_by_kind = {kind: sum(effective_kind == kind for _, effective_kind in published)
                         for kind in policy['allowed_task_kinds']}
    return {
        'allowed_task_kinds': policy['allowed_task_kinds'],
        'deferred_task_kinds': policy['deferred_task_kinds'],
        'records_in_scope_by_kind': records_by_kind,
        'records_in_scope': len(included),
        'acquired_records_in_scope': sum(row['acquired'] for row, _ in included),
        'records_with_published_excerpts': reached_by_excerpts,
        'records_without_published_excerpts': len(included) - reached_by_excerpts,
        'records_with_published_material': len(published),
        'records_without_published_material': len(included) - len(published),
        'records_with_published_material_by_kind': published_by_kind,
        'records_without_published_material_by_kind': {
            kind: total - published_by_kind[kind] for kind, total in records_by_kind.items()
        },
        'records_with_published_summaries': sum(bool(row.get('published_summaries', 0)) for row, _ in included),
        'published_excerpts_in_scope': sum(row['published_excerpts'] for row, _ in included),
        'deferred_records': len(deferred),
        'existing_excerpts_in_deferred_records': sum(row['published_excerpts'] for row, _ in deferred),
        'records_with_corrected_kind': sum(kind != row['kind'] for row, kind in included + deferred),
        'record_reach_rate': len(published) / len(included) if included else None,
        'excerpt_record_reach_rate': reached_by_excerpts / len(included) if included else None,
        'record_reach_is_completion_rate': False,
        'scope_complete': False,
    }
