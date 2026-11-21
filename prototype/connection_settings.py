"""Local preferences and Windows-account DPAPI credentials; no plaintext key files."""
from __future__ import annotations
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path

DEFAULT_MODEL = "deepseek-flash"
MODELS = ("deepseek-flash", "deepseek-v4-pro")


class CredentialError(ValueError):pass


def protect_key(value: str, decrypt=False):
    if os.name != "nt":raise CredentialError("持久保存密钥需要 Windows 账户加密支持。")
    class Blob(ctypes.Structure):
        _fields_=[("cbData",wintypes.DWORD),("pbData",ctypes.POINTER(ctypes.c_ubyte))]
    raw=base64.b64decode(value,validate=True) if decrypt else value.encode("utf-8")
    buf=(ctypes.c_ubyte*len(raw)).from_buffer_copy(raw)
    source=Blob(len(raw),buf);target=Blob()
    crypt=ctypes.WinDLL("crypt32",use_last_error=True)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.LocalFree.argtypes=[wintypes.HLOCAL];kernel.LocalFree.restype=wintypes.HLOCAL
    if decrypt:
        fn=crypt.CryptUnprotectData
        fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        ok=fn(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target))
    else:
        fn=crypt.CryptProtectData
        fn.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        ok=fn(ctypes.byref(source),"EchoCompanion DeepSeek",None,None,None,1,ctypes.byref(target))
    fn.restype=wintypes.BOOL
    if not ok:raise CredentialError("Windows 账户无法解密或保存此密钥，请重新输入。")
    try:
        result=ctypes.string_at(target.pbData,target.cbData)
        return result.decode("utf-8") if decrypt else base64.b64encode(result).decode("ascii")
    finally:kernel.LocalFree(ctypes.cast(target.pbData,wintypes.HLOCAL))


class ConnectionSettings:
    def __init__(self,path: Path,persona=False):
        self.persona=persona
        self.path=Path(path);self._session_key="";self.load_error=None
        self.values={"model":DEFAULT_MODEL,"online_enabled":True,"voice_enabled":True,"voice_speed":1.0,"voice_steps":16}
        self.values.update(provider="deepseek",base_url="http://127.0.0.1:8000/v1")
        if persona:self.values["model"]="yangyang-persona"
        self.encrypted_key=""
        if self.path.exists():
            try:
                data=json.loads(self.path.read_text(encoding="utf-8"))
                for name in ("online_enabled","voice_enabled"):
                    if type(data.get(name)) is bool:self.values[name]=data[name]
                if data.get("model") in MODELS or (persona and isinstance(data.get("model"),str) and 0<len(data["model"])<=200):self.values["model"]=data["model"]
                if data.get("provider") in ("deepseek","compatible"):self.values["provider"]=data["provider"]
                if persona and isinstance(data.get("base_url"),str):self.values["base_url"]=data["base_url"]
                if type(data.get("voice_speed")) in (float,int) and .7<=data["voice_speed"]<=1.3:self.values["voice_speed"]=data["voice_speed"]
                if data.get("voice_steps") in (8,16,32):self.values["voice_steps"]=data["voice_steps"]
                self.encrypted_key=str(data.get("api_key_dpapi",""))
            except (OSError,ValueError,TypeError,AttributeError):self.load_error="连接配置无法读取，已使用默认值。"
        env_model=os.environ.get("PERSONA_MODEL" if persona else "DEEPSEEK_MODEL")
        if env_model and (persona or env_model in MODELS):self.values["model"]=env_model

    def api_key(self):
        if self._session_key:return self._session_key
        env=os.environ.get("PERSONA_API_KEY" if self.persona else "DEEPSEEK_API_KEY","").strip()
        if env:return env
        if self.encrypted_key:
            try:return protect_key(self.encrypted_key,decrypt=True)
            except (ValueError,OSError):return ""
        return ""

    def key_source(self):
        if self._session_key:return "当前会话"
        if os.environ.get("PERSONA_API_KEY" if self.persona else "DEEPSEEK_API_KEY","").strip():return "环境变量"
        if self.encrypted_key:return "Windows 账户加密保存" if self.api_key() else "已保存密钥无法解密，请重新填写"
        return "尚未配置"

    def set_key(self,key,remember=False):
        key=key.strip()
        if not key or len(key)>512 or any(not 33<=ord(c)<=126 for c in key):raise CredentialError("请填写有效的 API Key，不能包含空白、控制字符或中文。")
        encrypted=protect_key(key) if remember else ""
        # Compute encryption before changing the active credential.
        previous=(self._session_key,self.encrypted_key)
        self._session_key=key;self.encrypted_key=encrypted
        try:self.save()
        except OSError:
            self._session_key,self.encrypted_key=previous;raise

    def forget_key(self):
        self._session_key="";self.encrypted_key="";self.save()

    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        data=dict(self.values)
        if self.encrypted_key:data["api_key_dpapi"]=self.encrypted_key
        temp=self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8");temp.replace(self.path)
