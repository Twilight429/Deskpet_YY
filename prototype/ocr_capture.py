"""Window-scoped, change-aware subtitle sampling. No LLM or HTTP calls."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import math
from pathlib import Path
import re
import threading
import time
import unicodedata

from ocr_engine import WindowsOcrEngine, OcrError


def clean_text(value):
    value=unicodedata.normalize("NFKC",value)
    # Observed glyph decompositions; raw lines are retained separately.
    value=re.sub(r'亻\s*尔','你',value)
    value=re.sub(r'(?<=[\u3400-\u9fff])\s*丿\s*[Ll]\s*(?=[\u3400-\u9fff])','儿',value)
    # Windows Chinese OCR separates individual characters; keep Latin word spaces.
    value=re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])","",value)
    value=re.sub(r"\s+([，。！？、；：,.!?;:])",r"\1",value)
    value=re.sub(r"(?<=[，。！？、；：,.!?;:])\s+(?=[\u3400-\u9fff])","",value)
    return value.strip()


def layout_speaker(result,first,remaining):
    """Conservative fallback for a centered, separated name above the caption.

    Unknown names require layout evidence; short first lines alone are not names.
    The original engine lines remain available regardless of this classification.
    """
    if not re.fullmatch(r'[\w .·-]{1,24}|\?{2,6}',first) or len(''.join(remaining))<8:return False
    rows=result.get('line_details',[]);width=result.get('image_width',0)
    if not isinstance(width,(int,float)) or not math.isfinite(width) or width<=0 or not isinstance(rows,list) or len(rows)<2:return False
    boxes=[]
    for row in rows:
        if not isinstance(row,dict):return False
        box=row.get('box')
        if (not isinstance(box,(list,tuple)) or len(box)!=4 or
            not all(isinstance(value,(int,float)) and math.isfinite(value) for value in box) or box[2]<=0 or box[3]<=0):return False
        boxes.append(box)
    if clean_text(rows[0].get('text','')).rstrip(':：')!=first:return False
    name=boxes[0];body=boxes[1:];second=min(body,key=lambda box:box[1])
    left=min(box[0] for box in body);right=max(box[0]+box[2] for box in body)
    name_center=name[0]+name[2]/2;body_center=(left+right)/2
    gap=second[1]-(name[1]+name[3])
    return (gap>=.6*max(name[3],second[3]) and name[1]<second[1] and
            abs(name_center-body_center)<=max(width*.12,(right-left)*.3))


def caption_block(result,lines,has_speaker):
    """Exclude disconnected lower button glyphs, retaining all engine text raw."""
    rows=result.get('line_details',[])
    if not isinstance(rows,list) or len(rows)!=len(result.get('lines',[])):return lines
    if has_speaker:rows=rows[1:]
    if len(rows)!=len(lines) or not rows:return lines
    boxes=[]
    for row in rows:
        box=row.get('box') if isinstance(row,dict) else None
        if (not isinstance(box,(list,tuple)) or len(box)!=4 or
                not all(isinstance(value,(int,float)) and math.isfinite(value) for value in box) or box[3]<=0):return lines
        boxes.append(box)
    if len(lines)==1 and not has_speaker:
        height=result.get('image_height',0);width=result.get('image_width',0);box=boxes[0]
        if (isinstance(height,(int,float)) and isinstance(width,(int,float)) and height>0 and width>0 and
                box[1]>height*.5 and box[3]<height*.15 and box[2]<width*.12 and re.fullmatch(r'[A-Za-z0-9○◇·]+',lines[0])):
            return []
    keep=[lines[0]];bottom=boxes[0][1]+boxes[0][3];font_height=boxes[0][3]
    for line,box in zip(lines[1:],boxes[1:]):
        if box[1]-bottom>2.5*max(font_height,box[3]):break
        keep.append(line);bottom=max(bottom,box[1]+box[3]);font_height=max(font_height,box[3])
    return keep


def nickname_key(value):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',value)).casefold().translate(str.maketrans({'i':'1','l':'1','|':'1'}))


def correct_nickname(value,player_name,aliases=()):
    if not player_name:return value
    keys={nickname_key(name) for name in (player_name,*aliases)}
    return player_name if nickname_key(value) in keys else value


def extract_subtitle(result, names=(),player_name='',player_aliases=()):
    lines=[clean_text(line) for line in result.get("lines",[]) if line.strip()]
    raw="\n".join(result.get("lines",[])) or result.get("text","")
    speaker=""
    known=set(names)
    if player_name:known.add(player_name)
    if lines:
        first=lines[0].rstrip(':：');corrected_first=correct_nickname(first,player_name,player_aliases)
        if len(lines)==1 and corrected_first in known:
            rows=result.get('line_details',[]);height=result.get('image_height',0);width=result.get('image_width',0)
            box=rows[0].get('box') if isinstance(rows,list) and rows and isinstance(rows[0],dict) else None
            if (isinstance(box,(list,tuple)) and len(box)==4 and all(isinstance(x,(int,float)) and math.isfinite(x) for x in box) and
                    isinstance(height,(int,float)) and isinstance(width,(int,float)) and height>0 and width>0 and
                    box[1]<height*.15 and 0<box[2]<width*.3):
                return {'raw':raw,'text':'','speaker':corrected_first,'confidence':None}
        if len(lines)>1 and (corrected_first in known or layout_speaker(result,first,lines[1:])):
            lines.pop(0);speaker=corrected_first
    body=caption_block(result,lines,bool(speaker))
    text=clean_text(' '.join(body)) if lines else clean_text(result.get('text',''))
    # Only one explicit, auditable proper-name correction. Raw OCR remains saved.
    text=text.replace("票泊者","漂泊者")
    if player_name:
        def rewrite_name(match):
            token=match[0]
            if len(nickname_key(token))<3 or not re.search('[A-Za-z]',token):return token
            return correct_nickname(token,player_name,player_aliases)
        text=re.sub(r'[A-Za-z0-9|]+(?:\s+[A-Za-z0-9|]+)*',rewrite_name,text)
    return {"raw":raw,"text":text,"speaker":speaker,"confidence":None}


class Stabilizer:
    def __init__(self, samples=2):
        self.samples=samples
        self.reset()

    def reset(self):
        self.pending="";self.count=0;self.emitted="";self.empty_count=0;self.after_gap=False

    def observe(self, subtitle):
        body=re.sub(r'\W+','',subtitle['text'])
        punctuation=''.join(unicodedata.normalize('NFKC',subtitle['text']).split())
        if not body and subtitle['speaker'] and re.fullmatch(r'[.·…⋯!?]+',punctuation):
            body='punct:'+('ellipsis' if re.fullmatch(r'[.·…⋯]+',punctuation) else punctuation)
        signature=re.sub(r'\W+','',subtitle['speaker'])+':'+body
        if not body:
            self.pending="";self.count=0
            self.empty_count+=1
            if self.empty_count>=self.samples:self.emitted='';self.after_gap=True
            return None
        self.empty_count=0
        if signature!=self.pending:
            self.pending=signature;self.count=1
        else:self.count+=1
        if self.count>=self.samples and signature!=self.emitted:
            self.emitted=signature
            if self.after_gap:
                self.after_gap=False;return {**subtitle,'after_gap':True}
            return subtitle
        return None


class WindowsCapture:
    def __init__(self):
        self.user=ctypes.WinDLL("user32",use_last_error=True)
        self.user.GetForegroundWindow.restype=wintypes.HWND
        self.user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
        self.user.GetAncestor.restype=wintypes.HWND
        self.user.IsWindow.argtypes=[wintypes.HWND]
        self.user.IsWindowVisible.argtypes=[wintypes.HWND]
        self.user.IsIconic.argtypes=[wintypes.HWND]
        self.user.GetWindowTextLengthW.argtypes=[wintypes.HWND]
        self.user.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
        self.user.GetClientRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
        self.user.ClientToScreen.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.POINT)]
        self.user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]

    def windows(self):
        result=[]
        callback_type=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
        def visit(hwnd,_):
            length=self.user.GetWindowTextLengthW(hwnd)
            if length and self.user.IsWindowVisible(hwnd):
                title=ctypes.create_unicode_buffer(length+1)
                self.user.GetWindowTextW(hwnd,title,length+1)
                result.append({"hwnd":int(hwnd),"title":title.value})
            return True
        callback=callback_type(visit)
        self.user.EnumWindows.argtypes=[callback_type,wintypes.LPARAM]
        self.user.EnumWindows(callback,0)
        return result

    def bounds(self, hwnd):
        if not self.user.IsWindow(hwnd) or self.user.IsIconic(hwnd) or not self.user.IsWindowVisible(hwnd):
            raise OcrError("所选窗口已关闭、隐藏或最小化，请重新选择。")
        rect=wintypes.RECT();point=wintypes.POINT(0,0)
        if not self.user.GetClientRect(hwnd,ctypes.byref(rect)) or not self.user.ClientToScreen(hwnd,ctypes.byref(point)):
            raise OcrError("无法读取所选窗口区域。")
        return (point.x,point.y,rect.right,rect.bottom)

    def foreground(self, hwnd):
        active=self.user.GetForegroundWindow()
        return self.user.GetAncestor(active,2)==self.user.GetAncestor(hwnd,2)

    def identity(self, hwnd):
        pid=wintypes.DWORD()
        thread=self.user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if not thread:raise OcrError("所选窗口已关闭，请重新选择。")
        return (int(pid.value),int(thread))

    def grab(self, hwnd, roi):
        from PIL import ImageGrab
        x,y,w,h=self.bounds(hwnd)
        if not (w>0 and h>0 and len(roi)==4 and 0<=roi[0]<roi[2]<=1 and 0<=roi[1]<roi[3]<=1):
            raise OcrError("字幕区域无效，请重新框选。")
        box=(x+round(w*roi[0]),y+round(h*roi[1]),x+round(w*roi[2]),y+round(h*roi[3]))
        if box[2]-box[0]<20 or box[3]-box[1]<15:
            raise OcrError("字幕区域过小，请重新框选。")
        return ImageGrab.grab(bbox=box,all_screens=True)


class SubtitleCapture:
    def __init__(self, callback, cache_dir, capture=None, engine_factory=None):
        self.callback=callback;self.cache_dir=Path(cache_dir)
        self.capture=capture
        self.preprocessing='game_subtitles'
        self.engine_factory=engine_factory or (lambda:WindowsOcrEngine(self.cache_dir,self.preprocessing))
        self.generation=0;self.thread=None;self.engine=None
        self.stop_event=threading.Event();self.paused=threading.Event()
        self.counters={"captures":0,"ocr_calls":0,"subtitles":0,"errors":0}

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive() and not self.stop_event.is_set()

    def invalidate_context(self):
        self.generation+=1

    def pause(self):
        self.paused.set();self.invalidate_context()

    def resume(self):
        self.paused.clear();self.invalidate_context()

    def start(self, hwnd, roi, interval=.75, names=(),preprocessing='game_subtitles',player_name='',player_aliases=()):
        if not .3<=interval<=5:raise ValueError("采集间隔需要在 0.3 至 5 秒之间。")
        if len(roi)!=4 or not (0<=roi[0]<roi[2]<=1 and 0<=roi[1]<roi[3]<=1):
            raise ValueError("请先框选有效字幕区域。")
        if preprocessing not in ('none','game_subtitles'):raise ValueError('未知 OCR 画面模式。')
        if (not isinstance(player_name,str) or len(player_name)>32 or any(c in player_name for c in '\r\n') or
            not isinstance(player_aliases,(list,tuple)) or len(player_aliases)>20 or
            not all(isinstance(name,str) and 0<len(name)<=40 and not any(c in name for c in '\r\n') for name in player_aliases)):
            raise ValueError('昵称最多 32 字；误识别别名最多 20 项，每项最多 40 字。')
        capture=self.capture or WindowsCapture()
        capture.bounds(hwnd)
        identity=capture.identity(hwnd)
        self.stop();self.preprocessing=preprocessing
        self.stop_event=threading.Event();self.paused.clear()
        engine=self.engine_factory();self.engine=engine
        self.counters={"captures":0,"ocr_calls":0,"subtitles":0,"errors":0}
        self.thread=threading.Thread(target=self._loop,args=(capture,engine,hwnd,identity,tuple(roi),interval,tuple(names),self.stop_event,player_name,tuple(player_aliases)),daemon=True,name="subtitle-capture")
        self.thread.start()

    def _loop(self,capture,engine,hwnd,identity,roi,interval,names,stop,player_name='',player_aliases=()):
        stable=Stabilizer();epoch=self.generation;last_hash=None;recognized=None;last_status=None
        observed_names=set(names)
        def status(text):
            nonlocal last_status
            if stop.is_set():return
            if text!=last_status:
                last_status=text
                self.callback({"kind":"status","generation":epoch,"text":text})
        try:
            while not stop.is_set():
                started=time.monotonic()
                if epoch!=self.generation:
                    epoch=self.generation;stable.reset();last_hash=None;recognized=None
                if capture.identity(hwnd)!=identity:
                    raise OcrError("原窗口已更换，请重新选择窗口，不会采集替代窗口。")
                if self.paused.is_set():
                    status("已暂停采集")
                elif not capture.foreground(hwnd):
                    stable.reset();last_hash=None
                    status("等待所选窗口回到前台；当前未采集其他窗口")
                else:
                    frame=capture.grab(hwnd,roi)
                    self.counters["captures"]+=1
                    if not capture.foreground(hwnd):
                        stable.reset();last_hash=None
                        status("所选窗口已离开前台，本帧已丢弃")
                        stop.wait(interval);continue
                    digest=hashlib.sha256(frame.tobytes()).digest()
                    if digest!=last_hash or recognized is None:
                        recognized=engine.recognize(frame)
                        self.counters["ocr_calls"]+=1;last_hash=digest
                    if epoch==self.generation and not self.paused.is_set() and not stop.is_set():
                        subtitle=extract_subtitle(recognized,observed_names,player_name,player_aliases)
                        if subtitle['speaker']:observed_names.add(subtitle['speaker'])
                        if len(subtitle['text'])>2000 or len(subtitle['raw'])>2000:
                            raise OcrError("识别文字过多，请缩小字幕区域后重新开始。")
                        item=stable.observe(subtitle)
                        if item:
                            self.counters["subtitles"]+=1
                            self.callback({"kind":"subtitle","generation":epoch,**item})
                        status("正在采集字幕 · 只在本机识别")
                stop.wait(max(.01,interval-(time.monotonic()-started)))
        except (OcrError,OSError,ValueError,ImportError) as error:
            if not stop.is_set():
                self.counters["errors"]+=1
                message='自动 OCR 缺少图像依赖，请安装 prototype/requirements.txt 中的依赖。' if isinstance(error,ImportError) else str(error)
                self.callback({"kind":"error","generation":epoch,"text":message})
        finally:
            engine.close()

    def stop(self):
        self.generation+=1;self.stop_event.set()
        engine=self.engine
        if engine:engine.close()
        thread=self.thread
        if thread and thread is not threading.current_thread():thread.join(timeout=3)
        self.engine=None

    def close(self):
        self.stop()
