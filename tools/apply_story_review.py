"""Validate completed AI-assisted review against current sources before local import.

No website, LLM or TTS requests. Default mode only reports. --apply marks the
source cache reviewed; --publish additionally updates local player materials.
Neither option changes player progress or treats AI review as human review.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from source_sync import SourceCache
from story_store import StoryStore


def heading_candidates(cache,story):
    def normalized(value):return re.sub(r'[^\w\u3400-\u9fff]','',value)
    rows={}
    for row in cache.list_chunks():
        if not row['title'].endswith('/经历'):continue
        path=normalized(row['section'])
        matches=[q for q in story.quests.values() if any(normalized(alias) and normalized(alias) in path
                                                       for alias in q.get('aliases',[]))]
        if len(matches)==1:rows[row['id']]=(row,matches[0]['id'])
    return rows


def validate_review(cache,story,review):
    if not isinstance(review,dict) or review.get('status')!='complete':
        raise ValueError('审阅报告尚未完成，不能导入中间结果。')
    results=review.get('results')
    if not isinstance(results,list) or len(results)>10000:raise ValueError('审阅结果格式或大小异常。')
    current=heading_candidates(cache,story);seen=set();approved=[];held=[]
    for item in results:
        if not isinstance(item,dict):raise ValueError('审阅结果项必须是对象。')
        key=item.get('id')
        if not isinstance(key,str) or key in seen or key not in current:raise ValueError('审阅记录重复或不属于当前候选。')
        seen.add(key);row,gate=current[key]
        if (item.get('source_revision')!=row['revision'] or item.get('text_sha256')!=hashlib.sha256(row['text'].encode()).hexdigest()
                or item.get('suggested_gate_id')!=gate):raise ValueError('候选修订、正文或任务映射发生变化，请重新审阅。')
        if (not isinstance(item.get('reason'),str) or not item['reason'].strip()
                or not isinstance(item.get('reviewer'),str) or not item['reviewer'].strip()):
            raise ValueError('每项决定必须记录理由与审阅者。')
        if item.get('decision')=='approve':
            if row.get('source_state')!='ready':raise ValueError('来源已经确认有更新或仍待核验，不能批准旧正文。')
            if item.get('review_state')!='reviewed':raise ValueError('未经正文审阅不能批准。')
            if row['warning'] not in ('projected_templates','needs_progress_review') or '{{' in row['text']:
                raise ValueError('含未知模板或未解析脚注的片段不能批量批准。')
            if story.quests[gate].get('unresolved_requires'):raise ValueError('存在前置问题的任务需要另行核对。')
            approved.append({'id':key,'gate':gate,'source_revision':row['revision'],'text_sha256':item['text_sha256'],
                             'reviewer':item['reviewer'],'reason':item['reason']})
        elif item.get('decision')=='hold' and item.get('review_state') in ('reviewed','policy_hold'):
            if item['review_state']=='policy_hold' and row['warning']!='contains_templates':
                raise ValueError('策略暂缓仅适用于明确的未展开模板；其余候选仍需阅读。')
            held.append(key)
        else:raise ValueError('存在未审阅或无效决定，不能导入。')
    if seen!=set(current) or review.get('candidate_count')!=len(current):raise ValueError('审阅范围与当前完整候选集不一致。')
    return approved,held


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('review',type=Path)
    parser.add_argument('--source-cache',type=Path,default=ROOT/'prototype/data/sources/huiji.sqlite3')
    parser.add_argument('--story-db',type=Path,default=ROOT/'prototype/data/story.sqlite3')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    if args.publish and not args.apply:parser.error('--publish requires --apply')
    if args.review.stat().st_size>5*1024*1024:raise ValueError('审阅报告超过5MB。')
    cache=SourceCache(args.source_cache);story=StoryStore(args.story_db)
    raw=args.review.read_bytes();review=json.loads(raw)
    approved,held=validate_review(cache,story,review)
    result={'review_type':'AI辅助审核，非人工审核','candidate_count':len(approved)+len(held),
            'approved':len(approved),'held':len(held),'applied':False,'published':False,
            'recorded_at_utc':datetime.now(timezone.utc).isoformat(),
            'review_file_sha256':hashlib.sha256(raw).hexdigest()}
    if args.apply:
        cache.review_many(approved,story,result['review_file_sha256']);result['applied']=True
        if args.publish:
            result['published_count']=story.import_materials(cache.reviewed_materials(),replace_source='huiji')
            result['published']=True
        cache.state('last_assisted_review',result)
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':main()
