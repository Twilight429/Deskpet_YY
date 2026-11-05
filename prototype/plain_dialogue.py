"""Temporary chat-only session: no story lookup, saved memories or role schema."""
from __future__ import annotations

from dataclasses import dataclass


SYSTEM = (
    "你是桌面陪伴角色秧秧，用温柔、自然、有自己判断的口吻与用户交流。"
    "当前仅测试聊天和中文语音，请直接回答用户的问题。"
    "通常用一至三句简短中文，便于朗读；只输出要说的话，不用 JSON 或情绪标签。"
)


@dataclass(frozen=True)
class Turn:
    text: str
    revision: int
    messages: list


class ChatSession:
    def __init__(self):
        self.history = []
        self.revision = 0

    def reset_chat(self):
        self.revision += 1
        self.history.clear()


def prepare(session, text):
    text = text.strip()
    if not text or len(text) > 1000:
        raise ValueError("请输入 1 至 1000 个字。")
    messages = [{"role": "system", "content": SYSTEM}]
    messages.extend({"role": item["role"], "content": item["text"]}
                    for item in session.history[-12:])
    messages.append({"role": "user", "content": text})
    return Turn(text, session.revision, messages)


def commit(session, turn, text):
    if turn.revision != session.revision:
        return False
    if not isinstance(text, str) or not text.strip():
        raise ValueError("模型没有返回文字，请重试。")
    session.history.extend([
        {"role": "user", "text": turn.text},
        {"role": "assistant", "text": text.strip()},
    ])
    session.history = session.history[-40:]
    return True
