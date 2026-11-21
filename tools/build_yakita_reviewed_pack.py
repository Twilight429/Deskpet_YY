"""Build a fixed local material pack from explicitly reviewed dialogue ranges.

No network or player DB writes. Approval references immutable raw bodies and
chapter hashes; editable narrative text is never accepted as source evidence.
"""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from transcript_preview import text_of
from transcript_branches import resolve_branch_groups
from retrieval import RULES
from collect_yakita_story import load_inputs, validate, inspect_chapters, ORIGIN
from story_ingestion_scope import ingestion_kind, load_scope, task_kinds


def sha(data):return hashlib.sha256(data).hexdigest()


def chapter_sha(chapter):
    return sha(json.dumps(chapter,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8'))


def reviewed_answer_facets(item):
    facets = item.get('answer_facets', [])
    if (not isinstance(facets, list)
            or any(not isinstance(facet, str) or facet not in RULES['required_facets'] for facet in facets)
            or len(set(facets)) != len(facets)):
        raise ValueError('unknown or duplicate reviewed answer facet')
    return facets


SCENE_CONTEXTS={'present':'当前场景','recording':'录音或记录','simulation':'模拟场景',
                'memory':'回忆场景','hypothesis':'推测或假设','narration':'叙述文本','unknown':'语境未确定',
                'branch':'备选分支'}


def _dialogue_lines(dialogues):
    lines=[]
    for dialogue in dialogues:
        speaker=dialogue.get('speaker') or '未注明说话人'
        lines.append(f'{speaker}：{text_of(dialogue)}')
        for index,option in enumerate(dialogue.get('options',[]),1):
            lines.append(f'玩家选项（备选 {index}，未确认选择）：{text_of(option)}')
    return lines


def render_range(dialogues,scene_context=None,context_note=None):
    lines=['【任务对白摘录】按来源展示排列，不能据此确定流程先后；角色的话保留其立场。']
    if scene_context is not None:
        lines.append('【AI辅助语境标注：'+SCENE_CONTEXTS[scene_context]+'】'+context_note)
    return '\n'.join(lines+_dialogue_lines(dialogues))


def render_branch_groups(chapter,groups,scene_context=None,context_note=None):
    lines=['【分支问答摘录】以下各组是备选回应，不代表玩家选择，也不能把各组拼成一次经历。',
           '仅核对了原文选项指向；组内依来源排列，不据此推断完整分支路线。']
    if scene_context is not None:
        lines.append('【AI辅助语境标注：'+SCENE_CONTEXTS[scene_context]+'】'+context_note)
    dialogues=chapter['dialogues']
    for number,group in enumerate(groups,1):
        lines.append(f'【可选回应 {number}】下列任一备选项可指向此回应：')
        for condition in group['conditions']:
            prompt=dialogues[condition['prompt_dialogue_index']]
            option=prompt['options'][condition['option_index']]
            lines.append(f'原文提问：{prompt.get("speaker") or "未注明说话人"}：{text_of(prompt)}')
            lines.append('玩家备选（未确认选择）：'+text_of(option))
        lines.extend(_dialogue_lines([dialogues[i] for i in group['dialogue_indices']]))
    return '\n'.join(lines)


def build(collection,manifest,manual_state,catalog_path,review_path):
    visible,fingerprint=load_inputs(manifest,manual_state)
    selected={s['id']:s for s in visible}
    scope,scope_sha256=load_scope()
    manifest_bytes=Path(manifest).read_bytes()
    if sha(manifest_bytes)!=fingerprint['manifest_sha256']:
        raise ValueError('source manifest changed while preparing the scope check')
    source_kinds=task_kinds(json.loads(manifest_bytes))
    folder=Path(collection)
    if json.loads((folder/'inputs.json').read_text(encoding='utf-8'))!=fingerprint:
        raise ValueError('collection inputs changed')
    catalog=json.loads(Path(catalog_path).read_text(encoding='utf-8'))
    quests={q['id']:q for q in catalog['quests']}
    raw_review=Path(review_path).read_bytes()
    if len(raw_review)>5*1024*1024:raise ValueError('review file exceeds 5 MiB')
    review=json.loads(raw_review)
    if (not isinstance(review,dict) or review.get('schema_version')!=1
            or review.get('review_method')!='ai_assisted' or not isinstance(review.get('items'),list)):
        raise ValueError('explicit AI-assisted review report required')
    successes={}
    for line in (folder/'events.jsonl').read_text(encoding='utf-8').splitlines():
        e=json.loads(line)
        if e.get('event')=='success':successes[e['id']]=e
    documents={};materials=[];used=set();held=0
    for item in review['items']:
        if not isinstance(item,dict) or item.get('decision') not in ('approve','hold'):
            raise ValueError('invalid review decision')
        for field in ('reason','reviewer','title'):
            if not isinstance(item.get(field),str) or not item[field].strip():raise ValueError('review metadata missing: '+field)
        if item['decision']=='hold':
            held+=1
            continue
        sid=item.get('story_id');gate=item.get('gate');ci=item.get('chapter_index');indices=item.get('dialogue_indices')
        if (not isinstance(sid,str) or sid not in selected or sid not in successes
                or not isinstance(gate,str) or gate not in quests or quests[gate].get('unresolved_requires')
                or type(ci) is not int or ci<0
                or not isinstance(indices,list) or not indices
                or any(type(i) is not int or i<0 for i in indices)
                or any(b!=a+1 for a,b in zip(indices,indices[1:]))):
            raise ValueError('unknown identity, unresolved gate or invalid contiguous range')
        source_kind=ingestion_kind(sid,source_kinds[sid],scope)
        if source_kind not in scope['allowed_task_kinds']:
            raise ValueError('task outside current ingestion scope: '+sid+' ('+source_kind+')')
        required=item.get('required_tasks',[])
        if (not isinstance(required,list) or any(not isinstance(q,str) or q not in quests for q in required)
                or len(set(required))!=len(required)):
            raise ValueError('invalid additional task gates')
        if sid not in documents:
            event=successes[sid]
            with gzip.open(folder/(sid+'.json.gz'),'rb') as source:raw=source.read(32*1024*1024+1)
            if (len(raw)>32*1024*1024 or len(raw)!=event['bytes'] or sha(raw)!=event['sha256']):
                raise ValueError('detail length or hash changed')
            meta=validate(raw,sid,selected[sid]['questId'])
            detail=json.loads(raw)
            documents[sid]=(event,detail,meta)
        event,detail,meta=documents[sid]
        if event['sha256']!=item.get('detail_sha256'):raise ValueError('reviewed detail hash changed')
        explicit_view=item.get('chapter_source')
        view=inspect_chapters(detail,explicit_view) if explicit_view is not None else meta
        chapters=detail[view['chapter_source']]
        if ci>=len(chapters) or chapter_sha(chapters[ci])!=item.get('chapter_sha256'):
            raise ValueError('reviewed chapter hash changed')
        chapter=chapters[ci];dialogues=chapter.get('dialogues',[])
        if indices[-1]>=len(dialogues):raise ValueError('dialogue index outside chapter')
        for i in indices:
            key=(sid,view['chapter_source'],ci,i)
            if key in used:raise ValueError('overlapping approved excerpts')
            used.add(key)
        chosen=[dialogues[i] for i in indices]
        if not any(text_of(d).strip() for d in chosen):raise ValueError('empty dialogue excerpt')
        scene_context=item.get('scene_context')
        context_note=item.get('context_note')
        if scene_context is not None or context_note is not None:
            if (not isinstance(scene_context,str) or scene_context not in SCENE_CONTEXTS
                    or not isinstance(context_note,str) or not context_note.strip() or len(context_note)>300):
                raise ValueError('invalid explicit scene context annotation')
        facets=reviewed_answer_facets(item)
        branch_groups=None
        if 'branch_groups' in item:
            branch_groups=resolve_branch_groups(chapter,indices,item['branch_groups'])
        text=(render_branch_groups(chapter,branch_groups,scene_context,context_note) if branch_groups is not None
              else render_range(chosen,scene_context,context_note))
        if len(text)>2200:raise ValueError('excerpt too long for model context; split at a meaningful boundary')
        for field in ('characters','terms','categories'):
            if (not isinstance(item.get(field),list) or not item[field]
                    or any(not isinstance(v,str) or not v.strip() for v in item[field])):
                raise ValueError('invalid material metadata: '+field)
        if '内测设定' in item['categories']:raise ValueError('excluded category')
        view_suffix='-'+view['chapter_source'] if view['chapter_source']!=meta['chapter_source'] else ''
        material_id=f'yakita-{sid}{view_suffix}-c{ci}-d{indices[0]}-{indices[-1]}'
        materials.append({'id':material_id,'title':item['title'],'section':str(chapter.get('title') or f'章节{ci+1}'),
            'text':text,'source_url':ORIGIN+'/api/story-archive/detail/'+sid,
            'source_revision':'unknown','source_detail_sha256':event['sha256'],'source_chapter_sha256':item['chapter_sha256'],
            'source_story_id':sid,'source_quest_id':selected[sid]['questId'],'source_dialogue_indices':indices,
            'source_task_kind':source_kind,
            'source_version':fingerprint.get('sourceVersion'),'source_collected_at':event['at_utc'],
            'categories':item['categories'],'characters':item['characters'],'terms':item['terms'],
            'quests':[gate,*[q for q in required if q!=gate]],'available_after':gate,'required_tasks':required,
            'event_time':'未单独断定','kind':'source_excerpt','perspective':'reported','reviewed':True,
            'review_method':'ai_assisted','reviewer':item['reviewer'],'review_reason':item['reason'],
            'review_file_sha256':sha(raw_review),'imported_snapshot':True,'quotation_structure':'dialogue_with_possible_branches'})
        if explicit_view is not None:
            materials[-1]['source_chapter_field']=view['chapter_source']
        if scene_context is not None:
            materials[-1].update(scene_context=scene_context,context_note=context_note)
        if branch_groups is not None:
            materials[-1].update(branch_groups=branch_groups,quotation_structure='conditional_dialogue_groups')
        if facets:materials[-1]['answer_facets']=facets
    pack={'schema_version':1,'note':'AI辅助逐段审核的固定对白摘录；不是人工校验、全任务覆盖或自动同步库。',
          'materials':materials}
    report={'mode':'offline_build','approved_excerpts':len(materials),'held':held,'input_fingerprints':fingerprint,
            'ingestion_scope_sha256':scope_sha256,'allowed_task_kinds':scope['allowed_task_kinds'],
            'review_file_sha256':sha(raw_review),'catalog_sha256':sha(Path(catalog_path).read_bytes()),
            'built_at_utc':datetime.now(timezone.utc).isoformat(),'player_database_modified':False}
    return pack,report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('collection','manifest','manual-state','catalog','review','output'):
        parser.add_argument('--'+key,required=True,type=Path)
    args=parser.parse_args()
    pack,report=build(args.collection,args.manifest,args.manual_state,args.catalog,args.review)
    args.output.mkdir(parents=True,exist_ok=False)
    for name,value in [('materials.json',pack),('report.json',report)]:
        (args.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
