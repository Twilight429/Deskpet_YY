"""Review-only text projections of inspected wiki templates; no wiki code runs."""
from __future__ import annotations
import hashlib
import re

PARSER_VERSION = "huiji-text-4"
NAVIGATION = {
    "胶囊导航/start", "胶囊导航/item", "胶囊导航/end",
    "角色导航/start", "角色导航/item", "角色导航/end", "世界观导航",
    "自机角色子导航", "对话角色顶导航", "剧透提醒", "参见",
}
COMMON_FIELDS = (
    ("原型语言名", "原型语言名称"), ("英文名", "英文名称"),
    ("日文名", "日文名称"), ("韩文名", "韩文名称"),
    ("别名", "别称", "别号"), ("相关条目",),
    ("图片信息", "圖片信息", "图片说明", "圖片説明"),
)
INFOBOX_FIELDS = {
    # Quest's chapter/reward database IDs are preserved as source parameters,
    # never converted into display chapter numbers or inferred game rewards.
    "任务页": tuple((x,) for x in (
        "标题", "英文标题", "日文标题", "韩文标题", "类型", "地区", "章号", "幕编号",
        "解锁等级", "奖励编号", "前置任务")) + tuple((f"前置任务{i}",) for i in range(1,4))
        + tuple((f"后续任务{i}",) for i in range(1,21))
        + tuple((f"子任务{field}{i}",) for i in range(1,21) for field in ("标题","介绍")),
    "读物信息": (("读物名称",),) + COMMON_FIELDS + tuple((x,) for x in
        ("类型", "上线版本", "获取条件", "获取位置", "坐标")),
    "用语信息": (("用语名称",),) + COMMON_FIELDS + (("模型",),),
    "物品信息": (("物品名称",),) + tuple(("相关条目","相關條目") if fields==("相关条目",) else fields
        for fields in COMMON_FIELDS) + tuple((key,) for key in ("类型","上线版本","获取方式","品质")),
    "道具信息": (("道具名称",),) + COMMON_FIELDS + (("道具类型",),("用途",)),
    # Explicit source values only: do not execute derived zodiac/version/CV logic.
    "角色信息": tuple((x,) for x in (
        "本名", "别号", "绰号", "性别", "发色", "多种发色", "瞳色", "多种瞳色",
        "身高", "体重", "年龄", "生日", "种族", "声痕位置", "出身地区", "所属地区",
        "活动范围", "所属团体", "身份", "个人状态", "常驻位置", "相关人士", "相關人士",
        "飞讯签名", "签名", "配音", "原型语言名", "英文名", "日文名", "韩文名",
        "上线日期", "汉语配音", "日语配音", "英语配音", "韩语配音", "其他配音",
        "多位汉语配音", "多位日语配音", "多位配音", "声优", "多位声优", "CV",
        "出生年代", "星座", "特殊星座", "血型", "三围", "共鸣属性", "武器类型",
        "唤取标题", "满链称号", "模型")) + (COMMON_FIELDS[-1],),
}
FORMAT_PARAMS = {
    "海床/对话":{"1","2","3"}, "海床/旁白":{"1"}, "海床/引言":{"1"},
    "海床/选项":{"类型","内容","结果"}, "ruby":{"1","2"},
    "tip":{"1","2","content","tip"}, "黑幕":{"1"}, "a":{"1","2"},
    "quote":{"1","2","middle","style"},
    "cquote":{"1","2","3","4","size","width","quotewidth","bgcolor","open","close"},
    "hide":{"1","2","3","标题","標題","内容","內容","show","width","expandtext","collapsetext"},
    "小灰":{"1"}, "海床/红字":{"1"}, "color":{"1","2"},
    "鸣潮颜色":{"1","2","default"}, "w":set(),
    "编者注":{"1"}, "名词注释":{"1"}, "胡话":{"1","2"}, "jk":{"1","2"},
    "作者":{"作者","作者链接","头像","标题","简介","协议","target"},
    "物品页":{"1","图标","属性描述","背景描述","标题","图片","文本","英文名","日文名","韩文名","上线版本"},
}
TAG=re.compile(r'''</?[A-Za-z][\w:-]*(?:\s+(?:[^'">]|"[^"]*"|'[^']*')*)?\s*/?>''')


