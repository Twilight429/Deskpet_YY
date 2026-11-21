"""Progress comes from explicit quest relationships, with synthetic sources only."""
import hashlib
import unittest
from quest_catalog import build_catalog,task_fields


def page(number,title,params):
    raw='{{任务页\n|标题='+title+'\n|类型=潮汐任务\n'+params+'\n}}'
    return {'pageid':number,'title':'潮汐任务/'+title,'text':raw,'revision':'7',
            'sha256':hashlib.sha256(raw.encode()).hexdigest(),'source_url':'https://wuwa.huijiwiki.com/wiki/'+title}


class CatalogBuildTests(unittest.TestCase):
    def setUp(self):
        self.base={'quests':[{'id':'prologue-1','label':'序章 · 万象新声·上','requires':[]},
            {'id':'prologue-2','label':'序章 · 万象新声·下','requires':['prologue-1']},
            {'id':'chapter1-act1','label':'第一章·第一幕 · 一','requires':['prologue-2']}]}
        self.pages=[page(1,'万象新声','|子任务标题1=万象新声·上\n|子任务标题2=万象新声·下'),
            page(2,'一','|前置任务=潮汐任务:万象新声\n|子任务标题1=一'),
            page(3,'二','|前置任务=潮汐任务:一\n|子任务标题1=重复标题\n|子任务介绍1=前段\n|子任务标题2=重复标题\n|子任务介绍2=后段'),
            page(4,'分支','|前置任务=潮汐任务:一\n|子任务标题1=分支')]
        self.candidates={'source':{'revision':'9','url':'https://wuwa.huijiwiki.com/wiki/版本'},
            'candidates':[{'target_title':p['title'],'chapter_context':'第一章','act_context':'幕间'} for p in self.pages]}

    def test_explicit_branch_does_not_unlock_other_version_neighbors(self):
        catalog,report=build_catalog(self.pages,self.candidates,self.base)
        by_name={q['source_title']:q for q in catalog['quests']}
        self.assertEqual(by_name['潮汐任务/分支']['requires'],['chapter1-act1'])
        self.assertNotIn(by_name['潮汐任务/二']['id'],by_name['潮汐任务/分支']['requires'])
        self.assertEqual(by_name['潮汐任务/一']['requires'],['prologue-2'])
        self.assertEqual(report['main_tasks'],5)
        self.assertFalse(report['published_materials'])

    def test_subtasks_with_identical_titles_keep_index_and_distinct_descriptions(self):
        catalog,_=build_catalog(self.pages,self.candidates,self.base)
        q=next(q for q in catalog['quests'] if q['source_title']=='潮汐任务/二')
        self.assertEqual([s['index'] for s in q['subtasks']],[1,2])
        self.assertNotEqual(q['subtasks'][0]['description_sha256'],q['subtasks'][1]['description_sha256'])
        self.assertEqual([q['id'] for q in catalog['quests'][:3]],['prologue-1','prologue-2','chapter1-act1'])

    def test_missing_pages_and_unresolved_preconditions_are_recorded_not_invented(self):
        self.pages[-1]=page(4,'分支','|前置任务=潮汐任务:未取得\n|子任务标题1=分支')
        self.candidates['candidates'].append({'target_title':'潮汐任务/无内容'})
        catalog,report=build_catalog(self.pages,self.candidates,self.base)
        q=next(q for q in catalog['quests'] if q['source_title']=='潮汐任务/分支')
        self.assertEqual(q['requires'],[])
        self.assertEqual(q['unresolved_requires'],['潮汐任务/未取得'])
        self.assertEqual(report['missing_pages'],['潮汐任务/无内容'])
        self.assertNotIn('无内容',[q['label'] for q in catalog['quests']])

    def test_changed_source_hash_cycles_and_truncated_prologue_fail(self):
        for change in ('hash','cycle','prologue'):
            pages=list(self.pages)
            if change=='hash':pages[0]={**pages[0],'sha256':'0'*64}
            elif change=='cycle':pages[1]=page(2,'一','|前置任务=潮汐任务:分支')
            else:pages[0]=page(1,'万象新声','|子任务标题1=万象新声·上')
            with self.assertRaises(ValueError):build_catalog(pages,self.candidates,self.base)

    def test_duplicate_or_extra_source_text_is_not_silently_dropped(self):
        for raw in ('{{任务页|标题=一|标题=二}}','{{任务页|标题=一}}额外正文',
                    '{{任务页|标题=一}}{{任务页|标题=二}}'):
            with self.assertRaises(ValueError):task_fields(raw)
        self.assertEqual(task_fields('{{任务页|标题={{ruby|字|注}}|前置任务=}}')['标题'],'{{ruby|字|注}}')
        for raw in ('{{任务页|未知字段=重要内容}}','{{任务页|子任务标题1=一|子任务标题3=三}}'):
            with self.assertRaises(ValueError):task_fields(raw)

    def test_new_prologue_prerequisite_requires_explicit_remapping(self):
        self.pages[0]=page(1,'万象新声','|前置任务=潮汐任务:新条件\n|子任务标题1=万象新声·上\n|子任务标题2=万象新声·下')
        with self.assertRaisesRegex(ValueError,'序幕新增'):build_catalog(self.pages,self.candidates,self.base)

    def test_bridge_page_orders_before_its_dependent_without_changing_earlier_ids(self):
        self.pages[2]=page(3,'二','|前置任务=潮汐任务:衔接')
        self.pages.append(page(5,'衔接','|前置任务=潮汐任务:一'))
        catalog,_=build_catalog(self.pages,self.candidates,self.base,['潮汐任务/衔接'])
        titles=[q['source_title'] for q in catalog['quests']]
        self.assertLess(titles.index('潮汐任务/衔接'),titles.index('潮汐任务/二'))
        self.assertEqual(catalog['quests'][1]['dependency_basis'],'preserved_baseline_subtask_dependency')

    def test_self_prerequisite_is_a_source_issue_not_an_automatic_gate(self):
        self.pages[-1]=page(4,'分支','|前置任务=潮汐任务:分支')
        catalog,report=build_catalog(self.pages,self.candidates,self.base)
        q=next(q for q in catalog['quests'] if q['source_title']=='潮汐任务/分支')
        self.assertEqual(q['requires'],[])
        self.assertEqual(q['unresolved_requires'],['潮汐任务/分支'])
        self.assertEqual(report['dependency_issues'],{'潮汐任务/分支':['self_prerequisite']})


if __name__=='__main__':unittest.main()
