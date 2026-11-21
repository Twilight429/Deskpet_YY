"""Natural-question regression over reviewed dialogue excerpts and in-game records.

Uses a temporary player DB copy. No real progress edits or model requests.
Cases are authored from the source readings, not generated from excerpt titles.
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from story_store import StoryStore

CASES=[
    ('prologue-1','信标附近能提供什么保护？',['yakita-1039000025-c2-d0-3']),
    ('prologue-1','白芷检查我的身体后说了什么？',['yakita-1039000025-c4-d11-14']),
    ('chapter1-act1','散华是靠什么认出那位客人的？',['yakita-1039000027-c8-d18-20']),
    ('chapter1-act1','白芷如何解释残象变成声骸？',['yakita-1039000027-c17-d4-11']),
    ('chapter1-act1','莫特斐发现日晷内部藏着什么？',['yakita-1039000027-c20-d0-5']),
    ('chapter1-act2','夜归的后勤为什么这么忙？',['yakita-1039000029-c17-d20-23']),
    ('chapter1-act2','夜归为什么请踏白帮忙检查侦查塔？',['yakita-1039000029-c7-d10-13']),
    ('chapter1-act3','秧秧为什么想成为踏白？',['yakita-1039000030-c34-d10-12']),
    ('chapter1-act4','瑝览类书按照什么索引保存资料？',['yakita-1039000031-c6-d0-0']),
    ('chapter1-act4','今汐是不是要拿我的过去来交换我帮忙？',['yakita-1039000031-c50-d60-68']),
    ('chapter1-act5','溯洄雨里为什么会看到旧日幻影？',['yakita-1014000020-c25-d3-7']),
    ('chapter1-act6','秧秧为什么主动选择留下来肃清残象？',['yakita-1002000000-c23-d5-9']),
    ('chapter1-act6','莫特斐怎么通过凿空帮助前线？',['yakita-1002000000-c16-d1-6']),
    ('huiji-task-14229','溯流仪离开乘霄山还能使用吗？',['yakita-1033000009-c11-d6-8']),
    ('huiji-task-14229','虹镇居民现在离开乘霄山还要偿还时间吗？',['yakita-1025000124-c0-d16-19']),
    ('huiji-task-14240','秋水说普通终端在黑海岸为什么联络不上？',['yakita-1045000004-taskChapters-c17-d6-9']),
    ('huiji-task-14240','泰缇斯系统对个体生命持什么态度？',['yakita-1045000004-taskChapters-c120-d12-16']),
    ('huiji-task-14240','守岸人想陪我一起看看外面的世界吗？',['yakita-1045000004-taskChapters-c128-d7-12']),
    ('huiji-task-14292','模拟世界里落香村的人都活下来了吗？',['yakita-1786000000-c43-d2-8']),
    ('huiji-task-14292','椿送的手链原来是做什么用的？',['yakita-1786000000-c94-d0-7']),
    ('huiji-task-14218','为什么去黎那汐塔找英白拉多？',['yakita-1014000026-c2-d28-31']),
    ('huiji-task-14218','布兰特为什么带剧团去狂欢节？',['yakita-1014000026-c5-d43-45']),
    ('huiji-task-14251','赞妮为什么愿意接下向导委托？',['yakita-1014000027-c7-d24-25']),
    ('huiji-task-14251','斐林和西莫斯怎么记录并重现发生的事？',['yakita-1014000027-c15-d12-18']),
    ('huiji-task-14233','洛可可为什么收集海萤石？',['yakita-1040000011-c2-d17-23']),
    ('huiji-task-14233','修会为什么把违反教义的人送上朝圣船？',['yakita-1040000011-c3-d0-3']),
    ('huiji-task-14216','卡提希娅为什么不愿遗忘痛苦的经历？',['yakita-1045000005-c114-d57-70']),
    ('huiji-task-14216','神权剑为什么能够作为岁主的共鸣仪具？',['yakita-1045000005-c13-d18-25']),
    ('huiji-task-14216','坎特蕾拉怎样解释翡萨烈家主的继任仪式？',['yakita-1045000005-c16-d5-18']),
    ('huiji-task-14248','七丘人怎么看待岁主与英雄？',['yakita-1025000125-c15-d0-8']),
    ('huiji-task-14248','露帕为什么担心自己的天赋消失？',['yakita-1025000126-c2-d9-13']),
    ('huiji-task-14248','蜜芽当年是真的喜欢角斗吗？',['yakita-1025000126-c34-d0-10']),
    ('huiji-task-14243','卡提希娅为什么鼓励无名之人坚持守护七丘？',['yakita-1021000038-c12-d17-35']),
    ('huiji-task-14243','卡提希娅怎样理解故事里的角色？',['yakita-1021000038-c41-d10-14']),
    ('huiji-task-14243','露帕能确定最初的黑潮发生在现实里吗？',['yakita-1021000038-c42-d9-13']),
    ('huiji-task-14243','露帕为什么带回蜜芽的剑？',['yakita-1021000038-c44-d23-28']),
    ('huiji-task-14240','黑海岸的创始人是谁？',['yakita-1045000004-taskChapters-c43-d4-6','yakita-1045000004-taskChapters-c43-d9-13']),
    ('huiji-task-14230','芬莱克为什么想把黎那汐塔的意志统一？',['yakita-1071000004-c5-d9-13']),
    ('huiji-task-14230','弗洛洛为什么仍然选择与残星会合作？',['yakita-1072000001-c3-d20-31']),
    ('huiji-task-14230','弗洛洛研究人工索诺拉时遇到了什么困难？',['yakita-1072000003-c7-d0-6']),
    ('huiji-task-14230','黑海岸为什么建议卡提希娅暂时不用共鸣能力？',['yakita-1071000004-c1-d9-12','yakita-1071000004-c1-d6-7']),
    ('huiji-task-14242','狩猎时猎号发出声音是要大家做什么？',['yakita-1211000001-c10-d0-8']),
    ('huiji-task-14242','定向锚能用来防身吗？',['yakita-1211000001-c16-d5-8']),
    ('huiji-task-14242','奥古斯塔小时候为什么向费罗借锈剑？',['yakita-1211000002-c9-d0-23']),
    ('huiji-task-14242','尤诺为什么不想继续做命运的喉舌？',['yakita-1211000001-c37-d20-29']),
    ('huiji-task-14242','尤诺认为空白命运意味着什么？',['yakita-1211000002-c29-d43-50']),
    ('huiji-task-14210','阿布怎样陪伴不愿忘记尤诺的漂泊者？',['yakita-1786000001-c5-d74-82']),
    ('huiji-task-14210','莉莉贝为什么担心我进入混沌？',['yakita-1786000001-c15-d20-24','yakita-1786000001-c17-d3-10']),
    ('huiji-task-14210','尤诺回来后，奥古斯塔他们记起她了吗？',['yakita-1786000001-c70-d26-29']),
    ('huiji-task-14210','把尤诺带回来后大家还记得她吗？',['yakita-1786000001-c70-d26-29']),
    ('huiji-task-14210','尤诺重新出现后老朋友认识她吗？',['yakita-1786000001-c70-d26-29']),
    ('huiji-task-14210','混沌里的月石金枝为什么要拿去锻弓？',['yakita-1786000001-c58-d15-18']),
    ('huiji-task-14220','涅瓦娜为什么不愿沉溺在梦见祖母的悲伤里？',['yakita-1068000001-c11-d3-10']),
    ('huiji-task-14220','为什么打开文明之匣要找卡提希娅？',['yakita-1068000001-c0-d5-12']),
    ('huiji-task-14220','起源信标损坏后拉古那人被转移到哪里？',['yakita-1068000001-c14-d45-54']),
    ('huiji-task-14220','阿维狄亚为什么想在拉古那重新定义自己的存在？',['yakita-1068000001-c16-d0-6']),
    ('huiji-task-14220','布兰特为什么在拉古那编排新戏？',['yakita-1068000001-c9-d4-11']),
    ('huiji-task-14236','阿布为什么被黑潮侵蚀却一直没被发现？',['yakita-1058800019-c0-d4-11']),
    ('huiji-task-14236','家族古籍怎么解释精神黑潮与现实黑潮的关系？',['yakita-1058800019-c1-d11-17']),
    ('huiji-task-14236','嘉贝莉娜为什么不直接把计划告诉我？',['yakita-1058800019-c0-d34-39']),
    ('huiji-task-14236','七丘的公共声骸也依赖起源信标吗？',['yakita-1058800019-c3-d27-32']),
    ('huiji-task-14236','奇美拉与嘉贝莉娜的契约有什么代价？',['yakita-1058800019-c26-d0-9']),
    ('huiji-task-14236','芬莱克的提灯是怎么交到漂泊者手里的？',['yakita-1058800019-c14-d0-8']),
    ('huiji-task-14236','鸣式宝石现在已经能被人类利用了吗？',['yakita-1058800019-c73-d17-22']),
    ('huiji-task-14244','仇远为什么没按最初的命令杀哥舒临？',['yakita-1075000000-c20-d52-64']),
    ('huiji-task-14244','仇远怎么形容漂泊者与同伴的关系？',['yakita-1075000000-c24-d32-38']),
    ('huiji-task-14244','芬莱克为什么愿意交出始源圣器？',['yakita-1075000000-c20-d76-85','yakita-1075000000-c20-d86-94']),
    ('huiji-task-14252','为什么涅索说自己的诗不能还原奥古斯塔？',['yakita-1064000000-c6-d10-15']),
    ('huiji-task-14237','千咲为什么不告诉往人已经死去？',['yakita-1780000044-c25-d7-10']),
    ('huiji-task-14237','千咲用什么方法把咖啡厅变成安全据点？',['yakita-1780000044-c23-d25-29']),
    ('huiji-task-14237','波仔认为往人的余念如何帮忙找到虹音塔？',['yakita-1780000044-c27-d21-31']),
    ('huiji-task-14237','澄夏怎么保存当下的画面和记忆？',['yakita-1780000044-c42-d0-5']),
    ('huiji-task-14237','千咲为什么觉得食物不会让人饥饿也很危险？',['yakita-1780000044-c34-d3-6']),
    ('huiji-task-14234','穗波市的时间一直比外面慢吗？',['yakita-1065000004-c1-d21-25']),
    ('huiji-task-14234','黑海岸如何治疗千咲接近超频的疲惫？',['yakita-1065000004-c1-d1-4']),
    ('prologue-1','秧秧怎么判断我可能是共鸣者？',['yakita-1039000025-c1-d0-4']),
    ('prologue-1','为什么残响不一定能转换成声骸？',['yakita-1039000025-c6-d11-20']),
    ('prologue-1','今汐为什么通过全城影像找重要的客人？',['yakita-1039000025-c6-d64-79']),
    ('prologue-1','为什么白芷建议我入城再做整体检查？',['yakita-1039000025-c6-d103-107']),
    ('prologue-2','炽霞觉得我的终端和她们有什么不同？',['yakita-1039000026-c3-d0-0','yakita-1039000026-c2-d0-1']),
    ('prologue-2','抵达今州前漂泊者听到什么不明声音？',['yakita-1039000026-c7-d0-3']),
    ('prologue-1','蛰伏期越长，无音区里的残象会怎样？',['yakita-1039000025-c3-d21-23']),
    ('prologue-1','除了瑝珑，其他地方也有岁主吗？',['yakita-1039000025-c1-d15-20']),
    ('prologue-1','漂泊者同意同行和追问出谷道路时，同伴分别怎么回答？',['yakita-1039000025-c0-d21-22']),
    ('prologue-1','今汐为什么带有今州的州名？',['yakita-1039000025-c6-d87-92']),
    ('prologue-1','追月节和春龙节有什么关系？',['yakita-1039000025-c6-d87-92']),
    ('prologue-1','秧秧怎样解释盘古终端和乾坤数据坞的命名？',['yakita-1039000025-c6-d58-61']),
    ('chapter1-act1','莫特斐为什么要给日晷的配件增加向下的卡扣？',['yakita-1039000027-c36-d6-8']),
    ('chapter1-act1','在边庭会面之前，秧秧怎样通知炽霞？',['yakita-1039000027-c3-d0-1']),
    ('prologue-1', '今州为什么被称为瑝珑的咽喉之地？', ['yakita-1039000025-c3-d6-6']),
    ('prologue-1', '炽霞说首席的实力时提到的故事是什么？', ['yakita-1039000025-c6-d84-86']),
    ('prologue-1', '岁主角的雕像为什么是龙形？', ['yakita-1039000025-c1-d11-12']),
    ('prologue-2', '为什么面见令尹还要办边庭手续？', ['yakita-1039000026-c7-d9-11']),
    ('prologue-2', '白芷记录我的身体数据之前需要什么条件？', ['yakita-1039000026-c7-d19-25']),
    ('prologue-2', '炽霞准备带我去中枢信标做什么？', ['yakita-1039000026-c7-d12-18']),
    ('prologue-2', '今州有什么好玩的活动？', ['yakita-1039000026-c7-d26-28']),
    ('chapter1-act1', '散华说我和令尹的频率一样，是指完全相同吗？', ['yakita-1039000027-c8-d21-21', 'yakita-1039000027-c8-d22-24']),
    ('chapter1-act1', '莫特斐为什么要让那些刁难研究员的人都来找自己？', ['yakita-1039000027-c15-d2-8']),
    ('chapter1-act1', '秧秧小时候为什么打针后会有糖吃？', ['yakita-1039000027-c10-d32-36']),
    ('chapter1-act1', '白芷能确认我失忆和吸收声骸有关吗？', ['yakita-1039000027-c17-d28-30']),
    ('chapter1-act1', '白芷怎样解释超频后会形成无音区？', ['yakita-1039000027-c17-d22-27']),
    ('chapter1-act1', '把日晷砸开，会不会毁掉里面的线索？', ['yakita-1039000027-c20-d12-16']),
    ('chapter1-act1', '白芷认为模拟领域异常的原因已经确定了吗？', ['yakita-1039000027-c19-d3-13']),
    ('chapter1-act1', '散华怎么帮我认证通行权限和升级终端？', ['yakita-1039000027-c8-d36-37']),
    ('chapter1-act1', '白芷说糖丸真的是糖果吗？', ['yakita-1039000027-c39-d10-16']),
    ('chapter1-act1', '那片紫色树叶是残象假扮的吗？', ['yakita-1039000027-c39-d3-7']),
    ('chapter1-act1', '为什么瑝览类书要用时间来分类资料？', ['yakita-1039000027-c39-d29-31']),
    ('chapter1-act1', '找到糖丸档案要去哪个字列？', ['yakita-1039000027-c40-d0-0', 'yakita-1039000027-c41-d0-0']),
    ('chapter1-act1', '莫特斐为什么不愿自己去相里要的工作室？', ['yakita-1039000027-c36-d10-12']),
    ('chapter1-act1', '相里要的房间真的有陷阱吗？', ['yakita-1039000027-c36-d14-14']),
    ('chapter1-act1', '模拟测试结束时为什么白芷联系不上我？', ['yakita-1039000027-c18-d7-9', 'yakita-1039000027-c19-d3-13']),
    ('chapter1-act1', '炽霞查询我的终端编号有什么结果？', ['yakita-1039000027-c44-d3-5']),
    ('chapter1-act1', '散华觉得今汐和角是什么关系，确定吗？', ['yakita-1039000027-c9-d21-23']),
    ('chapter1-act1', '秧秧说照片里婴儿就是我吗？', ['yakita-1039000027-c43-d7-15']),
    ('chapter1-act1', '相里要和谁最先参加了糖丸疫苗的试验？', ['yakita-1039000027-c42-d0-1']),
    ('chapter1-act1', '三更散值后炽霞约我们什么时候去攀花饭馆？', ['yakita-1039000027-c44-d10-10']),
    ('chapter1-act2', '在攀花饭馆吃的早餐是什么？', ['yakita-1039000029-c1-d0-0', 'yakita-1039000029-c1-d1-2']),
    ('chapter1-act2', '城门为什么不让人去北落野？', ['yakita-1039000029-c5-d0-10']),
    ('chapter1-act2', '鉴心为什么一定要帮宗业爷爷找孙子？', ['yakita-1039000029-c5-d33-40']),
    ('chapter1-act2', '鉴心为什么不继续给流放者钱？', ['yakita-1039000029-c11-d17-18', 'yakita-1039000029-c11-d19-24']),
    ('chapter1-act2', '秧秧担心侦查塔被拆会造成什么后果？', ['yakita-1039000029-c10-d10-11']),
    ('chapter1-act2', '休兰去处理超频时要我们做什么？', ['yakita-1039000029-c17-d5-18']),
    ('chapter1-act2', '鉴心和致远切磋时是假装输了还是赢了？', ['yakita-1039000029-c24-d10-16']),
    ('chapter1-act2', '军需官为什么不把莽吉柿当军粮？', ['yakita-1039000029-c23-d19-24']),
    ('chapter1-act2', '军需官为什么要亲自盯着补给？', ['yakita-1039000029-c23-d3-14']),
    ('chapter1-act2', '鉴心下山游历是为了什么？', ['yakita-1039000029-c5-d43-45']),
    ('chapter1-act2', '秧秧觉得静下心来能听清什么？', ['yakita-1039000029-c27-d19-20']),
    ('chapter1-act2', '秧秧能确认我听到的那个声音是谁吗？', ['yakita-1039000029-c27-d14-14']),
    ('chapter1-act3', '秧秧能和祈池村那只残象直接对话吗？', ['yakita-1039000030-c5-d22-23']),
    ('chapter1-act3', '秧秧认为奇怪的残象为什么会重复人的话？', ['yakita-1039000030-c5-d7-11', 'yakita-1039000030-c5-d13-19']),
    ('chapter1-act3', '刚到祈池村，秧秧对村庄遭遇的判断有依据吗？', ['yakita-1039000030-c5-d24-31']),
    ('chapter1-act3', '伤痕说秧秧安全，就能证明她没遇到危险吗？', ['yakita-1039000030-c7-d6-8']),
    ('chapter1-act3', '漂泊者问村民互相伤害时，伤痕怎么回应？', ['yakita-1039000030-c7-d34-38']),
    ('chapter1-act3', '伤痕说今令尹安排我们见面，这事确定吗？', ['yakita-1039000030-c9-d10-12']),
    ('chapter1-act3', '伤痕认为白羊也是羊群减少的凶手吗？', ['yakita-1039000030-c19-d4-15']),
    ('chapter1-act3', '伤痕为什么说实现愿望会让别人承担代价？', ['yakita-1039000030-c13-d4-12']),
    ('chapter1-act3', '按伤痕的寓言，黑羊最后一定获救了吗？', ['yakita-1039000030-c19-d25-31']),
    ('chapter1-act3', '伤痕自称是牧羊人还是黑羊？', ['yakita-1039000030-c19-d54-55']),
    ('chapter1-act3', '秧秧是怎么逃出伤痕制造的空间的？', ['yakita-1039000030-c27-d17-18']),
    ('chapter1-act3', '散华为什么没有出手帮助漂泊者？', ['yakita-1039000030-c27-d33-36']),
    ('chapter1-act3', '秧秧已经证实伤痕关于祈池村的说法了吗？', ['yakita-1039000030-c27-d27-28']),
    ('chapter1-act3', '洞窟明明在水下为什么是干的？', ['yakita-1039000030-c30-d0-2']),
    ('chapter1-act3', '秧秧回去后准备怎么处理祈池村的线索？', ['yakita-1039000030-c34-d14-16']),
    ('chapter1-act3', '洞口机关启动后，秧秧看到了什么变化？', ['yakita-1039000030-c29-d0-0']),
    ('chapter1-act3', '撕下的日记写到村长什么时候收养了女孩？', ['yakita-1039000030-c9-d1-2']),
    ('chapter1-act3', '树枝上的愿望纸条都在感谢村长吗？', ['yakita-1039000030-c11-d1-2']),
    ('chapter1-act3', '那些声音对希星的指责是已经证实的事实吗？', ['yakita-1039000030-c18-d0-3']),
    ('chapter1-act3', '破损的日记怎样描述小西死亡与变成残象的经过？', ['yakita-1039000030-c33-d0-1']),
    ('chapter1-act3', '破损的日记里，养父要求记录者做什么？', ['yakita-1039000030-c33-d0-1']),
]


def main():
    results=[]
    with tempfile.TemporaryDirectory(prefix='actual-dialogue-qa-') as folder:
        copied=Path(folder)/'story.sqlite3'
        with closing(sqlite3.connect('file:'+(ROOT/'prototype/data/story.sqlite3').as_posix()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(copied)) as dest:
            src.backup(dest)
        catalog=ROOT/'prototype/data/quests.json'
        if catalog.exists():(Path(folder)/'quests.json').write_bytes(catalog.read_bytes())
        store=StoryStore(copied)
        for gate,question,expected in CASES:
            store.set_completed(gate)
            result=store.retrieve(question,limit=4)
            actual=[m['id'] for m in result['materials']]
            results.append({'gate':gate,'question':question,'expected_any':expected,'actual':actual,
                            'passed':bool(set(expected).intersection(actual))})
        store.set_completed('prologue-2')
        for question in ('秧秧为什么主动选择留下来肃清残象？','守岸人想陪我一起看看外面的世界吗？'):
            result=store.context(question)
            assert not any(m['id'].startswith(('yakita-1002000000','yakita-1045000004')) for m in result['materials'])
    report={'scope':'Internal natural questions over locally reviewed dialogue excerpts, in-game records and explicit review amendments, not game-wide accuracy',
            'cases':len(results),'passed':sum(r['passed'] for r in results),
            'rollback_guard':True,'real_player_progress_modified':False,'results':results}
    target=ROOT/'prototype/data/checks/collected-dialogue-qa.json'
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='results'},ensure_ascii=False))
    for row in results:
        if not row['passed']:print(json.dumps(row,ensure_ascii=False))
    return 0 if report['passed']==report['cases'] else 1


if __name__=='__main__':raise SystemExit(main())