def expand_named_references(value):
    """Copy page-local named notes into each reuse, including forward uses."""
    definitions={};uses=[]
    def attribute(tag,name):
        tag=re.sub(r'/\s*>$','>',tag)
        pattern=r'''\s'''+name+r'''\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s'"=<>`]+))'''
        match=re.search(pattern,tag,re.I)
        return next((part for part in match.groups() if part is not None),'') if match else ''
    for tag in TAG.finditer(value):
        if not re.match(r'<ref(?:\s|/?>)',tag[0],re.I):continue
        key=(attribute(tag[0],'group'),attribute(tag[0],'name'))
        if re.search(r'/\s*>$',tag[0]):
            uses.append((tag.start(),tag.end(),key));continue
        closing=re.search(r'</ref\s*>',value[tag.end():],re.I)
        if closing and key[1]:
            body=value[tag.end():tag.end()+closing.start()]
            definitions.setdefault(key,set()).add(body)
    unresolved=False
    for start,end,key in reversed(uses):
        bodies=definitions.get(key,set())
        if key[1] and len(bodies)==1:replacement='<ref>'+next(iter(bodies))+'</ref>'
        else:
            replacement='（未解析脚注：'+('/'.join(part for part in key if part) or '未命名')+'）'
            unresolved=True
        value=value[:start]+replacement+value[end:]
    return value,unresolved


def _parts(value, separator="|"):
    """Split only outside nested templates, parameter expressions and links."""
    result=[]; start=0; stack=[]; i=0
    while i < len(value):
        if value[i]=='<':
            tag=TAG.match(value,i)
            if tag:
                if re.match(r'<ref\b',tag[0],re.I) and not tag[0].endswith('/>'):
                    closing=re.search(r'</ref\s*>',value[tag.end():],re.I)
                    if closing:i=tag.end()+closing.end();continue
                i=tag.end();continue
        if value.startswith("{{{", i): stack.append("}}}"); i+=3; continue
        if value.startswith("{{", i): stack.append("}}"); i+=2; continue
        if value.startswith("[[", i): stack.append("]]"); i+=2; continue
        if stack and value.startswith(stack[-1], i):
            i+=len(stack.pop()); continue
        if not stack and value[i]==separator:
            result.append(value[start:i]); start=i+1
        i+=1
    result.append(value[start:]); return result


