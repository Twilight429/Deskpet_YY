"""Observe a user-started native pet OCR session through its local cache.

Does not start capture, focus windows, request a model, or collect screenshots.
Reports metadata/hashes instead of persisting dialogue text in the report.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'prototype'))
from ocr_capture import WindowsCapture
from ocr_engine import OcrError


def read_cache(path,since):
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
    try:
        rows=db.execute('SELECT id,raw,text,speaker,created,last_seen FROM subtitles WHERE last_seen>=? ORDER BY id',(since,)).fetchall()
        progress=list(db.execute("SELECT key,value FROM settings WHERE key IN ('completed','progress_mode','confirmed_tasks') ORDER BY key"))
        digest=hashlib.sha256(json.dumps(progress,ensure_ascii=False).encode()).hexdigest()
        return rows,digest
    finally:db.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds',type=float,default=600)
    parser.add_argument('--poll',type=float,default=3)
    args=parser.parse_args()
    if not 10<=args.seconds<=1800 or not 1<=args.poll<=10:parser.error('Use duration 10..1800 s and poll 1..10 s')
    data=ROOT/'prototype/data';settings_path=data/'ocr-settings.json';dbpath=data/'story.sqlite3'
    if not settings_path.exists() or not dbpath.exists():raise SystemExit('Start OCR from the pet interface first.')
    settings=json.loads(settings_path.read_text(encoding='utf-8'));title=settings.get('title','').strip()
    if not title:raise SystemExit('No selected window recorded.')
    capture=WindowsCapture();matches=[w for w in capture.windows() if w['title'].strip()==title]
    if len(matches)!=1:raise SystemExit('The recorded window is absent or ambiguous; select it again in the pet interface.')
    hwnd=matches[0]['hwnd'];identity=capture.identity(hwnd)
    wall_started=time.time();started=time.monotonic();last_report=started
    initial_rows,initial_progress=read_cache(dbpath,wall_started-1200)
    initial_keys={(row[0],row[4]) for row in initial_rows}
    observed={};errors=[];polls=0;foreground=0;progress_changed=False;window_lost=False
    while time.monotonic()-started<args.seconds:
        try:
            if capture.identity(hwnd)!=identity:window_lost=True;break
            polls+=1
            if capture.foreground(hwnd):foreground+=1
            rows,progress=read_cache(dbpath,wall_started)
            progress_changed=progress_changed or progress!=initial_progress
            for key,raw,text,speaker,created,last_seen in rows:
                identity_key=(key,created)
                if identity_key in initial_keys or created<wall_started:continue
                text_hash=hashlib.sha256(text.encode('utf-8')).hexdigest()
                previous=observed.get(identity_key)
                observed[identity_key]={'created_utc':datetime.fromtimestamp(created,timezone.utc).isoformat(),
                    'first_observed_seconds':previous['first_observed_seconds'] if previous else round(time.monotonic()-started,2),
                    'characters':len(text),'raw_characters':len(raw),'speaker_present':bool(speaker),
                    'contains_chinese':bool(re.search(r'[\u3400-\u9fff]',text)),'text_sha256':text_hash,
                    'text_updated_after_first_observation':bool(previous and (previous['text_updated_after_first_observation'] or previous['text_sha256']!=text_hash))}
        except OcrError:window_lost=True;break
        except (sqlite3.Error,OSError) as error:errors.append(type(error).__name__)
        if time.monotonic()-last_report>=30:
            print(json.dumps({'elapsed_seconds':round(time.monotonic()-started,1),'new_cache_rows':len(observed),
                              'foreground_polls':foreground,'polls':polls,'cache_read_errors':len(errors)}),flush=True)
            last_report=time.monotonic()
        time.sleep(min(args.poll,max(0,args.seconds-(time.monotonic()-started))))
    report={'scope':'Actual selected game window and native pet subtitle cache; no ground-truth transcription provided',
            'started_utc':datetime.fromtimestamp(wall_started,timezone.utc).isoformat(),'duration_seconds':round(time.monotonic()-started,2),
            'requested_seconds':args.seconds,'selected_title':title,'configured_interval_seconds':settings.get('interval'),
            'configured_roi':settings.get('roi'),'new_cache_rows':len(observed),'foreground_polls':foreground,'polls':polls,
            'progress_changed_during_observation':progress_changed,'window_lost':window_lost,'cache_read_errors':errors,
            'character_accuracy':'not measured; requires comparison against actual displayed captions',
            'llm_or_wiki_calls':'not measured by this observer; the observer itself makes no network calls',
            'rows':list(observed.values())}
    output=data/'checks'/('game-ocr-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json')
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='rows'},ensure_ascii=False),flush=True)
    print('Report: '+str(output),flush=True)
    return 0 if observed and not window_lost and not errors else 1


if __name__=='__main__':raise SystemExit(main())
