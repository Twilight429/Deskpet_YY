import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from collect_yakita_story import load_inputs
from build_yakita_reviewed_pack import build,chapter_sha
from build_story_summary_bundle import alias_detail, alias_references, mapped_scene_rows
from build_story_summary_pack import orphan_scene_references
from story_store import StoryStore
from check_yakita_pack import verify_progress


class ReviewedPackTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.manifest=self.root/'manifest.json';self.manual=self.root/'manual.json'
        self.catalog=self.root/'catalog.json';self.review=self.root/'review.json';self.collection=self.root/'collection'
        self.collection.mkdir()
        self.manifest.write_text(json.dumps({'sourceVersion':'test','storyTypes':[{'typeDescription':'潮汐任务','groups':[{'stories':[
            {'id':1,'questId':101,'name':'测试任务','visibility':{'hidden':False}}]}]}]}),encoding='utf-8')
        self.manual.write_text('{}',encoding='utf-8')
        self.catalog.write_text(json.dumps({'quests':[{'id':'prologue-1','requires':[]},{'id':'prologue-2','requires':['prologue-1']}]}),encoding='utf-8')
        _,finger=load_inputs(self.manifest,self.manual)
        (self.collection/'inputs.json').write_text(json.dumps(finger),encoding='utf-8')
        self.chapter={'title':'信标旁','dialogues':[{'speaker':'秧秧','text':'信标可以保护大家。',
                        'options':[{'text':'继续前行','jumpToId':2}]},{'speaker':'炽霞','text':'一起出发吧。'}]}
        raw=json.dumps({'id':1,'questId':101,'chapters':[self.chapter]}).encode()
        (self.collection/'1.json.gz').write_bytes(gzip.compress(raw))
        self.hash=hashlib.sha256(raw).hexdigest()
        (self.collection/'events.jsonl').write_text(json.dumps({'event':'success','id':'1','questId':'101',
            'bytes':len(raw),'sha256':self.hash,'at_utc':'test'})+'\n',encoding='utf-8')
        self.item={'story_id':'1','detail_sha256':self.hash,'chapter_index':0,'chapter_sha256':chapter_sha(self.chapter),
                   'dialogue_indices':[0,1],'gate':'prologue-1','required_tasks':[], 'title':'秧秧介绍信标',
                   'characters':['秧秧'],'terms':['信标'],'categories':['剧情梗概'],
                   'decision':'approve','reviewer':'isolated test','reason':'read entire excerpt'}
    def tearDown(self):self.temp.cleanup()
    def get(self,items=None):
        self.review.write_text(json.dumps({'schema_version':1,'review_method':'ai_assisted','items':items or [self.item]}),encoding='utf-8')
        return build(self.collection,self.manifest,self.manual,self.catalog,self.review)
    def test_traceability_branch_labels_and_progress(self):
        pack,report=self.get();material=pack['materials'][0]
        self.assertEqual(material['source_revision'],'unknown')
        self.assertEqual(material['source_detail_sha256'],self.hash)
        self.assertIn('玩家选项（备选',material['text']);self.assertIn('未确认选择',material['text'])
        store=StoryStore(self.root/'story.sqlite3');store.import_materials(pack['materials'])
        self.assertFalse(store.eligible())
        store.set_completed('prologue-1')
        self.assertEqual(store.search('秧秧信标')[0]['id'],material['id'])
        context=store.context('秧秧信标')
        self.assertEqual(context['materials'][0]['data_mode'],'fixed_snapshot')
        store.set_completed('');self.assertFalse(store.context('秧秧信标')['materials'])
        self.assertFalse(report['player_database_modified'])
    def test_tampering_and_invalid_ranges(self):
        changes=[{'detail_sha256':'bad'},{'chapter_sha256':'bad'},{'chapter_index':99},
                 {'dialogue_indices':[0,2]},{'dialogue_indices':[True]}, {'dialogue_indices':[0,1,2]},
                 {'gate':'not-a-task'},{'required_tasks':['not-a-task']},{'reason':''}]
        for change in changes:
            with self.subTest(change=change),self.assertRaises(ValueError):self.get([{**self.item,**change}])
        with self.assertRaises(ValueError):self.get([self.item,copy.deepcopy(self.item)])
    def test_source_changed_and_additional_gate(self):
        pack,_=self.get([{**self.item,'required_tasks':['prologue-2']}])
        store=StoryStore(self.root/'story.sqlite3');store.import_materials(pack['materials'])
        store.set_completed('prologue-1');self.assertFalse(store.eligible())
        store.set_completed('prologue-2');self.assertEqual(len(store.eligible()),1)
        (self.collection/'1.json.gz').write_bytes(gzip.compress(b'{}'))
        with self.assertRaises(ValueError):self.get()
    def test_hold_not_published(self):
        pack,report=self.get([{**self.item,'decision':'hold'}])
        self.assertEqual(pack['materials'],[]);self.assertEqual(report['held'],1)

    def change_source_kind(self,kind,per_story=False):
        manifest=json.loads(self.manifest.read_text('utf-8'))
        source_type=manifest['storyTypes'][0]
        target=source_type['groups'][0]['stories'][0] if per_story else source_type
        target['typeDescription']=kind
        self.manifest.write_text(json.dumps(manifest),encoding='utf-8')
        _,fingerprint=load_inputs(self.manifest,self.manual)
        (self.collection/'inputs.json').write_text(json.dumps(fingerprint),encoding='utf-8')

    def test_current_scope_accepts_main_and_companion_with_source_kind(self):
        for kind in ('潮汐任务','同行任务'):
            with self.subTest(kind=kind):
                self.change_source_kind(kind)
                pack,report=self.get()
                self.assertEqual(pack['materials'][0]['source_task_kind'],kind)
                self.assertEqual(len(report['ingestion_scope_sha256']),64)

    def test_current_scope_rejects_deferred_and_unknown_source_kinds(self):
        for kind in ('纪闻任务','探索任务','异闻独奏','活动任务','联动任务',
                     '每日任务','奇谭任务','其他任务','未分类'):
            with self.subTest(kind=kind):
                self.change_source_kind(kind)
                # An allowed progress gate and spoofed review label cannot
                # turn a deferred source task into a main-story excerpt.
                with self.assertRaisesRegex(ValueError,'outside current ingestion scope'):
                    self.get([{**self.item,'source_task_kind':'潮汐任务'}])

    def test_per_story_source_kind_overrides_container_label(self):
        self.change_source_kind('活动任务',per_story=True)
        with self.assertRaisesRegex(ValueError,'outside current ingestion scope'):
            self.get()

    def test_deferred_source_can_remain_held_without_publication(self):
        self.change_source_kind('探索任务')
        pack,report=self.get([{**self.item,'decision':'hold'}])
        self.assertEqual(pack['materials'],[])
        self.assertEqual(report['held'],1)

    def test_conditional_responses_reach_context_without_claiming_player_choice(self):
        flow={'flowListName':'信标问答','flowId':1,'stateId':1}
        chapter={'title':'信标旁','dialogues':[
            {'speaker':'秧秧','text':'想先了解信标的什么？','flow':flow,'talkId':1,
             'options':[{'text':'它如何保护大家？','targetTalkId':2},
                        {'text':'它能对付所有残象吗？','targetTalkId':4}]},
            {'speaker':'秧秧','text':'信标会干扰较弱的残象。','flow':flow,'talkId':2},
            {'speaker':'秧秧','text':'需要保持一定距离。','flow':flow,'talkId':3},
            {'speaker':'秧秧','text':'不能对付所有残象。','flow':flow,'talkId':4},
            {'speaker':'秧秧','text':'强敌仍需要小心。','flow':flow,'talkId':5}]}
        raw=json.dumps({'id':1,'questId':101,'chapters':[chapter]}).encode()
        (self.collection/'1.json.gz').write_bytes(gzip.compress(raw));checksum=hashlib.sha256(raw).hexdigest()
        (self.collection/'events.jsonl').write_text(json.dumps({'event':'success','id':'1','questId':'101',
            'bytes':len(raw),'sha256':checksum,'at_utc':'test'})+'\n',encoding='utf-8')
        groups=[{'dialogue_indices':[1,2],'conditions':[{'prompt_dialogue_index':0,'option_index':0}]},
                {'dialogue_indices':[3,4],'conditions':[{'prompt_dialogue_index':0,'option_index':1}]}]
        item={**self.item,'detail_sha256':checksum,'chapter_sha256':chapter_sha(chapter),
              'dialogue_indices':[1,2,3,4],'branch_groups':groups,'scene_context':'branch',
              'context_note':'这是两个备选问题下的回应，不能认定玩家全部选择。'}
        pack,_=self.get([item]);material=pack['materials'][0]
        self.assertEqual(material['quotation_structure'],'conditional_dialogue_groups')
        self.assertEqual(material['branch_groups'][1]['conditions'][0]['target_talk_id'],4)
        store=StoryStore(self.root/'branches.sqlite3');store.import_materials(pack['materials'])
        self.assertFalse(store.context('秧秧信标')['materials'])
        store.set_completed('prologue-1');text=store.context('秧秧信标')['materials'][0]['text']
        for fragment in ('分支问答摘录','不代表玩家选择','它如何保护大家？','它能对付所有残象吗？',
                         '信标会干扰较弱的残象。','不能对付所有残象。'):
            self.assertIn(fragment,text)
        store.set_completed('');self.assertFalse(store.context('秧秧信标')['materials'])
        wrong=copy.deepcopy(groups);wrong[0]['conditions'][0]['option_index']=1
        with self.assertRaises(ValueError):self.get([{**item,'branch_groups':wrong}])

    def test_future_task_and_independent_task_progress_checks(self):
        pack,_=self.get();base=pack['materials'][0]
        store=StoryStore(self.root/'later.sqlite3')
        companion=next(q for q in store.quests if store.quests[q].get('kind')=='伴星任务')
        docs=[{**base,'id':'late-act','available_after':'chapter1-act6','quests':['chapter1-act6']},
              {**base,'id':'independent','available_after':companion,'quests':[companion]},
              {**base,'id':'joint','available_after':'chapter1-act6','required_tasks':[companion],
               'quests':['chapter1-act6',companion]}]
        store.import_materials(docs)
        counts,all_tasks=verify_progress(store,docs)
        self.assertEqual(counts['chapter1-act6'],1)
        self.assertIn(companion,all_tasks)
        self.assertFalse(store.eligible())

    def test_offline_publication_open_does_not_prune_real_subtitles(self):
        path=self.root/'subtitles.sqlite3'
        store=StoryStore(path)
        store.append_subtitle('old cached subtitle',now=0)
        other=StoryStore(path,prune_subtitles_on_open=False)
        with other.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM subtitles').fetchone()[0],1)

    def test_explicit_alternate_view_is_pinned_and_has_separate_identity(self):
        alternate={'title':'后续章节','dialogues':[{'speaker':'秧秧','text':'已抵达后续调查地点。'}]}
        raw=json.dumps({'id':1,'questId':101,'displayChapters':[self.chapter],'taskChapters':[alternate]}).encode()
        (self.collection/'1.json.gz').write_bytes(gzip.compress(raw))
        self.hash=hashlib.sha256(raw).hexdigest()
        (self.collection/'events.jsonl').write_text(json.dumps({'event':'success','id':'1','questId':'101',
            'bytes':len(raw),'sha256':self.hash,'at_utc':'test'})+'\n',encoding='utf-8')
        item={**self.item,'detail_sha256':self.hash,'chapter_sha256':chapter_sha(alternate),
              'chapter_source':'taskChapters','dialogue_indices':[0]}
        pack,_=self.get([item]);material=pack['materials'][0]
        self.assertIn('-taskChapters-',material['id'])
        self.assertEqual(material['source_chapter_field'],'taskChapters')
        self.assertIn('后续调查地点',material['text'])
        self.assertNotIn('信标可以保护',material['text'])
        with self.assertRaises(ValueError):self.get([{**item,'chapter_source':'displayChapters'}])
        with self.assertRaises(ValueError):self.get([{**item,'chapter_source':'orphanLandingSupplements'}])

    def test_simulation_annotation_reaches_model_context(self):
        pack,_=self.get([{**self.item,'scene_context':'simulation',
                         'context_note':'该对白位于模拟空间，不应视作现实结果。'}])
        store=StoryStore(self.root/'simulation.sqlite3');store.import_materials(pack['materials'])
        store.set_completed('prologue-1')
        excerpt=store.context('秧秧信标')['materials'][0]
        self.assertIn('AI辅助语境标注：模拟场景',excerpt['text'])
        self.assertIn('不应视作现实结果',excerpt['text'])
        for change in ({'scene_context':'unknown'},{'scene_context':'invalid','context_note':'note'}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.get([{**self.item,**change}])

    def test_explicit_leadership_evidence_still_obeys_progress(self):
        chapter={'title':'黑海岸','dialogues':[{'speaker':'守岸人','text':'漂泊者建立了黑海岸。'}]}
        raw=json.dumps({'id':1,'questId':101,'chapters':[chapter]}).encode()
        (self.collection/'1.json.gz').write_bytes(gzip.compress(raw))
        checksum=hashlib.sha256(raw).hexdigest()
        (self.collection/'events.jsonl').write_text(json.dumps({'event':'success','id':'1','questId':'101',
            'bytes':len(raw),'sha256':checksum,'at_utc':'test'})+'\n',encoding='utf-8')
        item={**self.item,'detail_sha256':checksum,'chapter_sha256':chapter_sha(chapter),
              'dialogue_indices':[0],'characters':['守岸人','漂泊者'],'terms':['黑海岸'],'answer_facets':['leadership']}
        pack,_=self.get([item]);store=StoryStore(self.root/'leadership.sqlite3');store.import_materials(pack['materials'])
        self.assertFalse(store.context('黑海岸的创始人是谁')['materials'])
        store.set_completed('prologue-1')
        self.assertEqual(len(store.context('黑海岸的创始人是谁')['materials']),1)
        with self.assertRaises(ValueError):self.get([{**item,'answer_facets':['guessed_fact']}])


class SummaryHandbookEvidenceTests(unittest.TestCase):
    def test_orphan_evidence_requires_reviewed_source_and_unique_local_text(self):
        line = {'textKey': 'SceneLine', 'flowKeys': ['QuestFlow_1'], 'content': '需要核对的任务对白。'}
        group = {'primaryFlowKey': 'QuestFlow_1', 'sampleItems': [line]}
        detail = {'id': 17, 'questId': 21, 'orphanLandingSupplements': {'reviewGroups': [group]}}
        reference = {'url': 'https://example.com/story', 'revision': '2026-11-19',
                     'locator': '结束任务前', 'limit': '仅确认这一场景'}
        selection = {'primary_flow_key': 'QuestFlow_1', 'text_keys': ['SceneLine'],
                     'corroboration': reference}
        result = orphan_scene_references(detail, 'archive-hash', [selection])[0]
        self.assertEqual(result['story_id'], '17')
        self.assertEqual(result['detail_sha256'], 'archive-hash')
        self.assertEqual(result['orphan_text_sha256'], {
            'SceneLine': hashlib.sha256(line['content'].encode('utf-8')).hexdigest(),
        })
        self.assertEqual(result['independent_scene_corroboration'], [reference])
        invalid = [
            [{**selection, 'corroboration': None}],
            [{**selection, 'text_keys': ['AbsentLine']}],
            [{**selection, 'text_keys': ['SceneLine', 'SceneLine']}],
            [{**selection, 'primary_flow_key': 'OtherFlow'}],
        ]
        for selections in invalid:
            with self.subTest(selections=selections), self.assertRaises(ValueError):
                orphan_scene_references(detail, 'archive-hash', selections)

    def test_split_record_needs_the_same_reviewed_parent_lines(self):
        line = {'textKey': 'line_01', 'text': '前往密室。', 'speaker': '辛夷',
                'flow': {'flowListName': 'QuestScene', 'flowId': 1, 'stateId': 2}}
        parent = {'id': 1, 'questId': 101, 'name': '远赴乘霄',
                  'taskChapters': [{'dialogues': [line]}]}
        split = {'id': 2, 'questId': 901, 'sourceQuestId': 101, 'virtualStage': True,
                 'sourceQuestName': '远赴乘霄', 'aliasNameKey': 'Quest_101_QuestAliasName_1',
                 'displayChapters': [{'dialogues': [copy.deepcopy(line)]}]}
        base_refs = [{'chapter_field': 'taskChapters', 'chapter_index': 0, 'body_indices': [0]}]
        review = {'story_id': '1', 'alias_story_id': '2', 'gate': 'main-1', 'task_kind': '潮汐任务'}
        row = {'quest_id': '901', 'in_current_ingestion_scope': True, 'ingestion_kind': '潮汐任务',
               'catalog_candidates': []}

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)

            def save(data):
                raw = json.dumps(data).encode('utf-8')
                digest = hashlib.sha256(raw).hexdigest()
                (folder/'2.json.gz').write_bytes(gzip.compress(raw))
                (folder/'events.jsonl').write_text(json.dumps({'event': 'success', 'id': '2',
                    'bytes': len(raw), 'sha256': digest})+'\n', encoding='utf-8')
                return {'2': {**row, 'detail_sha256': digest}}

            coverage = save(split)
            alias, digest = alias_detail(folder, coverage, review, parent)
            refs = alias_references(alias, digest, parent, base_refs, [(0, 0, 0)])
            self.assertEqual((refs[0]['story_id'], refs[0]['verified_parent_story_id']), ('2', '1'))
            alias['displayChapters'][0]['dialogues'][0]['flow']['stateId'] = 3
            with self.assertRaisesRegex(ValueError, 'does not match reviewed parent evidence'):
                alias_references(alias, digest, parent, base_refs, [(0, 0, 0)])
            with self.assertRaisesRegex(ValueError, 'different parent quest'):
                alias_detail(folder, save({**split, 'sourceQuestId': 700}), review, parent)
            with self.assertRaisesRegex(ValueError, 'Invalid split record'):
                alias_detail(folder, {'2': {**coverage['2'], 'in_current_ingestion_scope': False}}, review, parent)

    def test_requires_quest_owned_path_order_and_exact_completed_line(self):
        body = {'speaker': '证人', 'text': '我看到了记号。', 'textKey': 'test-mark',
                'flow': {'flowListName': 'sample', 'flowId': 1, 'stateId': 2},
                'sourcePath': 'PlotHandBook:101/Data/1/Flow -> sample:/2/TalkItems/3/TidTalk',
                'textSource': 'rebuild_v2_flowstate'}
        ordered = {'rebuildV2Source': 'PlotHandBookOrdered', 'orderConfidence': 'high',
                   'orderEvidence': {'items': [{'type': 'plot-handbook-order', 'strength': 'hard'}]},
                   'dialogues': [body]}
        detail = {'questId': 101, 'taskNodes': [], 'taskChapters': [ordered],
                  'completedPlotChapters': [{'dialogues': [copy.deepcopy(body)]}],
                  'displayChapters': [{'dialogues': [copy.deepcopy(body)]}]}
        items = [{'spans': [[0, 0, 0]]}]
        rows = mapped_scene_rows(detail, 'displayChapters', items, use_plot_handbook=True)
        self.assertEqual(rows[0]['status'], 'handbook_mapped')
        self.assertEqual(rows[0]['handbook_source_path'], body['sourcePath'])
        with self.assertRaisesRegex(ValueError, 'No verified scene evidence'):
            mapped_scene_rows(detail, 'displayChapters', items)
        mutations = [
            ('questId', 102),
            ('taskChapters', [{**ordered, 'orderConfidence': 'low'}]),
            ('completedPlotChapters', [{'dialogues': [{**body, 'speaker': '另一位证人'}]}]),
            ('displayChapters', [{'dialogues': [{**body, 'sourcePath': body['sourcePath'].replace('/3/', '/8/')}]}]),
        ]
        for key, value in mutations:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'No verified scene evidence'):
                mapped_scene_rows({**detail, key: value}, 'displayChapters', items, use_plot_handbook=True)

    def test_phone_scene_requires_quest_node_branch_graph_and_completed_text(self):
        line = {
            'speaker': '【飞讯】秧秧', 'speakerId': 40, 'text': '示例', 'textKey': 'phone-demo',
            'textSource': 'rebuild_v2_flowstate', 'talkIndex': 0, 'talkId': 1,
            'flow': {'flowListName': 'Demo', 'flowId': 2, 'stateId': 3},
            'sourcePath': ('PhoneMsgByQuestNode:/Data/Condition/PhoneMessageId -> '
                           'PhoneMsg/38005/FlowParam -> Demo_2_3:/1/TalkItems/0/TidTalk'),
        }
        title = 'Quest_101_ChildQuestTip_0_3'
        chapter = {'titleKey': title, 'nodeId': 15, 'dialogues': [line], 'flows': [{
            **line['flow'], 'talkBranchGraphs': [{
                'stateKey': 'Demo_2_3', 'showTalkActionIndex': 1, 'talkItems': [{
                    'index': 0, 'talkId': 1, 'textKey': 'phone-demo', 'speakerId': 40,
                }],
            }],
        }]}
        detail = {
            'questId': 101, 'taskNodes': [{'key': '101_15', 'nodeId': 15, 'titleKey': title, 'flows': []}],
            'taskChapters': [chapter], 'displayChapters': [{'dialogues': [copy.deepcopy(line)]}],
            'completedPlotChapters': [{'dialogues': [{key: line[key] for key in ('speaker', 'text', 'textKey', 'flow')}]}],
        }
        items = [{'spans': [[0, 0, 0]]}]
        rows = mapped_scene_rows(detail, 'displayChapters', items, use_quest_phone_messages=True)
        self.assertEqual(rows[0]['status'], 'phone_mapped')
        self.assertEqual(rows[0]['phone_task_node'], '101_15')
        player_detail = copy.deepcopy(detail)
        player_line = player_detail['taskChapters'][0]['dialogues'][0]
        player_line.update(speaker='【飞讯】漂泊者', speakerId=701052)
        graph = player_detail['taskChapters'][0]['flows'][0]['talkBranchGraphs'][0]
        graph['talkItems'][0]['speakerId'] = 701052
        player_detail['displayChapters'][0]['dialogues'][0].update(player_line)
        player_detail['completedPlotChapters'][0]['dialogues'][0]['speaker'] = '【飞讯】???'
        self.assertEqual(mapped_scene_rows(player_detail, 'displayChapters', items,
                                           use_quest_phone_messages=True)[0]['phone_task_node'], '101_15')
        graph['talkItems'][0]['speakerId'] = 40
        with self.assertRaisesRegex(ValueError, 'No verified scene evidence'):
            mapped_scene_rows(player_detail, 'displayChapters', items, use_quest_phone_messages=True)
        with self.assertRaisesRegex(ValueError, 'No verified scene evidence'):
            mapped_scene_rows(detail, 'displayChapters', items)
        for case in ('foreign_node', 'ambiguous_title', 'completed_text', 'graph', 'alternate_path'):
            altered = copy.deepcopy(detail)
            if case == 'foreign_node':
                altered['taskNodes'][0]['key'] = '102_15'
            elif case == 'ambiguous_title':
                altered['taskNodes'].append({'key': '101_16', 'nodeId': 16, 'titleKey': title, 'flows': []})
            elif case == 'completed_text':
                altered['completedPlotChapters'][0]['dialogues'][0]['text'] = '不同正文'
            elif case == 'graph':
                altered['taskChapters'][0]['flows'][0]['talkBranchGraphs'][0]['talkItems'][0]['speakerId'] = 41
            else:
                altered['displayChapters'][0]['dialogues'][0]['sourcePath'] = line['sourcePath'].replace('38005', '38001')
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'No verified scene evidence'):
                mapped_scene_rows(altered, 'displayChapters', items, use_quest_phone_messages=True)

        finish = copy.deepcopy(detail)
        finish_chapter = finish['taskChapters'][0]
        finish_path = line['sourcePath'].replace('Condition/', 'FinishActions/1/Params/InteractType/PhoneRecordActionConfig/')
        finish_chapter['dialogues'][0]['sourcePath'] = finish_path
        scoped = finish['displayChapters'][0]['dialogues'][0]
        scoped.update(sourcePath=finish_path.replace('/Data/', '/Data/Slots/0/Node/Children/4/', 1),
                      manualOverrideLine={'origin': 'preview-detail', 'sourcePath': finish_path})
        row, = mapped_scene_rows(finish, 'displayChapters', items, use_quest_phone_messages=True)
        self.assertEqual(row['phone_task_node'], '101_15')
        self.assertEqual(row['phone_source_path'], scoped['sourcePath'])
        for case in ('missing_completed_text', 'different_override_path', 'different_graph_item'):
            altered = copy.deepcopy(finish)
            chapter = altered['taskChapters'][0]
            if case == 'missing_completed_text':
                altered['completedPlotChapters'][0]['dialogues'] = []
            elif case == 'different_override_path':
                altered['displayChapters'][0]['dialogues'][0]['manualOverrideLine']['sourcePath'] += 'other'
            else:
                chapter['flows'][0]['talkBranchGraphs'][0]['talkItems'][0]['talkId'] = 999
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'No verified scene evidence'):
                mapped_scene_rows(altered, 'displayChapters', items, use_quest_phone_messages=True)

    def test_level_play_scene_requires_an_unambiguous_quest_link_and_matching_completed_text(self):
        flow = {'flowListName': 'trial', 'flowId': 2, 'stateId': 1}
        line = {'speaker': '秧秧', 'speakerId': 40, 'text': '再往前走。', 'textKey': 'trial-1',
                'textSource': 'rebuild_v2_flowstate', 'talkIndex': 0, 'talkId': 1, 'flow': flow,
                'sourcePath': 'LevelPlayNodeData:/Data/EnterActions/2/Params -> trial_2_1:/1/TalkItems/0/TidTalk'}
        title = 'Quest_101_ChildQuestTip_1'
        chapter = {'rebuildV2Source': 'level-play', 'ambiguous': False, 'candidateQuestIds': [101],
                   'levelPlayId': 55, 'nodeId': 5, 'dialogues': [line],
                   'linkSources': ['QuestData.Children', 'QuestNodeData.EnableLevelPlay'],
                   'linkOrders': [{'source': 'QuestData.Children', 'token': 'l_8_55'}],
                   'anchors': [{'source': 'QuestNodeData.EnableLevelPlay', 'nodeId': 7, 'titleKey': title}],
                   'orderEvidence': {'items': [{**flow, 'type': 'flow-state-linear-order',
                                                'strength': 'hard-within-flow'}]}}
        detail = {'questId': 101, 'displayChapters': [{'dialogues': [line]}], 'taskChapters': [chapter],
                  'taskNodes': [{'nodeId': 7, 'key': '101_7', 'titleKey': title, 'flows': []}],
                  'completedPlotChapters': [{'dialogues': [copy.deepcopy(line)]}]}
        items = [{'spans': [(0, 0, 0)]}]
        options = {'use_quest_level_play': True}
        row, = mapped_scene_rows(detail, 'displayChapters', items, **options)
        self.assertEqual(row['status'], 'level_play_mapped')
        self.assertEqual(row['level_play_location'], {'level_play_id': 55, 'node_id': 5, 'quest_nodes': ['101_7']})
        with self.assertRaises(ValueError):
            mapped_scene_rows(detail, 'displayChapters', items)

        for field, value in (('ambiguous', True), ('candidateQuestIds', [101, 102]), ('linkOrders', []),
                             ('anchors', []), ('orderEvidence', {})):
            with self.subTest(field=field), self.assertRaises(ValueError):
                mapped_scene_rows({**detail, 'taskChapters': [{**chapter, field: value}]},
                                  'displayChapters', items, **options)
        with self.assertRaises(ValueError):
            mapped_scene_rows({**detail, 'completedPlotChapters': [{'dialogues': [{**line, 'text': '别往前。'}]}]},
                              'displayChapters', items, **options)

    def test_linear_handbook_rejects_branch_and_mismatched_flow_path(self):
        line = {'speaker':'椿','text':'示例','textKey':'demo','textSource':'rebuild_v2_flowstate',
                'flow':{'flowListName':'Demo','flowId':2,'stateId':3},
                'sourcePath':'PlotHandBook:101/Data/7/Flow -> Demo_2_3:/1/TalkItems/2/TidTalk'}
        chapter = {'rebuildV2Source':'PlotHandBookOrdered','orderConfidence':'high','dialogues':[line],
                   'orderEvidence':{'items':[{'type':'plot-handbook-order','strength':'hard'},
                       {'type':'flow-state-linear-order','strength':'hard-within-flow',**line['flow']}]}}
        detail = {'questId':101,'taskNodes':[],'taskChapters':[chapter],
                  'displayChapters':[chapter],'completedPlotChapters':[]}
        items = [{'spans':[[0,0,0]]}]
        opts = dict(use_plot_handbook=True, use_linear_plot_handbook=True)
        self.assertEqual(mapped_scene_rows(detail,'displayChapters',items,**opts)[0]['status'],'handbook_mapped')
        with self.assertRaisesRegex(ValueError,'No verified scene evidence'):
            mapped_scene_rows(detail,'displayChapters',items,use_plot_handbook=True)
        for candidate in ('branch', 'wrong path'):
            altered=copy.deepcopy(detail)
            if candidate == 'branch':
                altered['taskChapters'][0]['orderEvidence']['items'][1]['type']='flow-branch-graph'
            else:
                altered['taskChapters'][0]['dialogues'][0]['sourcePath']=line['sourcePath'].replace('Demo_2_3','Demo_2_4')
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError,'No verified scene evidence'):
                mapped_scene_rows(altered,'displayChapters',items,**opts)


if __name__=='__main__':unittest.main()
