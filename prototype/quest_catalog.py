"""Build a progress catalog from inspected task parameters, never release order."""
from __future__ import annotations
import hashlib
import heapq
import re
from urllib.parse import quote

from wiki_projection import INFOBOX_FIELDS,_parts

ORIGIN='https://wuwa.huijiwiki.com'
MAIN='潮汐任务'


def task_fields(raw):
    """Accept one task call only. Nested values are data, not executable code."""
    raw=re.sub(r'<!--.*?-->','',raw,flags=re.S).strip()
    if not raw.startswith('{{') or raw.startswith('{{{'):raise ValueError('任务页不是单个任务模板。')
    stack=[];i=0;end=None
    while i<len(raw):
        if raw.startswith('{{{',i):stack.append('}}}');i+=3
        elif raw.startswith('{{',i):stack.append('}}');i+=2
        elif stack and raw.startswith(stack[-1],i):
            i+=len(stack.pop())
            if not stack:end=i;break
        else:i+=1
        if len(stack)>32:raise ValueError('任务参数嵌套过深。')
    if end!=len(raw):raise ValueError('任务页包含未处理正文或不完整模板。')
    parts=_parts(raw[2:-2])
    if parts[0].strip()!='任务页':raise ValueError('未知任务模板。')
    fields={}
    for part in parts[1:]:
        pair=_parts(part,'=')
        if len(pair)<2:raise ValueError('任务页含未知位置参数。')
        key=pair[0].strip()
        if not key or key in fields:raise ValueError('任务字段为空或重复。')
        fields[key]='='.join(pair[1:]).strip()
    supported={key for aliases in INFOBOX_FIELDS['任务页'] for key in aliases}
    unsupported=[key for key,value in fields.items() if value and key not in supported]
    if unsupported:raise ValueError('任务页有未核实字段：'+','.join(unsupported))
    for prefix,limit in (('前置任务',3),('后续任务',20),('子任务标题',20)):
        count=len(consecutive(fields,prefix,limit))
        skipped=[key for key,value in fields.items() if value and re.fullmatch(re.escape(prefix)+r'\d+',key)
                 and int(key[len(prefix):])>count]
        if skipped:raise ValueError('任务编号存在缺口：'+','.join(skipped))
    return fields


def consecutive(fields,prefix,limit):
    result=[]
    for i in range(1,limit+1):
        value=fields.get(prefix+str(i),'')
        if not value:break
        result.append(value)
    return result


def task_target(raw):
    # This is the exact type:name -> type/name rule in module:Quest.
    kind,sep,name=raw.partition(':')
    if not sep or not kind or not name:return None
    return kind+'/'+name


