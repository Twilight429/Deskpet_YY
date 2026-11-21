"""Minimal official DeepSeek HTTPS client. Never logs bodies or credentials."""
from __future__ import annotations
import json
import socket
import threading
import time
import urllib.error
import urllib.request

API_ORIGIN="https://api.deepseek.com"


from llm_client import LLMError

DeepSeekError = LLMError


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None


class DeepSeekClient:
    def __init__(self,key,model="deepseek-flash",opener=None,timeout=45):
        if not key:raise DeepSeekError("尚未配置 DeepSeek 密钥，请在设置中填写。")
        self._key=key;self.model=model;self.timeout=timeout
        self.opener=opener or urllib.request.build_opener(NoRedirect())

    def _request(self,path,payload=None,cancel=None):
        data=None if payload is None else json.dumps(payload,ensure_ascii=False).encode("utf-8")
        request=urllib.request.Request(API_ORIGIN+path,data=data,method="GET" if data is None else "POST",
            headers={"Authorization":"Bearer "+self._key,"Content-Type":"application/json","Accept":"application/json","User-Agent":"EchoCompanion/0.2"})
        for attempt in range(2):
            if cancel and cancel.is_set():raise InterruptedError("已取消对话。")
            try:
                with self.opener.open(request,timeout=self.timeout) as response:
                    raw=response.read(128*1024+1)
                if len(raw)>128*1024:raise DeepSeekError("对话服务返回内容过大，已停止接收。")
                if cancel and cancel.is_set():raise InterruptedError("已取消对话。")
                result=json.loads(raw)
                if not isinstance(result,dict):raise ValueError("Invalid object")
                return result
            except urllib.error.HTTPError as error:
                status=error.code;error.close()
                if status in (429,500,502,503,504) and attempt==0:
                    if cancel and cancel.wait(1):raise InterruptedError("已取消对话。")
                    if not cancel:time.sleep(1)
                    continue
                message={401:"DeepSeek 密钥无效或已失效，请重新填写。",402:"DeepSeek 账户余额不足，请检查账户。",403:"DeepSeek 拒绝了该请求，请检查账户权限。",429:"DeepSeek 当前请求过多，请稍后再试。"}.get(status)
                if 300<=status<400:message="接口发生重定向，为保护密钥已拒绝转发。"
                raise DeepSeekError(message or f"对话服务暂时不可用（HTTP {status}）。") from None
            except (urllib.error.URLError,TimeoutError,socket.timeout,OSError):
                raise DeepSeekError("未能连接 DeepSeek，请检查网络后重试。") from None
            except (ValueError,UnicodeError,KeyError,TypeError):
                raise DeepSeekError("DeepSeek 返回格式不正确，请稍后重试。") from None

    def test_connection(self,cancel=None):
        data=self._request("/models",cancel=cancel)
        ids=[x.get("id") for x in data.get("data",[]) if isinstance(x,dict) and isinstance(x.get("id"),str)]
        if self.model not in ids:raise DeepSeekError("连接成功，但账户没有当前选择的模型。请切换模型后再试。")
        return {"connected":True,"model":self.model}

    def complete(self,messages,cancel=None):
        result=self._request("/chat/completions",{
            "model":self.model,"messages":messages,"thinking":{"type":"disabled"},
            "temperature":.65,"max_tokens":900,"response_format":{"type":"json_object"},"stream":False,
        },cancel)
        try:
            choice=result["choices"][0]
            if choice.get("finish_reason")!="stop":raise DeepSeekError("这段回复没有完整生成，请重试。")
            # Reasoning content, tool calls and provider diagnostics never enter the pet.
            content=choice["message"]["content"]
            if not isinstance(content,str):raise ValueError()
            return json.loads(content)
        except DeepSeekError:raise
        except (ValueError,KeyError,IndexError,TypeError):
            raise DeepSeekError("回复没有符合角色输出格式，已停止展示。") from None

    def complete_text(self,messages,cancel=None):
        """Chat-only route. Model content is text, never a role JSON document."""
        result=self._request("/chat/completions",{
            "model":self.model,"messages":messages,"thinking":{"type":"disabled"},
            "temperature":.65,"max_tokens":900,"stream":False,
        },cancel)
        try:
            choice=result["choices"][0]
            content=choice["message"]["content"]
            if not isinstance(content,str) or not content.strip():
                raise DeepSeekError("模型没有返回文字，请重试。")
            if choice.get("finish_reason")!="stop":
                raise DeepSeekError("这段回复没有完整生成，请重试。")
            return content.strip()
        except DeepSeekError:raise
        except (ValueError,KeyError,IndexError,TypeError):
            raise DeepSeekError("未能读取模型回复，请重试。") from None
