"""Regression checks for evidence routing, aliases and unsupported questions."""
from pathlib import Path
import tempfile
import unittest

from plain_dialogue import ChatSession, prepare
from story_store import StoryStore
from retrieval import plan, topic_supported

ROOT = Path(__file__).resolve().parent


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="routing-check-",dir=ROOT)
        self.store=StoryStore(Path(self.tmp.name)/"s.db")
        self.store.import_pack(ROOT/"story_resources"/"pilots"/"rewinding_raindrops.json")
        self.store.set_completed("chapter1-act5")

    def tearDown(self):
        self.tmp.cleanup()

    def test_single_character_person_is_an_explicit_referent(self):
        result=self.store.retrieve("椿这样跟着我，让我很不舒服")
        self.assertEqual(result["mode"],"evidence")
        self.assertIn("rain-chun",[m["id"] for m in result["materials"]])

    def test_character_name_inside_an_ordinary_word_does_not_exclude_evidence(self):
        original = next(item for item in self.store.all_materials() if item['id'] == 'rain-chun')
        jue = {**original, 'id': 'jue-time-barrier', 'title': '岁主角用时间差保护乘霄山',
               'text': '漂泊者推测角用时间差阻止残象进入乘霄山。', 'characters': ['角', '漂泊者'],
               'terms': ['时间差']}
        self.store.import_materials([jue])
        for question, expected in (
            ('椿在报出名字前，自称在黑海岸担任什么角色？', 'rain-chun'),
            ('角用什么时间差阻止残象进入乘霄山？', 'jue-time-barrier'),
        ):
            with self.subTest(question=question):
                result = self.store.retrieve(question)
                self.assertIn(expected, [item['id'] for item in result['materials']])

    def test_unsupported_field_not_answered_by_generic_topic_hit(self):
        result=self.store.retrieve("黑海岸的真正领导者是谁？")
        self.assertEqual(result["mode"],"no_evidence")
        self.assertEqual(result["materials"],[])

    def test_leadership_facet_only_for_identity_queries(self):
        for question in ("黑海岸的首领到底是谁？", "谁是黑海岸过去的首领？", "谁建立了黑海岸？"):
            self.assertIn("leadership", plan(question, [])["facets"], question)
        result = plan("椿怎么看待黑海岸首领离开？", [])
        self.assertNotIn("leadership", result["facets"])

    def test_person_only_hit_does_not_support_a_different_concrete_topic(self):
        irrelevant={'text':'长离指引漂泊者入山，与今汐完成时序交接。'}
        relevant={'text':'长离与玄渺真人留下的棋局有关。'}
        self.assertFalse(topic_supported('长离和玄渺真人的棋局',irrelevant,{'长离'}))
        self.assertTrue(topic_supported('长离和玄渺真人的棋局',relevant,{'长离'}))
        self.assertTrue(topic_supported('长离是怎样的人？',irrelevant,{'长离'}))
        self.assertTrue(topic_supported('我很心疼长离',irrelevant,{'长离'}))

    def test_generic_actions_do_not_become_exclusive_event_gates(self):
        tower={'text':'夜归请踏白调查两座失联侦查塔。','quests':['chapter1-act2']}
        invitation={'text':'漂泊者选择结伴，秧秧介绍出谷道路。','quests':['prologue-1']}
        topics={'检查':{'chapter1-act1'},'同意':{'prologue-2'},'黑花':{'chapter1-act5'}}
        self.assertTrue(topic_supported('夜归为什么请踏白帮忙检查侦查塔？',tower,set(),topics))
        self.assertTrue(topic_supported('漂泊者同意同行后，同伴怎么介绍出谷道路？',invitation,set(),topics))
        self.assertFalse(topic_supported('夜归检查侦查塔时发现黑花了吗？',tower,set(),topics))
        beacon={'text':'信标附近有防护作用。','quests':['prologue-1']}
        later_topics={'保护':{'chapter1-act4'},'黑花':{'chapter1-act5'}}
        self.assertTrue(topic_supported('信标附近能提供什么保护？',beacon,set(),later_topics))
        self.assertFalse(topic_supported('信标能防止黑花带来的危险吗？',beacon,set(),later_topics))
        support = {'text': '莫特斐恢复通讯后，以凿空为被困队伍提供支援。'}
        scoped = {'联络', '前线', '凿空', '黑花'}
        self.assertTrue(topic_supported('莫特斐怎么用凿空支援前线并保持联络？', support, set(), scoped))
        self.assertFalse(topic_supported('莫特斐用凿空支援前线时发现黑花了吗？', support, set(), scoped))
        prophecy = {'text': '今汐听闻可能与角交战，但打算先救角，再当面问清预言。'}
        self.assertTrue(topic_supported('今汐听说自己必有一战后，为什么要向角求证预言？',
                                        prophecy, {'今汐'}, {'战后', '预言'}))

    def test_unrelated_emotion_not_assigned_to_previous_subtitles(self):
        self.store.append_subtitle("秋水提出以回收信标交换情报")
        result=self.store.retrieve("我今天很难过")
        self.assertEqual(result["mode"],"empathy")
        self.assertEqual(result["materials"],[])

    def test_generic_danger_does_not_exclude_a_later_safety_claim(self):
        claim={'text':'来访者声称同伴很安全，所述尚未核实。','quests':['chapter1-act3']}
        topics={'危险':{'prologue-1'},'黑花':{'chapter1-act5'}}
        self.assertTrue(topic_supported('安全就能证明没有遇到危险吗？',claim,set(),topics))
        self.assertFalse(topic_supported('安全就能证明没有遇到黑花带来的危险吗？',claim,set(),topics))

    def test_shared_task_does_not_support_an_unrelated_concrete_topic(self):
        box={'text':'秧秧与炽霞讨论机关盒的信息需要保密。','quests':['chapter1-act4']}
        flower={'text':'秧秧注意到黑花作为组织信物的用途。','quests':['chapter1-act4']}
        topics={'黑花':{'chapter1-act4','chapter1-act5'}}
        question='秧秧说黑花有什么用途？'
        self.assertFalse(topic_supported(question,box,{'秧秧','炽霞'},topics))
        self.assertTrue(topic_supported(question,flower,{'秧秧','炽霞'},topics))

    def test_generic_context_labels_do_not_require_literal_wording(self):
        evidence={'text':'散华从相同频率辨认出来客。','quests':['chapter1-act1']}
        topics={'客人':{'chapter1-act1'},'线索':{'chapter1-act4'},
                '漂泊者':{'chapter1-act4'},'黑花':{'chapter1-act5'}}
        self.assertTrue(topic_supported('漂泊者靠什么线索认出那位客人？',evidence,set(),topics))
        self.assertFalse(topic_supported('漂泊者靠黑花线索认出那位客人？',evidence,set(),topics))

    def test_comparison_can_use_one_choice_without_waiving_other_topics(self):
        evidence={'text':'夜会提示的时间为丑时。','terms':['日晷'],'quests':['chapter1-act4']}
        topics={'未时':{'chapter1-act4'},'丑时':{'chapter1-act4'},
                '日晷':{'chapter1-act4'},'黑花':{'chapter1-act4'}}
        for question in ('夜会日晷指向未时还是丑时？','夜会日晷指向未时，还是丑时？'):
            self.assertTrue(topic_supported(question,evidence,set(),topics))
        self.assertFalse(topic_supported('夜会日晷指向未时？',evidence,set(),topics))
        self.assertFalse(topic_supported('夜会日晷指向未时还是黑花？',evidence,set(),topics))
        self.assertFalse(topic_supported('夜会日晷指向未时还是丑时，能引出黑花吗？',evidence,set(),topics))

    def test_compound_topic_does_not_create_an_unrelated_shorter_topic(self):
        evidence = {'text': '白芷通过终端发来凿空所在地。', 'terms': ['凿空炮台']}
        topics = {'凿空', '凿空炮台', '空炮', '炮台'}
        self.assertTrue(topic_supported('白芷怎么支援凿空炮台？', evidence, {'白芷'}, topics))
        self.assertFalse(topic_supported('白芷介绍凿空炮台时提到了空炮吗？', evidence, {'白芷'}, topics))

    def test_locked_event_terms_reject_unrelated_early_character_excerpts(self):
        original=self.store.all_materials()[0]
        early={**original,'id':'early-yangyang','title':'信标旁的秧秧','section':'初遇',
               'text':'秧秧介绍信标的防护作用。','characters':['秧秧'],'terms':['信标'],
               'available_after':'prologue-1','quests':['prologue-1'],'answer_facets':[]}
        self.store.import_materials([early]);self.store.set_completed('prologue-2')
        for question in ('秧秧为什么用黑花引出跟踪者','我很心疼秧秧用黑花引出跟踪者'):
            result=self.store.retrieve(question)
            self.assertFalse(result['materials'])
            prompt=prepare(ChatSession(self.store),question).messages[0]['content']
            self.assertNotIn('early-yangyang',prompt)
        self.assertIn('early-yangyang',[m['id'] for m in self.store.retrieve('秧秧介绍信标')['materials']])

    def test_missing_person_reference_requires_clarification(self):
        result=self.store.retrieve("她为什么这么做？")
        self.assertEqual(result["mode"],"clarify")

    def test_latest_relevant_subtitle_is_preferred(self):
        self.store.append_subtitle("秋水在谈信标交易")
        self.store.append_subtitle("维里奈用能力复制黑花")
        result=self.store.retrieve("她为什么这样做？")
        self.assertIn("rain-flower",[m["id"] for m in result["materials"]])
    def test_recognized_speaker_can_supply_missing_person_context(self):
        self.store.append_subtitle('秋水：先把东西找回来吧。','先把东西找回来吧。',speaker='秋水')
        result=self.store.retrieve('他为什么这么做？')
        self.assertEqual(result['mode'],'evidence');self.assertIn('秋水',result['query'])
    def test_named_person_in_body_is_not_overridden_by_speaker(self):
        self.store.append_subtitle('维里奈用能力复制黑花',speaker='秋水')
        result=self.store.retrieve('她为什么这样做？')
        self.assertEqual(result['mode'],'evidence');self.assertNotIn('秋水：',result['query'])
        self.assertIn('rain-flower',[m['id'] for m in result['materials']])

    def test_recent_user_question_can_supply_referent(self):
        result=self.store.retrieve("她为什么这样？",history=[{"role":"user","text":"聊聊椿受命观察漂泊者"}])
        self.assertIn("rain-chun",[m["id"] for m in result["materials"]])

    def test_multiple_recent_people_do_not_resolve_singular_pronoun(self):
        self.store.append_subtitle("秋水和椿都提到了黑花")
        self.assertEqual(self.store.retrieve("她为什么这么做？")["mode"],"clarify")

    def test_english_and_descriptive_aliases(self):
        for question,expected in (("Aalto 为什么交易","rain-deal"),("逆着下的雨是什么","rain-rain")):
            with self.subTest(question=question):
                self.assertIn(expected,[m["id"] for m in self.store.retrieve(question)["materials"]])

    def test_return_wording_finds_later_scene_only_after_unlock(self):
        base=self.store.all_materials()[0]
        early={**base,'id':'before-return','title':'旅人出发前与旧友相见','section':'告别',
               'text':'旅人答应旧友日后在城中见面。','characters':['旅人'],'terms':['旧友'],
               'quests':['chapter1-act4'],'available_after':'chapter1-act4','answer_facets':[]}
        later={**early,'id':'after-return','title':'旅人重返后的相见','section':'重返',
               'text':'旅人重返城中，旧友仍认不出她。','terms':['重返','旧友'],
               'quests':['chapter1-act6'],'available_after':'chapter1-act6'}
        self.store.import_materials([early,later])
        questions=('旅人回来后旧友认得她吗？','旅人归来后旧友认得她吗？')
        for question in questions:
            self.assertNotIn('after-return',[m['id'] for m in self.store.retrieve(question)['materials']])
        self.store.set_completed('chapter1-act6')
        for question in questions:
            with self.subTest(question=question):
                self.assertEqual(self.store.retrieve(question)['materials'][0]['id'],'after-return')
        self.store.set_completed('chapter1-act5')
        prompt=prepare(ChatSession(self.store),questions[0]).messages[0]['content']
        self.assertNotIn(later['text'],prompt)

    def test_category_filter_matches_parent_labels(self):
        result=self.store.retrieve("弯刀之役的时间",category="时间线")
        self.assertEqual([m["id"] for m in result["materials"]],["rain-timeline"])

    def test_rollback_never_leaves_previous_locked_excerpts_in_prompt(self):
        self.store.append_subtitle("秋水说以前在黑海岸苏醒")
        self.store.set_completed("chapter1-act4")
        text=prepare(ChatSession(self.store),"我过去在什么地方苏醒").messages[0]["content"]
        self.assertNotIn("rain-awakening",text)
        self.assertEqual(self.store.recent_subtitles(),[])

    def test_confirming_one_fragment_does_not_unlock_other_events(self):
        self.store.set_completed("chapter1-act4")
        self.store.confirm_seen("rain-chun")
        eligible={m["id"] for m in self.store.eligible()}
        self.assertIn("rain-chun",eligible)
        self.assertNotIn("rain-awakening",eligible)

    def test_ancient_event_time_does_not_grant_revelation(self):
        self.store.set_completed("chapter1-act4")
        self.assertNotIn("rain-timeline",[m["id"] for m in self.store.eligible()])


if __name__=="__main__":
    unittest.main()
