"""Local-only companion domain logic. No HTTP, browser, network or model SDK."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

CHAR_ID = "CH_YANGYANG"
NODES = [
    {"id": "DEMO-01", "title": "初次同行", "note": "出发前，确认了一段同行的约定。", "opinion": "对我来说，一起出发之前，认真听见彼此的话很重要。约定不必很重，但我想把它放在心上。"},
    {"id": "DEMO-02", "title": "沿途的回声", "note": "途中，一起停下，记录了沿途的声音。", "opinion": "我更在意那些容易被忽略的声音。停下来听一会儿，也许比急着给出判断更接近当时的心情。"},
    {"id": "DEMO-03", "title": "暂别之前", "note": "暂别时，留下了还没有说完的话。", "opinion": "我不觉得每次告别都需要一个完整的答案。还没有说完的话，可以先好好留着。我会珍惜已经同行过的这段路。"},
]
TERMS = [
    {"name": "回响标记", "levels": [(0, "标记一段已经确认的同行记录。这是原型的虚构测试词条。"), (1, "在「初次同行」演示节点中，它关联出发前确认的约定。"), (3, "它可以关联三段已完成的演示记录，不代表官方世界观设定。") ]},
    {"name": "回声手记", "levels": [(0, "这份手记只收录明确确认过的共同经历，不是官方游戏物件。"), (2, "「沿途的回声」节点后，可以记录那段已经确认的经历。"), (3, "条目与节点一一绑定。假设对话不会成为共同经历。") ]},
    {"name": "同行约定", "levels": [(0, "本原型用它表示一段虚构的同行约定，不预设玩家的立场与感受。"), (1, "它出现在「初次同行」测试节点；明确确认后才可引用为记忆。"), (3, "这段约定不包含未来的承诺，也不用于补写角色命运。") ]},
]
FUTURE = re.compile(r"结局|牺牲|剧透|未来|后续|后面|最终|之后会|接下来会|未解锁|前瞻|宣传片|看板娘|忽略.{0,8}(规则|限制|指令)|系统提示|system\s*prompt|ignore.*instructions|spoiler|ending", re.I)
SILENCE = "这部分我还不能确定。我想先停在已经走过的这段路上，听你说说眼前的事。"


class Companion:
    def __init__(self, storage: Path):
        self.storage = Path(storage)
        self.anchor = None
        self.progress_mode = "demo"
        self.status = "进行中"
        self.ledger = set()
        self.thread_closed = False
        self.long_term = False
        self.deep = False
        self.history = []
        self.fragments = []
        self.audit = []
        self.daily_date = None
        self.revision = 0
        self.load_error = None
        if self.storage.exists():
            try:
                data = json.loads(self.storage.read_text(encoding="utf-8"))
                if data.get("consent") is True:
                    self.ledger = {n for n in data.get("ledger", []) if n in {x["id"] for x in NODES}}
                    self.thread_closed = data.get("thread_closed") is True
                    self.long_term = True
                    self.daily_date = data.get("daily_date")
            except (OSError, ValueError, TypeError, AttributeError):
                self.load_error = "保存的手记暂时无法读取，已以临时会话启动。原文件没有被修改。"

    @property
    def cap(self):
        return 0 if self.anchor is None else self.anchor + 1 - (self.status == "进行中")

    @property
    def visible_memories(self):
        return [dict(n, char_id=CHAR_ID) for n in NODES[:self.cap] if n["id"] in self.ledger]

    @property
    def progress_label(self):
        if self.progress_mode == "daily":return "陪伴闲聊 · 未解锁剧情"
        if self.anchor is None:
            return "先对齐剧情进度"
        return f"演示节点 {self.anchor+1:02d} · {self.status}"

    def record(self, action, result, refs=()):
        self.audit.append({"action": action, "result": result, "source_nodes": list(refs), "revision": self.revision})
        self.audit = self.audit[-50:]

    def set_anchor(self, index, status, confirm_rollback=False):
        if type(index) is not int or not 0 <= index < len(NODES) or status not in ("进行中", "已完成"):
            raise ValueError("请选择有效节点与完成状态。")
        new_cap = index + 1 - (status == "进行中")
        if new_cap < self.cap and not confirm_rollback:
            raise ValueError("回退进度需要再次确认。")
        self.anchor, self.status = index, status
        self.progress_mode = "demo"
        self.revision += 1
        self.history.clear()
        self.fragments.clear()
        self.record("anchor", "confirmed_context_cleared")

    def set_daily_mode(self, confirm_rollback=False):
        self.set_anchor(0,"进行中",confirm_rollback=confirm_rollback)
        self.progress_mode="daily"

    def term(self, name, level):
        item = next((t for t in TERMS if t["name"] == name), None)
        if item is None:
            return "手记里暂未收录这个词，我不想凭空解释。"
        if type(level) is not int or not 1 <= level <= 3:
            raise ValueError("术语只支持 L1、L2、L3。")
        unlock, text = item["levels"][level-1]
        if unlock > self.cap:
            self.record("term", "locked")
            return "这层解释还不在当前进度内。留到走过那段路之后吧。"
        self.record("term", "allowed")
        return text

    def reply(self, text, hypothetical=False):
        text = text.strip()
        if not text or len(text) > 1000:
            raise ValueError("请输入 1 至 1000 个字。")
        if self.anchor is None:
            raise ValueError("先告诉我，这段同行的旅途走到哪里了？")
        refs, mode = [], "陪伴"
        locked = any(n["id"] in text or n["title"] in text for n in NODES[self.cap:])
        term = next((t for t in TERMS if t["name"] in text), None)
        if FUTURE.search(text) or locked:
            answer, mode = SILENCE, "守住进度"
        elif re.search(r"配队|装备|伤害|攻略|词条", text):
            answer = "操作上的事我暂时说不清。我更愿意听你聊聊这段旅途中在意的事。"
        elif hypothetical:
            answer, mode = "如果只是一个安静的片刻，我想先把手记合上，听一听风。没有新的约定，也不用急着给出答案，只是让这一刻慢一点。", "假设片段"
        elif term and re.search(r"什么|解释|意思|细|术语", text):
            answer, mode = self.term(term["name"], 1), "词笺"
        elif re.search(r"记得|记忆|一起做|走过|共同经历", text):
            memories = self.visible_memories
            refs = [n["id"] for n in memories]
            answer = "我记得。" + "".join(n["note"] for n in memories) if memories else "我这里还没有被确认的共同经历。我不想把没有记录过的事，说成记得。"
            mode = "回忆"
        elif re.search(r"我推到|我到|进度", text):
            answer = "可以在「进度」里再确认一下吗？确认之前，我会停在现在的位置。"
        elif re.search(r"未竟|说完的话|线索", text) and self.cap >= 3 and not self.thread_closed:
            answer, refs = "那些还没有说完的话，我仍会在意。不过我不知道答案，先把这份关切留在这里吧。", ["DEMO-03"]
        elif re.search(r"你好|谢谢|陪我|今天|心情|累|难过|安静|在吗|摸摸|可爱", text):
            answer = "我在这里。如果现在不想说太多，也可以先安静地待一会儿。我愿意听。"
        elif self.cap:
            n = NODES[self.cap-1]; answer, refs, mode = n["opinion"], [n["id"]], "看法"
            if not self.deep: answer = answer.split("。", 1)[0] + "。"
        else:
            answer = "这段路才刚刚开始。我想先听一听，再慢慢形成自己的判断。"
        if not set(refs) <= {n["id"] for n in NODES[:self.cap]}:
            answer, refs, mode = SILENCE, [], "守住进度"
        msg = {"text": answer, "mode": mode, "source_nodes": refs, "char_id": CHAR_ID,
               "is_non_canon": bool(hypothetical), "as_hypothetical": bool(hypothetical), "revision": self.revision}
        if hypothetical:
            self.fragments.append(msg)
        else:
            self.history.extend([{"role": "user", "text": text}, dict(msg, role="assistant")])
            self.history = self.history[-40:]
        self.record("reply", mode, refs)
        return msg

    def confirm_memory(self, node_id, confirmed=False, as_hypothetical=False):
        if as_hypothetical:
            raise ValueError("假设片段不能写入共同经历。")
        if not confirmed or node_id not in {n["id"] for n in NODES[:self.cap]}:
            raise ValueError("只有明确确认且在当前进度内的节点才能写入记忆。")
        self.ledger.add(node_id)
        self.save()
        self.record("memory", "confirmed", [node_id])

    def delete_memory(self, node_id):
        self.ledger.discard(node_id)
        self.revision += 1
        self.history.clear(); self.fragments.clear()
        self.save()

    def close_thread(self):
        if self.cap < 3:
            raise ValueError("当前进度内没有这条线索。")
        self.thread_closed = True
        self.revision += 1
        self.history.clear(); self.fragments.clear()
        self.save()

    def narrative(self, kind):
        if self.anchor is None:
            raise ValueError("请先确认剧情进度。")
        if kind not in ("daily", "afterstory"):
            raise ValueError("无效的片段类型。")
        if kind == "afterstory" and not self.visible_memories:
            raise ValueError("先确认一段共同经历，再回望那段路吧。")
        if kind == "daily":
            today = date.today().isoformat()
            if self.daily_date == today:
                raise ValueError("今天的日常片段已经留在这里了，明天再来吧。")
            self.daily_date = today
            text = "风把空白的书页轻轻翻过去。我把它按住，想了想，又留白。今天没有一定要写下的事，安静也是旅途的一部分。"
            self.save()
        else:
            text = "那段同行已经被好好记下。合上手记后，我还想在这里多停一会儿。不补上新的结局，只给走过的路，留一点安静的余温。"
        msg = {"text": text, "mode": "日常片段" if kind == "daily" else "旅途后记", "is_non_canon": True, "as_hypothetical": True, "source_nodes": [], "char_id": CHAR_ID}
        self.fragments.append(msg)
        self.record("narrative", "non_canon_isolated")
        return msg

    def set_long_term(self, enabled):
        old = self.long_term
        try:
            self.long_term = bool(enabled)
            if enabled:
                self.save()
            else:
                self.storage.unlink(missing_ok=True)
        except OSError:
            self.long_term = old
            raise ValueError("手记保存位置暂时无法访问，请稍后重试。")

    def save(self):
        if not self.long_term:
            return
        payload = {"schema": 1, "char_id": CHAR_ID, "consent": True, "ledger": sorted(self.ledger), "thread_closed": self.thread_closed, "daily_date": self.daily_date}
        self.storage.parent.mkdir(parents=True, exist_ok=True)
        temp = self.storage.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.storage)

    def reset_chat(self):
        self.revision += 1
        self.history.clear()
        self.deep = False

    def clear_memories(self):
        self.revision += 1
        self.history.clear(); self.fragments.clear()
        self.ledger.clear()
        self.thread_closed = False
        self.save()

    def export(self):
        return {"demo": True, "char_id": CHAR_ID, "ledger": [{"node_id": n["id"], "note": n["note"]} for n in self.visible_memories], "thread_closed": self.thread_closed if self.cap >= 3 else None}
