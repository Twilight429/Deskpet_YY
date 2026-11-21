import copy
import unittest

from transcript_branches import option_target,resolve_branch_groups
from transcript_preview import render_chapter


class TranscriptBranchTests(unittest.TestCase):
    def setUp(self):
        self.flow={'flowListName':'地图问答','flowId':1,'stateId':1}
        self.chapter={'dialogues':[
            {'id':1,'speaker':'秧秧','text':'先看地图还是出发？','talkId':1,'flow':self.flow,
             'options':[{'text':'看地图','targetTalkId':2,'branchOutcome':{'type':'jump-talk','targetTalkId':2}},
                        {'text':'出发','targetTalkId':4,'branchOutcome':{'type':'jump-talk','targetTalkId':4}}]},
            {'id':2,'speaker':'秧秧','text':'先确认方位。','talkId':2,'flow':self.flow},
            {'id':3,'speaker':'秧秧','text':'目的地在北边。','talkId':3,'flow':self.flow},
            {'id':4,'speaker':'秧秧','text':'我们一起走吧。','talkId':4,'flow':self.flow},
            {'id':5,'speaker':'秧秧','text':'留意沿途的信标。','talkId':5,'flow':self.flow}]}
        self.groups=[{'dialogue_indices':[1,2],'conditions':[{'prompt_dialogue_index':0,'option_index':0}]},
                     {'dialogue_indices':[3,4],'conditions':[{'prompt_dialogue_index':0,'option_index':1}]}]

    def test_alternatives_resolve_to_distinct_source_responses(self):
        result=resolve_branch_groups(self.chapter,[1,2,3,4],self.groups)
        self.assertEqual([g['conditions'][0]['target_talk_id'] for g in result],[2,4])
        self.assertEqual([g['conditions'][0]['target_dialogue_index'] for g in result],[1,3])

    def test_wrong_option_or_crossed_alternative_is_rejected(self):
        wrong=copy.deepcopy(self.groups);wrong[0]['conditions'][0]['option_index']=1
        with self.assertRaises(ValueError):resolve_branch_groups(self.chapter,[1,2,3,4],wrong)
        joined=[{'dialogue_indices':[1,2,3,4],'conditions':self.groups[0]['conditions']}]
        with self.assertRaises(ValueError):resolve_branch_groups(self.chapter,[1,2,3,4],joined)

    def test_target_ids_are_scoped_to_flow_and_must_be_unique(self):
        chapter=copy.deepcopy(self.chapter)
        chapter['dialogues'].append({**chapter['dialogues'][1],'flow':{**self.flow,'stateId':2}})
        resolve_branch_groups(chapter,[1,2,3,4],self.groups)
        chapter['dialogues'][-1]['flow']=self.flow
        with self.assertRaises(ValueError):resolve_branch_groups(chapter,[1,2,3,4],self.groups)
        chapter=copy.deepcopy(self.chapter);chapter['dialogues'][1]['flow']={**self.flow,'stateId':2}
        with self.assertRaises(ValueError):resolve_branch_groups(chapter,[1,2,3,4],self.groups)

    def test_nested_choice_and_explicit_skip_cannot_be_read_as_continuation(self):
        for change in ({'options':[{'text':'另选','targetTalkId':4}]},{'jumpToId':4}):
            chapter=copy.deepcopy(self.chapter);chapter['dialogues'][1].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):
                resolve_branch_groups(chapter,[1,2,3,4],self.groups)

    def test_conditional_partition_cannot_omit_duplicate_or_reorder_quotes(self):
        bad=[self.groups[:1],[self.groups[0],self.groups[0],self.groups[1]],list(reversed(self.groups))]
        for groups in bad:
            with self.subTest(groups=groups),self.assertRaises(ValueError):
                resolve_branch_groups(self.chapter,[1,2,3,4],groups)

    def test_boolean_jump_cannot_impersonate_talk_number_one(self):
        chapter=copy.deepcopy(self.chapter)
        chapter['dialogues'][0]['talkId']=10
        chapter['dialogues'][2]['talkId']=1
        chapter['dialogues'][1]['jumpToId']=True
        with self.assertRaises(ValueError):resolve_branch_groups(chapter,[1,2,3,4],self.groups)
        chapter['dialogues'][1]['jumpToId']=1
        resolve_branch_groups(chapter,[1,2,3,4],self.groups)

    def test_zero_target_resolves_only_to_a_unique_source_narration(self):
        chapter=copy.deepcopy(self.chapter)
        chapter['dialogues'][0]['options'][0].update(
            targetTalkId=0,branchOutcome={'type':'jump-talk','targetTalkId':0})
        chapter['dialogues'][1].update(speaker='',text='研究员别过头。',talkId=0)
        result=resolve_branch_groups(chapter,[1,2,3,4],self.groups)
        self.assertEqual(result[0]['conditions'][0]['target_talk_id'],0)
        self.assertIn('跳转目标：0',render_chapter({'chapter_raw':chapter}))
        chapter['dialogues'][1]['talkId']=2
        with self.assertRaises(ValueError):resolve_branch_groups(chapter,[1,2,3,4],self.groups)
        chapter['dialogues'][1]['talkId']=0
        chapter['dialogues'].append(copy.deepcopy(chapter['dialogues'][1]))
        with self.assertRaises(ValueError):resolve_branch_groups(chapter,[1,2,3,4],self.groups)

    def test_zero_continuation_does_not_accept_boolean_or_negative_ids(self):
        chapter=copy.deepcopy(self.chapter)
        chapter['dialogues'][2]['talkId']=0
        chapter['dialogues'][1]['jumpToId']=0
        resolve_branch_groups(chapter,[1,2,3,4],self.groups)
        for value in (False,-1):
            chapter['dialogues'][1]['jumpToId']=value
            with self.subTest(value=value),self.assertRaises(ValueError):
                resolve_branch_groups(chapter,[1,2,3,4],self.groups)
            with self.assertRaises(ValueError):option_target({'targetTalkId':value})

    def test_conflicting_or_missing_jump_information_is_not_guessed(self):
        self.assertEqual(option_target(self.chapter['dialogues'][0]['options'][0]),2)
        for option in ({'targetTalkId':2,'branchOutcome':{'type':'jump-talk','targetTalkId':4}},
                       {'targetTalkId':True}):
            with self.assertRaises(ValueError):option_target(option)
        self.assertIsNone(option_target({'text':'稍后再说'}))
        self.assertIsNone(option_target({'branchOutcome':{'type':'jump-flow'}}))

    def test_preview_exposes_target_talk_id_when_legacy_jump_field_is_empty(self):
        chapter=copy.deepcopy(self.chapter)
        for index,line in enumerate(chapter['dialogues']):line['id']=100+index
        text=render_chapter({'chapter_raw':chapter})
        self.assertIn('跳转目标：2',text);self.assertIn('跳转目标：4',text)
        self.assertIn('[101]',text);self.assertIn('流程内对白编号：2',text)
        self.assertIn('地图问答 / 1/1',text)
        self.assertIn('未确认选择',text)
        chapter['dialogues'][0]['options'][0]['jumpToId']=99
        self.assertIn('跳转字段冲突或无效',render_chapter({'chapter_raw':chapter}))


if __name__=='__main__':unittest.main()