class Projection:
    def __init__(self, wikitext, title=""):
        self.title=title; self.projected=False; self.literals={}; self.tokens=0; self.gaps={}
        # Mask literal examples before comment/template/HTML processing.
        self.prefix="\x00wiki-"+hashlib.sha256(wikitext.encode()).hexdigest()[:12]+"-"
        def literal(match):
            key=self.prefix+str(len(self.literals))+"\x00"
            self.literals[key]=match[1] or ""; return key
        masked=re.sub(r"<nowiki\b[^>]*>(.*?)</nowiki\s*>",literal,wikitext,flags=re.I|re.S)
        masked=re.sub(r"<nowiki\s*/>","",masked,flags=re.I)
        masked=re.sub(r"<!--.*?-->","",masked,flags=re.S)
        masked,self.unresolved_references=expand_named_references(masked)
        self.text=self.render(masked)

    def gap(self,kind,label):
        key=self.prefix+'gap-'+str(len(self.gaps))+'\x00'
        self.gaps[key]=kind;self.literals[key]='【'+label+'】'
        return key

    def restore(self, value):
        for key,text in self.literals.items(): value=value.replace(key,text)
        return value

    def render(self, value, depth=0):
        if depth>=32 or self.tokens>=20000: return value
        out=[]; i=0
        while i<len(value):
            start=value.find("{{",i)
            if start<0: out.append(value[i:]); break
            out.append(value[i:start]); j=start; stack=[]; end=None
            while j<len(value):
                if value.startswith("{{{",j): stack.append("}}}"); j+=3
                elif value.startswith("{{",j): stack.append("}}"); j+=2
                elif stack and value.startswith(stack[-1],j):
                    j+=len(stack.pop())
                    if not stack: end=j; break
                else: j+=1
                if len(stack)>32: break
            if end is None:
                out.append(value[start:]); break
            raw=value[start:end]; self.tokens+=1
            if raw.startswith("{{{"): out.append(raw)
            else: out.append(self.template(raw,depth))
            i=end
            if self.tokens>=20000: out.append(value[i:]); break
        return "".join(out)

    def template(self, raw, depth):
        pieces=_parts(raw[2:-2]); name=pieces[0].strip()
        name=re.sub(r"^(?:模板|Template)\s*:\s*","",name,flags=re.I).casefold()
        params={}; positional=1
        for piece in pieces[1:]:
            pair=_parts(piece,"=")
            if len(pair)>1:
                params[pair[0].strip()]="=".join(pair[1:]).strip()
            else:
                params[str(positional)]=piece.strip(); positional+=1
        allowed=FORMAT_PARAMS.get(name)
        if name in INFOBOX_FIELDS:
            allowed={key for aliases in INFOBOX_FIELDS[name] for key in aliases}|{'image','tabs'}
            if name in ('角色信息','物品信息'):allowed|={'color','text-color'}
            if name in ('读物信息','用语信息'):allowed.add('相關條目')
        # Future fields may contain narrative. Keep unsupported calls visible
        # instead of silently discarding their values, even inside known templates.
        if allowed is not None and any(value and key not in allowed for key,value in params.items()):return raw
        def get(*keys, default=""):
            return next((params[key] for key in keys if key in params),default)
        def render(text): return self.render(text,depth+1)
        def block(text): return "\n"+text+"\n" if text.strip() else ""
        if name in NAVIGATION: result=""
        elif name in ("pagename","fullpagename") and not params and self.title: result=self.title
        elif name=="海床/对话":
            who=render(get("1")); identity=render(get("2")); body=render(get("3"))
            result=block(who+("【"+identity+"】" if identity else "")+("：" if who or identity else "")+body)
        elif name in ("海床/旁白","海床/引言"): result=block(render(get("1")))
        elif name=="海床/选项":
            kind=render(get("类型")); content=render(get("内容")); outcome=render(get("结果"))
            result=block("【玩家选项"+("·"+kind if kind else "")+"】"+content+
                         ("\n【该选项结果】"+outcome if outcome else ""))
        elif name=="ruby":
            base=render(get("1")); note=render(get("2"))
            result=base+("（标注："+note+"）" if note else "")
        elif name=="tip":
            content=render(get("content","1")); tip=render(get("tip","2"))
            result=content+("（注："+tip+"）" if tip else "")
        elif name=="黑幕" and "1" in params: result=render(get("1"))
        elif name=="a": result=render(get("2","1"))
        elif name in ("小灰","海床/红字"): result=render(get("1"))
        elif name=="color": result=render(get("2"))
        elif name=="鸣潮颜色":
            # With no body the source emits a CSS color, not narrative text.
            if not get("2"):return raw
            result=render(get("2"))
        elif name=="w": result="·"
        elif name in ("编者注","名词注释"):
            result=block("【"+name+"】"+render(get("1")))
        elif name in ("胡话","jk"):
            result="【编者玩笑，非事实："+render(get("1"))+"】"
            if get("2"):result+="（说明："+render(get("2"))+"）"
        elif name=="作者":
            fields=("作者","作者链接","标题","简介","协议")
            result=block("【网站文章信息】\n"+"\n".join(
                key+"："+render(params[key]) for key in fields if params.get(key)))
        elif name=="物品页":
            if not re.fullmatch(r'[1-9][0-9]*',get('1')):return raw
            rows=['【仅提取来源明示参数；物品数据库未展开】']
            if get('1'):rows.append('物品编号（数据库键）：'+get('1'))
            for field in ('属性描述','背景描述'):
                # Module Item 52615 treats an empty override as a database
                # fallback. Empty does not prove there is no narrative field.
                rows.append(field+'：'+(render(get(field)) if get(field) else
                            self.gap('needs_database_fields','未取得的数据库字段：'+field)))
            for field in ('英文名','日文名','韩文名','上线版本'):
                if get(field):rows.append(field+'：'+render(get(field)))
            result='\n== 物品明示信息 ==\n'+'\n'.join(rows)+'\n'
            if get('文本'):
                result+='\n== 全文 ==\n'+(render(get('标题'))+'\n' if get('标题') else '')
                if get('图片'):
                    result+=self.gap('needs_media_transcription','图片字段需要对照原图')+'\n'+render(get('图片'))+'\n'
                result+=render(get('文本'))+'\n'
        elif name=="事件":
            result=self.timeline(params,render)
            if result is None:return raw
        elif name in ("quote","cquote"):
            body=render(get("1")); author=render(get("2"))
            extra=render(get("3")) if name=="cquote" and author else ""
            result=block(body+("\n——"+author+("，"+extra if extra else "") if author else ""))
        elif name=="hide":
            show=get("1")=="show"
            title=render(get("标题","標題",default=get("2" if show else "1")))
            content=render(get("内容","內容",default=get("3" if show else "2")))
            result=block(title+("\n" if title and content else "")+content)
        elif name in INFOBOX_FIELDS:
            rows=[]
            for aliases in INFOBOX_FIELDS[name]:
                val=render(get(*aliases))
                label=aliases[0]
                if name=='任务页' and label in ('幕编号','奖励编号'):label+='（数据库键）'
                if name=='任务页' and label=='章号':label+='（来源参数）'
                if val: rows.append(label+"："+val)
            result=block("【来源信息】\n"+"\n".join(rows)) if rows else ""
        else: return raw
        self.projected=True; return result

    @staticmethod
    def timeline(params,render):
        """Project inspected event cards, retaining axes without deriving dates.

        The wiki module 32907 lays out cards by region/column/row. Its numeric
        coordinates are layout, never game progress or a total causal order.
        Unsupported or inconsistent structures remain literal for inspection.
        """
        patterns=(r"区域[1-9]\d{0,2}(?:颜色|行数)?",r"列[1-9]\d{0,2}",
                  r"事件[1-9]\d{0,2}(?:区域|列|行|跨列|跨行|颜色|头像|标题|内容)")
        if any(value and key not in ('标题','列数') and
               not any(re.fullmatch(pattern,key) for pattern in patterns)
               for key,value in params.items()):return None
        regions=sorted(int(key[2:]) for key in params if re.fullmatch(r'区域[1-9]\d{0,2}',key))
        events=sorted({int(match[1]) for key in params
                       if (match:=re.fullmatch(r'事件([1-9]\d{0,2})(?:区域|列|行|跨列|跨行|颜色|头像|标题|内容)',key))})
        if (not regions or regions!=list(range(1,len(regions)+1)) or not events
                or events!=list(range(1,len(events)+1))):return None
        columns=params.get('列数','1')
        if not re.fullmatch(r'[1-9]\d{0,2}',columns):return None
        count=int(columns);blocks=[]
        for index in events:
            prefix='事件'+str(index)
            region=params.get(prefix+'区域','')
            raw_columns=params.get(prefix+'列','1')
            if not region.isdecimal() or int(region) not in regions:return None
            if not params.get('区域'+str(int(region))):return None
            if not re.fullmatch(r'[1-9]\d{0,2}(?:\s*,\s*[1-9]\d{0,2})*',raw_columns):return None
            numbers=[int(value.strip()) for value in raw_columns.split(',')]
            if numbers!=sorted(set(numbers)) or any(value>count for value in numbers):return None
            # A contiguous range is the span used by the actual wiki module.
            if numbers!=list(range(numbers[0],numbers[-1]+1)):return None
            span=params.get(prefix+'跨列')
            if span:
                if not re.fullmatch(r'[1-9]\d{0,2}',span):return None
                numbers=list(range(numbers[0],numbers[0]+int(span)))
                if numbers[-1]>count:return None
            title=render(params.get(prefix+'标题','')).strip()
            body=render(params.get(prefix+'内容','')).strip()
            # Headings inside a field could separate the axis from its body.
            if any(re.search(r'^\s*={2,6}',value,re.M) for value in (title,body)):return None
            labels=[render(params.get('列'+str(n),'')) or str(n) for n in numbers]
            blocks.append('\n=== 时间线卡片 '+str(index)+' ===\n'+
                '【网站作者整理的时间线；含考据或推测，年代不代表玩家解锁进度】\n'+
                '来源年代分区：'+render(params['区域'+str(int(region))])+'\n'+
                '来源分栏：'+' / '.join(labels)+'\n'+
                ('卡片标题：'+title+'\n' if title else '')+body+'\n')
        title=render(params.get('标题','')).strip()
        return '\n'+('【时间线图标题】'+title+'\n' if title else '')+''.join(blocks)
