"""Rebuild approved loading-screen rows from pinned local wiki revisions."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.parse

from prepare_loading_rows import prepare


def build(cache,catalog,review_path):
    review_raw=Path(review_path).read_bytes()
    if len(review_raw)>5*1024*1024:raise ValueError('review report exceeds 5 MiB')
    review=json.loads(review_raw)
    if (not isinstance(review,dict) or review.get('schema_version')!=1
            or review.get('review_method')!='ai_assisted' or not isinstance(review.get('items'),list)):
        raise ValueError('explicit AI-assisted row review required')
    quests={q['id']:q for q in json.loads(Path(catalog).read_text(encoding='utf-8'))['quests']}
    titles=sorted({item['source_title'] for item in review['items']})
    rows={row['id']:row for row in prepare(cache,titles)}
    items=[];seen=set();held=[]
    for decision in review['items']:
        key=decision.get('id')
        if key in seen or key not in rows:raise ValueError('duplicate or unknown source row')
        seen.add(key);row=rows[key]
        for field in ('source_title','source_revision','page_sha256','row_sha256'):
            if decision.get(field)!=row[field]:raise ValueError('reviewed source changed: '+field)
        for field in ('reason','reviewer'):
            if not isinstance(decision.get(field),str) or not decision[field].strip():raise ValueError('review reason and reviewer required')
        if decision.get('decision')=='hold':held.append(key);continue
        if decision.get('decision')!='approve' or row['parse_state']!='extracted':raise ValueError('unreviewed or ambiguous table row')
        gate=decision.get('gate');required=decision.get('required_tasks',[])
        if (not isinstance(gate,str) or gate not in quests or quests[gate].get('unresolved_requires')
                or not isinstance(required,list) or any(not isinstance(q,str) or q not in quests or quests[q].get('unresolved_requires') for q in required)
                or len(set(required))!=len(required)):
            raise ValueError('invalid task gate')
        note=decision.get('context_note','')
        if not isinstance(note,str) or len(note)>300:raise ValueError('invalid context note')
        text='【加载文案摘录】以下为来源页面收录的文字，保留其传闻、学界观点和表述范围。\n'
        if note:text+='【AI辅助语境标注】'+note+'\n'
        text+=row['text']
        if len(text)>2200:raise ValueError('row too long; requires separate excerpt review')
        for field in ('categories','characters','terms'):
            if not isinstance(decision.get(field),list) or any(not isinstance(v,str) or not v.strip() for v in decision[field]):
                raise ValueError('invalid metadata: '+field)
        if not decision['categories'] or '内测设定' in decision['categories']:raise ValueError('invalid categories')
        kind=decision.get('kind','source_excerpt')
        if kind not in ('source_excerpt','analysis','inference'):raise ValueError('invalid evidence kind')
        items.append({'id':key,'title':row['title'],'section':row['source_title']+' / '+row['title'],'text':text,
            'source_url':'https://wuwa.huijiwiki.com/wiki/'+urllib.parse.quote(row['source_title'],safe='/')+'?oldid='+row['source_revision'],
            'source_revision':row['source_revision'],'source_page_sha256':row['page_sha256'],
            'source_row_sha256':row['row_sha256'],'source_row_index':row['row_index'],'source_title':row['source_title'],
            'categories':decision['categories'],'characters':decision['characters'],'terms':decision['terms'],
            'quests':[gate,*[q for q in required if q!=gate]],'available_after':gate,'required_tasks':required,
            'kind':kind,'perspective':'reported','event_time':'不作为解锁依据',
            'reviewed':True,'review_method':'ai_assisted','reviewer':decision['reviewer'],
            'review_reason':decision['reason'],'context_note':note,
            'review_file_sha256':hashlib.sha256(review_raw).hexdigest(),'imported_snapshot':True})
    return {'schema_version':1,'note':'逐条审核的固定加载文案快照；不开放原页面其他条目。','materials':items}, {
        'approved':len(items),'held':held,'source_cache_modified':False,'player_db_modified':False,
        'review_file_sha256':hashlib.sha256(review_raw).hexdigest()}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('cache','catalog','review','output'):parser.add_argument('--'+key,required=True,type=Path)
    args=parser.parse_args();pack,report=build(args.cache,args.catalog,args.review)
    args.output.mkdir(parents=True,exist_ok=False)
    for name,data in [('materials.json',pack),('report.json',report)]:
        (args.output/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
