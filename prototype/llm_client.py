"""Provider-independent chat contract and OpenAI-compatible HTTP transport."""
from __future__ import annotations

import ipaddress
import json
import socket
import time
from typing import Protocol
from urllib.parse import urlsplit
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


class ChatModel(Protocol):
    model: str

    def complete_text(self, messages: list[dict], cancel=None) -> str: ...
    def test_connection(self, cancel=None) -> dict: ...


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_base_url(value):
    value = value.strip().rstrip("/")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        loopback = host.lower() == "localhost"
        try:
            loopback = loopback or ipaddress.ip_address(host).is_loopback
        except ValueError:
            pass
        if (not host or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.scheme not in ("https", "http")
                or (parsed.scheme == "http" and not loopback)):
            raise ValueError()
        parsed.port
    except ValueError:
        raise LLMError("模型地址须为 HTTPS；本机 localhost/127.0.0.1 可使用 HTTP，地址中不能包含密钥。") from None
    return value


class CompatibleChatClient:
    """Text-only completion; no provider-specific thinking or persona JSON fields."""
    def __init__(self, key="", model="yangyang-persona", base_url="http://127.0.0.1:8000/v1",
                 opener=None, timeout=45, label="人格模型", extra_body=None):
        self.base_url = validate_base_url(base_url)
        if not isinstance(model, str) or not model.strip() or len(model) > 200:
            raise LLMError("请填写模型服务中实际使用的模型名称。")
        if key and (len(key) > 512 or any(not 33 <= ord(c) <= 126 for c in key)):
            raise LLMError("密钥不能包含空白或控制字符。")
        self._key = key
        self.model = model.strip()
        self.label = label
        self.timeout = timeout
        self.extra_body = extra_body or {}
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def _request(self, path, payload=None, cancel=None):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "DeskpetYY/0.3"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        request = urllib.request.Request(self.base_url + path, data=data,
                                         method="GET" if data is None else "POST", headers=headers)
        for attempt in range(2):
            if cancel and cancel.is_set():
                raise InterruptedError("已取消对话。")
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    raw = response.read(128 * 1024 + 1)
                if cancel and cancel.is_set():
                    raise InterruptedError("已取消对话。")
                if len(raw) > 128 * 1024:
                    raise LLMError("模型返回内容过大，已停止接收。")
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError()
                return result
            except urllib.error.HTTPError as error:
                status = error.code
                error.close()
                if status in (429, 500, 502, 503, 504) and attempt == 0:
                    if cancel:
                        if cancel.wait(1):
                            raise InterruptedError("已取消对话。")
                    else:
                        time.sleep(1)
                    continue
                message = {401: "模型密钥无效或已失效，请重新填写。", 402: "模型账户余额不足。",
                           403: "模型服务拒绝请求，请检查权限。", 429: "模型服务繁忙，请稍后再试。"}.get(status)
                if 300 <= status < 400:
                    message = "接口发生重定向，已拒绝转发密钥和对话。"
                raise LLMError(message or f"模型服务暂时不可用（HTTP {status}）。") from None
            except (urllib.error.URLError, TimeoutError, socket.timeout, OSError):
                raise LLMError("无法连接模型服务，请检查服务地址与网络。") from None
            except (ValueError, UnicodeError, KeyError, TypeError):
                raise LLMError("模型服务返回格式不正确。") from None

    def test_connection(self, cancel=None):
        # Use the actual chat contract: local servers need not implement /models.
        self.complete_text([{"role": "user", "content": "请只回答：连接成功"}], cancel)
        return {"connected": True, "model": self.model}

    def complete_text(self, messages, cancel=None):
        result = self._request("/chat/completions", {
            "model": self.model, "messages": messages, "temperature": .65,
            "max_tokens": 900, "stream": False, **self.extra_body,
        }, cancel)
        try:
            choice = result["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise LLMError("模型没有返回文字，请重试。")
            if choice.get("finish_reason") != "stop":
                raise LLMError("这段回复没有完整生成，请重试。")
            return content.strip()
        except (KeyError, IndexError, TypeError):
            raise LLMError("未能读取模型回复，请重试。") from None


def create_chat_model(settings, persona_settings=None) -> ChatModel:
    """The controller depends on this factory, never on a provider SDK."""
    if settings.values.get("provider", "deepseek") == "compatible":
        if persona_settings is None:
            raise LLMError("人格模型连接尚未配置。")
        return CompatibleChatClient(persona_settings.api_key(), persona_settings.values["model"],
                                    persona_settings.values["base_url"])
    from deepseek_client import DeepSeekClient
    return DeepSeekClient(settings.api_key(), settings.values["model"])
