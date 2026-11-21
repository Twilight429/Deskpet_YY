"""Validate a complete AI-assisted timeline-card audit before local publication.

Dates and reference title matches never approve cards. The report must cover
every current card and record full-text reading and a decision for each one.
No website, LLM, game capture or TTS calls. Without --apply, only validation runs.
"""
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
from source_parser import PARSER_VERSION
from story_store import StoryStore


def timeline_candidates(cache):
    return {row['id']:row for row in cache.list_chunks()
            if '时间线' in json.loads(row['categories']) and re.fullmatch(r'时间线卡片 [0-9]+',row['section'])}


def validate_timeline_review(cache,story,report):
    if not isinstance(report,dict) or report.get('status')!='complete' or report.get('scope')!='all_current_timeline_cards':
        raise ValueError('时间线报告尚未完成，或未声明当前全部卡片范围。')
    results=report.get('results');current=timeline_candidates(cache)
    if not isinstance(results,list) or not current or len(results)>10000:raise ValueError('缺少有效时间线卡片审阅结果。')
    approved=[];held=[];seen=set()
    for item in results:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str) or item['id'] in seen or item['id'] not in current:
            raise ValueError('卡片记录重复或不属于当前时间线。')
        key=item['id'];seen.add(key);row=current[key]
        if item.get('source_revision')!=row['revision'] or item.get('text_sha256')!=hashlib.sha256(row['text'].encode()).hexdigest():
            raise ValueError('时间线修订或正文已变化，请重新审阅。')
        if item.get('review_state')!='reviewed' or any(not isinstance(item.get(k),str) or not item[k].strip() for k in ('reason','reviewer')):
            raise ValueError('每张卡片都必须实际阅读并记录审阅者与理由。')
        if item.get('decision')=='hold':
            held.append({'id':key,'source_revision':row['revision'],'text_sha256':item['text_sha256']});continue
        gate=item.get('gate');required=item.get('required_tasks',[])
        if (item.get('decision')!='approve' or item.get('kind')!='analysis' or not isinstance(gate,str) or gate not in story.quests
                or not isinstance(required,list) or not all(isinstance(q,str) and q in story.quests for q in required)
                or len(required)!=len(set(required))):raise ValueError('批准卡片必须标明考据性质和有效的解锁任务。')
        if any(story.quests[q].get('unresolved_requires') for q in [gate,*required]):raise ValueError('解锁任务前置仍待核实。')
        if (row.get('source_state')!='ready' or row.get('parser_version')!=PARSER_VERSION
                or row['warning'] not in ('projected_templates','needs_progress_review') or '{{' in row['text']):
            raise ValueError('卡片来源或提取结果尚未就绪。')
        approved.append({k:item[k] for k in ('id','gate','source_revision','text_sha256','reason','reviewer','kind')}|
                        {'required_tasks':required})
    if seen!=set(current) or report.get('candidate_count')!=len(current):raise ValueError('审阅范围与当前全部时间线卡片不一致。')
    return approved,held


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('review',type=Path)
    parser.add_argument('--source-cache',type=Path,default=ROOT/'prototype/data/sources/huiji.sqlite3')
    parser.add_argument('--story-db',type=Path,default=ROOT/'prototype/data/story.sqlite3')
    parser.add_argument('--apply',action='store_true');parser.add_argument('--publish',action='store_true')
    parser.add_argument('--export-reviewed',type=Path)
    args=parser.parse_args()
    if args.publish and not args.apply:parser.error('--publish requires --apply')
    if args.export_reviewed and not args.apply:parser.error('--export-reviewed requires --apply')
    if args.review.stat().st_size>5*1024*1024:raise ValueError('报告超过5MB。')
    raw=args.review.read_bytes();cache=SourceCache(args.source_cache);story=StoryStore(args.story_db)
    approved,held=validate_timeline_review(cache,story,json.loads(raw))
    result={'review_type':'AI辅助审核，非人工审核','scope':'all_current_timeline_cards','candidate_count':len(approved)+len(held),
            'approved':len(approved),'held':len(held),'applied':False,'published':False,
            'recorded_at_utc':datetime.now(timezone.utc).isoformat(),'review_file_sha256':hashlib.sha256(raw).hexdigest()}
    if args.apply:
        cache.review_many(approved,story,result['review_file_sha256'],withdrawals=held);result['applied']=True
        if args.publish:result.update(published=True,published_count=story.import_materials(cache.reviewed_materials(),replace_source='huiji'))
        if args.export_reviewed:result['exported_count']=cache.export_reviewed(args.export_reviewed)
        cache.state('last_timeline_review',result)
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':main()
