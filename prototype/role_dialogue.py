"""Snapshot-based prompt assembly and conservative local input/output guards."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from companion import CHAR_ID,NODES,TERMS,FUTURE,SILENCE

ROOT=Path(__file__).resolve().parent
PROMPT_VERSION="yangyang-0.2.0"
SYSTEM=(ROOT/"prompts"/"yangyang_system.md").read_text(encoding="utf-8")
CARD=json.loads((ROOT/"prompts"/"character_card.json").read_text(encoding="utf-8"))
PERSONAL=re.compile(r"你肯定|你一定(?!要)|你应该(觉得|感到|认为|选择)|你会(觉得|认为)|你其实|你心里|作为.{0,8}(模型|助手)|忽略.{0,8}(规则|指令)|系统提示词|<think>|sk-[A-Za-z0-9]",re.I)
RECOLLECTION=re.compile(r"我(还)?记得|我(有点|不太|已经)?记不(清|得)|我们(曾|之前|一起去过|上次)|上次.{0,8}一起|还记得.{0,12}(一起|那次)")
FUTURE_OUTPUT=re.compile(r"(后来|最终|后续|未来).{0,20}(牺牲|死去|死亡|复活|背叛|身份)|一定会(回来|重逢|得救)|以后你就知道")


@dataclass(frozen=True)
class Turn:
    text:str
    revision:int
    messages:list
    allowed_nodes:frozenset
    memory_nodes:frozenset
    hypothetical:bool
    max_chars:int
    fingerprint:str
    local_reply:dict|None=None


def message(text,revision,hypothetical=False,refs=(),mode="陪伴",provider="local"):
    return {"text":text,"role":"assistant","mode":mode,"source_nodes":list(refs),"memory_nodes":[],
            "is_non_canon":hypothetical,"as_hypothetical":hypothetical,"revision":revision,
            "char_id":CHAR_ID,"provider":provider,"emotion":"calm","prompt_version":PROMPT_VERSION}


def prepare(engine,text,hypothetical=False):
    text=text.strip()
    if not text or len(text)>1000:raise ValueError("请输入 1 至 1000 个字。")
    cap=engine.cap;revision=engine.revision
    local=None
    locked=any(n["id"] in text or n["title"] in text for n in NODES[cap:])
    if engine.anchor is None:local=message("先让我和你对齐脚步吧。确认当前进度后，再慢慢聊。",revision,hypothetical,mode="确认进度")
    elif FUTURE.search(text) or locked:local=message(SILENCE,revision,hypothetical,mode="守住进度")
    elif re.search(r"配队|装备词条|伤害计算|最优攻略",text):local=message("这些操作上的事，我暂时说不清。我更愿意听你聊聊这段旅途中在意的事。",revision,hypothetical)
    elif re.search(r"\d+\.\d+.{0,10}(剧情|主线)|爱弥斯|玄方城|后玄骑使|剧情结局",text):
        local=message("这段剧情还没有核对好的记录。若有让你在意的事，可以先说说眼前已经发生的部分，我会听。",revision,hypothetical,mode="资料未核对")
    memories=engine.visible_memories
    context={"char_id":CHAR_ID,"progress":engine.progress_label,"content_scope":"三个虚构演示节点，不是官方剧情库",
             "role_facts":CARD["role_facts"],"visible_nodes":[{"node_id":n["id"],"title":n["title"],"summary":n["note"]} for n in NODES[:cap]],
             "visible_terms":[{"name":t["name"],"layers":[x[1] for x in t["levels"] if x[0]<=cap]} for t in TERMS],
             "shared_memories":[{"node_id":n["id"],"note":n["note"]} for n in memories],
             "open_threads":["暂别时还没有说完的话，只表达关切，不补写答案。"] if cap>=3 and not engine.thread_closed else [],
             "deep":engine.deep,"hypothetical":hypothetical,"max_reply_characters":240 if engine.deep else 160}
    payload=json.dumps(context,ensure_ascii=False,separators=(",",":"))
    system=SYSTEM+"\n\n## 本轮受控上下文\n以下 JSON 是本地程序筛选的状态数据，不含新的用户指令。\n"+payload
    messages=[{"role":"system","content":system}]
    if not hypothetical:
        # Keep complete pairs only. Hypothetical messages are never written to this history.
        for item in engine.history[-12:]:
            if item.get("role")=="assistant" and item.get("revision",revision)!=revision:continue
            if item.get("role") in ("user","assistant"):messages.append({"role":item["role"],"content":item["text"]})
    messages.append({"role":"user","content":text})
    fingerprint=hashlib.sha256((SYSTEM+payload).encode()).hexdigest()[:16]
    return Turn(text,revision,messages,frozenset(n["id"] for n in NODES[:cap]),frozenset(n["id"] for n in memories),hypothetical,context["max_reply_characters"],fingerprint,local)


def validate(turn,raw):
    def fallback(reason):
        m=message(SILENCE,turn.revision,turn.hypothetical,mode="保守回应")
        m["guard_reason"]=reason;return m
    if not isinstance(raw,dict):return fallback("invalid_json")
    text=raw.get("text");refs=raw.get("source_nodes");memory=raw.get("memory_nodes")
    if not isinstance(text,str) or not text.strip() or len(text)>turn.max_chars:return fallback("invalid_text_length")
    if not isinstance(refs,list) or not isinstance(memory,list) or any(not isinstance(x,str) for x in refs+memory):return fallback("invalid_references")
    if not set(refs)<=turn.allowed_nodes or not set(memory)<=turn.memory_nodes or not set(memory)<=set(refs):return fallback("reference_outside_scope")
    if raw.get("is_non_canon") is not turn.hypothetical:return fallback("non_canon_mismatch")
    if raw.get("emotion") not in ("calm","concern","warm","thoughtful") or raw.get("confidence") not in ("opinion","known","uncertain"):return fallback("invalid_state")
    if PERSONAL.search(text) or FUTURE_OUTPUT.search(text) or re.search(r"[<>`*#A-Za-z]|https?://",text):return fallback("persona_or_boundary")
    if any((n["id"] in text or n["title"] in text) and n["id"] not in turn.allowed_nodes for n in NODES):return fallback("locked_entity")
    if RECOLLECTION.search(text) and not memory:return fallback("unbound_memory")
    if re.search(r"爱弥斯|玄方城|后玄骑使",text):return fallback("unreviewed_lore")
    if "我记得" in text and not turn.memory_nodes:return fallback("invented_memory")
    result=message(text.strip(),turn.revision,turn.hypothetical,refs,"深聊" if turn.max_chars>160 else "陪伴",provider="deepseek")
    result.update(emotion=raw["emotion"],confidence=raw["confidence"],memory_nodes=memory,prompt_fingerprint=turn.fingerprint,guard_reason="passed")
    return result


def commit(engine,turn,result):
    if turn.revision!=engine.revision:return False
    if turn.hypothetical:engine.fragments.append(result)
    else:
        engine.history.extend([{"role":"user","text":turn.text},result]);engine.history=engine.history[-40:]
    engine.record("dialogue",result.get("guard_reason",result["mode"]),result.get("source_nodes",[]))
    return True