def build_catalog(pages,candidates,baseline,extra_titles=()):
    """Return a menu catalog and an audit; never import it or unlock materials."""
    by_title={page['title']:page for page in pages}
    entries={q['target_title']:q for q in candidates['candidates']}
    targets=list(entries)
    targets.extend(title for title in extra_titles if title not in entries)
    parsed={};missing=[]
    for title in targets:
        page=by_title.get(title)
        if page is None:missing.append(title);continue
        fields=task_fields(page['text'])
        if fields.get('类型')!=title.split('/')[0] or fields.get('标题')!=title.split('/',1)[1]:
            raise ValueError('任务标题或类型与页面不一致：'+title)
        if hashlib.sha256(page['text'].encode()).hexdigest()!=page['sha256']:
            raise ValueError('来源正文哈希不一致：'+title)
        parsed[title]=(page,fields)
    # Preserve old stable IDs and their verified prologue granularity.
    old_by_title={}
    for old in baseline['quests']:
        title=old.get('source_title')
        if title is None and old['id'] not in ('prologue-1','prologue-2'):
            title=MAIN+'/'+old['label'].split(' · ')[-1]
        if title:old_by_title[title]=old
    prologue=MAIN+'/万象新声'
    if prologue not in parsed:raise ValueError('缺少序幕来源，不能替换现有目录。')
    prologue_fields=parsed[prologue][1]
    if prologue_fields.get('前置任务') or consecutive(prologue_fields,'前置任务',3):
        raise ValueError('序幕新增了前置条件，需要重新核对拆分规则。')
    if consecutive(prologue_fields,'子任务标题',20)[:2]!=['万象新声·上','万象新声·下']:
        raise ValueError('序幕子任务粒度改变，需要重新核对稳定编号。')
    completion={title:(old_by_title[title]['id'] if title in old_by_title else 'huiji-task-'+str(page['pageid']))
                for title,(page,_) in parsed.items()}
    completion[prologue]='prologue-2'
    quests=[];unresolved={};relations=[];issues={}
    for title,(page,fields) in parsed.items():
        listing=entries.get(title,{})
        names=consecutive(fields,'子任务标题',20)
        subtitles=[{'index':i,'title':name,
                    'description_sha256':hashlib.sha256(fields.get('子任务介绍'+str(i),'').encode()).hexdigest()}
                   for i,name in enumerate(names,1)]
        previous=[fields['前置任务']] if fields.get('前置任务') else consecutive(fields,'前置任务',3)
        deps=[];unknown=[]
        for raw in previous:
            target=task_target(raw)
            if target==title:
                unknown.append(target);issues.setdefault(title,[]).append('self_prerequisite')
            elif target in completion:deps.append(completion[target]);relations.append({'from':target,'to':title,'basis':'explicit_prerequisite'})
            else:unknown.append(target or raw)
        chapter=listing.get('chapter_context') or ''
        act=listing.get('act_context') or ''
        label='·'.join(x for x in (chapter,act) if x)
        label=(label or fields['类型'])+' · '+fields['标题']
        old=old_by_title.get(title)
        if old:label=old['label']
        provenance={'url':page['source_url'],'revision':page['revision'],'pageid':page['pageid'],'sha256':page['sha256']}
        q={'id':completion[title],'label':label,'requires':list(dict.fromkeys(deps)),
           'kind':fields['类型'],'chapter':chapter,'act':act,'source_title':title,
           'source':provenance,'aliases':list(dict.fromkeys([fields['标题'],*names])),
           'subtasks':subtitles,'dependency_basis':'explicit_task_parameters',
           'unresolved_requires':unknown,'dependency_issues':issues.get(title,[])}
        if listing:
            q['listing_source']={**candidates['source'],'context':listing.get('preceding_context_wikitext','')}
        if title==prologue:
            old_prologue={item['id']:item for item in baseline['quests']}
            for index,key in enumerate(('prologue-1','prologue-2')):
                quests.append({**q,'id':key,'label':old_prologue[key]['label'],
                               'chapter':'序章','act':'',
                               'chapter_source':{'url':ORIGIN+'/wiki/'+quote('模板:任务信息'),
                                   'revision':'50254','parameter':'章号','value':'0'},
                               'requires':old_prologue[key]['requires'],
                               'dependency_basis':'preserved_baseline_subtask_dependency',
                               'dependency_source':old_prologue[key].get('dependency_source',
                                   {'stable_id':key,'catalog_source_url':baseline.get('source_url','')}),
                               'subtasks':[subtitles[index]],'aliases':[names[index]]})
        else:quests.append(q)
        if unknown:unresolved[title]=unknown
    ids={q['id'] for q in quests}
    if not {q['id'] for q in baseline['quests']}.issubset(ids):
        raise ValueError('新目录缺少已有稳定任务编号。')
    # Validate cycles independently from the importer; failed builds produce no catalog.
    pending={q['id']:set(q['requires']) for q in quests}
    order={q['id']:index for index,q in enumerate(quests)}
    by_id={q['id']:q for q in quests};children={key:set() for key in by_id}
    for key,deps in pending.items():
        if not deps.issubset(ids):raise ValueError('来源任务前置关系含未知编号。')
        for dep in deps:children[dep].add(key)
    ready=[(order[key],key) for key,deps in pending.items() if not deps];heapq.heapify(ready)
    ordered=[]
    while ready:
        _,key=heapq.heappop(ready);ordered.append(by_id[key])
        for child in children[key]:
            pending[child].discard(key)
            if not pending[child]:heapq.heappush(ready,(order[child],child))
    if len(ordered)!=len(quests):raise ValueError('来源任务前置关系成环。')
    quests=ordered
    report={'task_pages':len(parsed),'selectable_tasks':len(quests),
            'main_tasks':sum(q['kind']==MAIN for q in quests),'missing_pages':missing,
            'unresolved_requires':unresolved,'dependency_issues':issues,
            'relations':relations,'published_materials':False}
    catalog={'schema_version':1,'coverage':'已取得任务页及版本页的来源目录；未建页任务另列缺口，不能代表全游戏覆盖。',
             'source_url':ORIGIN+'/wiki/'+quote('版本'),'dependency_policy':'explicit_prerequisites_only',
             'missing_pages':missing,'quests':quests}
    return catalog,report
