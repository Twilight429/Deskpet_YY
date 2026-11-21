"""Synthetic extraction cases; no website or dialogue service is contacted."""
import unittest
from source_parser import readable,split_sections


class ProjectionTests(unittest.TestCase):
    def test_nested_dialogue_and_alternative_options_keep_semantics(self):
        raw='''{{胶囊导航/start}}{{胶囊导航/item|无关}}{{胶囊导航/end}}
== 梦中 ==
{{海床/旁白|风声响起。}}
{{海床/对话|[[秧秧|她]]|斥候|听见{{ruby|生态|声态}}了吗？}}
{{海床/选项|类型=普通|内容=先{{黑幕|离开}}|结果=结束对话}}
{{海床/选项|内容=留下}}'''
        rows=split_sections(1,'梦中',raw)
        self.assertEqual(len(rows),1)
        text=rows[0]['text']
        self.assertIn('她【斥候】：听见生态（标注：声态）了吗？',text)
        self.assertIn('【玩家选项·普通】先离开\n【该选项结果】结束对话',text)
        self.assertIn('【玩家选项】留下',text)
        self.assertNotIn('{{',text)
        self.assertEqual(rows[0]['parse_warning'],'projected_templates')

    def test_named_and_explicit_numbered_params_and_link_pipes(self):
        raw='{{海床/对话|3=去[[今州|城里]]，a=b。|1=秧秧|2=}}'
        self.assertEqual(readable(raw),'秧秧：去城里，a=b。')
        self.assertEqual(readable('{{a|锚点|显示文字}}'),'显示文字')
        self.assertEqual(readable('{{a|锚点|}}'),'')

    def test_missing_is_different_from_explicit_empty(self):
        self.assertEqual(readable('{{Tip|正文|注释|content=|tip=}}'),'')
        self.assertEqual(readable('{{Tip|正文|注释}}'),'正文（注：注释）')
        self.assertEqual(readable('{{读物信息|英文名=|英文名称=fallback|获取条件=任务后}}'),
                         '【来源信息】\n获取条件：任务后')

    def test_unmapped_params_and_localized_role_fields_do_not_disappear(self):
        raw='{{读物信息|读物名称=书|未识别字段={{未知|重要内容}}}}'
        row=split_sections(1,'书',raw)[0]
        self.assertIn('重要内容',row['text'])
        self.assertEqual(row['parse_warning'],'contains_templates')
        role=readable('{{角色信息|本名=严彦|英文名=Yhan|汉语配音=刘照坤|图片说明=描述}}')
        for text in ('本名：严彦','英文名：Yhan','汉语配音：刘照坤','图片信息：描述'):
            self.assertIn(text,role)
        raw='{{海床/对话|甲|乙|<ref name="a|b">注|说明</ref>正文}}'
        self.assertEqual(readable(raw),'甲【乙】：（注：注|说明）正文')

    def test_hide_is_projected_before_section_detection(self):
        rows=split_sections(1,'页','{{Hide|show|卷一|3=\n== 内部章节 ==\n{{Quote|故事|作者}}\n}}\n== 后记 ==\n结束')
        self.assertEqual([row['section'] for row in rows],['简介','内部章节','后记'])
        self.assertIn('故事\n——作者',rows[1]['text'])
        self.assertEqual(readable('{{Hide|show|忽略标题|忽略内容|标题=|内容=}}'),'')

    def test_nowiki_is_literal_even_for_comments_links_and_headings(self):
        raw='<nowiki>{{黑幕|示例}}<!--保留-->[[词|字]]\n== 不是章节 ==</nowiki>'
        rows=split_sections(1,'页',raw)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['text'],raw[8:-9])
        self.assertEqual(rows[0]['parse_warning'],'needs_progress_review')

    def test_unknown_malformed_and_parameter_expressions_remain_visible(self):
        for raw in ('{{未知|{{ruby|词|注}}}}','{{{字段|默认}}}','{{黑幕|不闭合'):
            self.assertIn('{{',readable(raw))
            self.assertEqual(split_sections(1,'页',raw)[0]['parse_warning'],'contains_templates')
        raw='{{黑幕|'*100+'字'+'}}'*100
        self.assertEqual(readable(raw),raw)

    def test_page_name_literal_images_and_empty_placeholder(self):
        self.assertEqual(readable("'''{{PAGENAME}}'''是词。",'人物/经历'),'人物/经历是词。')
        self.assertIn('{{PAGENAME}}',readable('{{PAGENAME}}'))
        self.assertEqual(readable('[[File:图.png|说明[[链接|显示]]]]\n剩余<br/>下一行\n__NOREC__'),'剩余\n下一行')
        self.assertEqual(split_sections(1,'待补页','{{世界观导航}}\n（待补充）'),[])

    def test_task_parameters_preserve_subtasks_without_inventing_display_act(self):
        text=readable('{{任务页|标题=万象新声|章号=0|幕编号=1|奖励编号=20110|前置任务=|后续任务1=潮汐任务:嘤鸣初相召|子任务标题1=万象新声·上|子任务介绍1=旅途开始|子任务标题2=万象新声·下|子任务介绍2=旅途继续}}')
        for value in ('幕编号（数据库键）：1','奖励编号（数据库键）：20110',
                      '子任务标题1：万象新声·上','子任务介绍2：旅途继续','后续任务1：潮汐任务:嘤鸣初相召'):
            self.assertIn(value,text)
        self.assertNotIn('第一幕',text)
        self.assertIn('{{任务页',readable('{{任务页|未知字段=重要内容}}'))

    def test_inspected_styles_preserve_text_and_editorial_qualifiers(self):
        text=readable('{{小灰|或许}} {{海床/红字|不是定论}} {{Color|red|正文}}'
                      '{{鸣潮颜色|文|证词}}{{W}}{{编者注|需要对照}}{{名词注释|术语解释}}'
                      '{{jk|随口玩笑|请勿采信}}')
        for expected in ('或许','不是定论','正文','证词·','【编者注】需要对照',
                         '【名词注释】术语解释','【编者玩笑，非事实：随口玩笑】（说明：请勿采信）'):
            self.assertIn(expected,text)
        self.assertIn('{{小灰',readable('{{小灰|字|新字段=不可丢失}}'))
        self.assertIn('{{鸣潮颜色',readable('{{鸣潮颜色|文}}'))

    def test_timeline_cards_keep_region_columns_and_speculative_notes(self):
        raw='''{{作者|作者=甲|简介=整理推测|协议=来源声明}}
{{事件|标题=两地年表|列数=2|列1=今州|列2=梦州
|区域1=年代不明|区域1行数=2|区域1颜色=red
|事件1区域=1|事件1列=1,2|事件1行=1|事件1标题=早期故事
|事件1内容=可能发生过{{ruby|事件|说法}}<ref>作者推测，不是原作定论。</ref>
|事件2区域=1|事件2列=2|事件2行=2|事件2内容=尚无明确年代。}}'''
        rows=split_sections(7,'考据/示例',raw)
        self.assertEqual([r['section'] for r in rows],['简介','时间线卡片 1','时间线卡片 2'])
        self.assertIn('作者：甲',rows[0]['text'])
        first=rows[1]['text'];second=rows[2]['text']
        for expected in ('年代不代表玩家解锁进度','来源年代分区：年代不明',
                         '来源分栏：今州 / 梦州','卡片标题：早期故事',
                         '可能发生过事件（标注：说法）','（注：作者推测，不是原作定论。）'):
            self.assertIn(expected,first)
        self.assertIn('来源分栏：梦州',second)
        self.assertTrue(all(r['parse_warning']=='projected_templates' and not r['reviewed'] for r in rows))
        self.assertEqual([r['id'] for r in rows],[r['id'] for r in split_sections(7,'考据/示例',raw)])

    def test_timeline_future_fields_and_inconsistent_layout_remain_visible(self):
        template='{{事件|列数=3|列1=甲|列2=乙|列3=丙|区域1=不明|事件1区域=1|事件1内容=证据%s}}'
        for extra in ('|新字段=不可忽略','|事件1列=1,3','|事件1列=4','|事件1跨列=4',
                      '|事件3区域=1|事件3内容=间断','|事件1区域=2','|事件1内容=\n== 内部标题 ==\n正文'):
            text=readable(template % extra)
            self.assertIn('{{事件',text)
            self.assertEqual(split_sections(1,'页',template % extra)[0]['parse_warning'],'contains_templates')

    def test_named_notes_follow_cards_including_forward_and_grouped_reuses(self):
        raw='''== 甲 ==
先用<ref name="注一"/>、分组<ref name="注一" group="g"/>。
== 乙 ==
正文<ref name="注一">可能较晚，尚未确定。</ref><ref name="注一" group="g">另一来源。</ref>
== 丙 ==
重用<ref name="注一"/>。'''
        rows=split_sections(1,'页',raw)
        self.assertIn('先用（注：可能较晚，尚未确定。）、分组（注：另一来源。）。',rows[0]['text'])
        self.assertIn('重用（注：可能较晚，尚未确定。）。',rows[2]['text'])
        self.assertEqual(rows[0]['parse_warning'],'needs_progress_review')
        self.assertEqual(readable('<nowiki><ref name="x"/></nowiki>'),'<ref name="x"/>')
        self.assertEqual(readable('<ref name=x/>正文<ref name=x>注释</ref>'),'（注：注释）正文（注：注释）')

    def test_missing_and_conflicting_note_definitions_are_flagged(self):
        for raw in ('正文<ref name="x"/>','<ref name="x">甲</ref><ref name="x">乙</ref><ref name="x"/>'):
            row=split_sections(1,'页',raw)[0]
            self.assertIn('未解析脚注：x',row['text'])
            self.assertEqual(row['parse_warning'],'needs_reference_review')

    def test_item_page_explicit_book_body_is_separate_from_database_gaps(self):
        raw='{{物品页|31000010|标题=日记|文本=前言<br>正文{{Color|red|保留}}<ref>限定条件</ref>|英文名=Diary}}'
        rows=split_sections(1,'日记',raw)
        self.assertEqual([r['section'] for r in rows],['物品明示信息','全文'])
        self.assertEqual(rows[0]['parse_warning'],'needs_database_fields')
        self.assertIn('物品编号（数据库键）：31000010',rows[0]['text'])
        self.assertIn('未取得的数据库字段：背景描述',rows[0]['text'])
        self.assertEqual(rows[1]['parse_warning'],'projected_templates')
        self.assertEqual(rows[1]['text'],'日记\n前言\n正文保留（注：限定条件）')
        self.assertTrue(all(not r['reviewed'] for r in rows))

    def test_item_empty_overrides_still_require_database_and_explicit_ones_do_not(self):
        for suffix in ('','|属性描述=|背景描述='):
            row=split_sections(1,'页','{{物品页|123'+suffix+'}}')[0]
            self.assertEqual(row['parse_warning'],'needs_database_fields')
        row=split_sections(1,'页','{{物品页|123|属性描述=说明|背景描述=故事}}')[0]
        self.assertEqual(row['parse_warning'],'projected_templates')
        self.assertIn('属性描述：说明',row['text']);self.assertIn('背景描述：故事',row['text'])

    def test_item_future_fields_and_invalid_database_id_stay_literal(self):
        for raw in ('{{物品页|123|文本=正文|未映射=重要故事}}','{{物品页|文本=正文}}','{{物品页|not-an-id|文本=正文}}'):
            row=split_sections(1,'页',raw)[0]
            self.assertIn('{{物品页',row['text']);self.assertEqual(row['parse_warning'],'contains_templates')

    def test_item_image_gap_only_blocks_the_affected_book_section(self):
        rows=split_sections(1,'页','{{物品页|123|属性描述=说明|背景描述=背景|图片=[[File:图.png]]|文本=图下文字}}')
        self.assertEqual(rows[0]['parse_warning'],'projected_templates')
        self.assertEqual(rows[1]['parse_warning'],'needs_media_transcription')
        self.assertIn('图下文字',rows[1]['text']);self.assertIn('需要对照原图',rows[1]['text'])

    def test_item_and_prop_infoboxes_keep_only_inspected_literal_fields(self):
        text=readable('{{物品信息|物品名称=信物|别名=别称|类型=任务|获取方式=任务后|品质=四星|相關條目=朋友}}')
        for value in ('物品名称：信物','别名：别称','获取方式：任务后','品质：四星','相关条目：朋友'):
            self.assertIn(value,text)
        self.assertIn('用途：联络',readable('{{道具信息|道具名称=终端|用途=联络}}'))
        self.assertIn('{{物品信息',readable('{{物品信息|新字段=不应丢失}}'))


if __name__=='__main__':unittest.main()
