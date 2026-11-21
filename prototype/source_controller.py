"""App-lifetime synchronization scheduling, without network activity by default."""
import json
from pathlib import Path
import threading
import time

from source_sync import AccessDenied,SourceCache, SourceGrant, SourceError, WikiSynchronizer,LocalProjectionRebuild


class SourceController:
    def __init__(self,data_dir,callback):
        self.data_dir=Path(data_dir);self.callback=callback
        self.cache=SourceCache(self.data_dir/"sources"/"huiji.sqlite3")
        self.grant_path=self.data_dir/"source-authorization.json"
        self.settings_path=self.data_dir/"source-settings.json"
        self.settings={"automatic":False,"interval_hours":6}
        try:
            saved=json.loads(self.settings_path.read_text(encoding="utf-8"))
            if isinstance(saved,dict):
                self.settings["automatic"]=saved.get("automatic") is True
                self.settings["interval_hours"]=max(1,min(168,float(saved.get("interval_hours",6))))
        except (OSError,ValueError,TypeError):pass
        self.sync=WikiSynchronizer(self.cache,self.grant_path)
        self.thread=None;self.cancel=threading.Event();self.closed=False
        self.next_run=0;self.status="尚未提供授权记录，自动同步未启用"
        try:SourceGrant.load(self.grant_path);self.status="来源已配置，等待同步"
        except SourceError:self.settings["automatic"]=False
        if self.cache.outdated_titles():self.rebuild_cached()

    @property
    def running(self):return self.thread is not None and self.thread.is_alive()

    def install_grant(self,path):
        if self.running:raise SourceError("请先停止当前同步，再更换授权记录。")
        SourceGrant.load(path)
        raw=Path(path).read_bytes()
        if len(raw)>65536:raise SourceError("授权记录过大。")
        temporary=self.grant_path.with_suffix(".tmp");temporary.write_bytes(raw);temporary.replace(self.grant_path)
        self.status="授权范围已载入；该记录需以实际站方许可为依据"

    def configure(self,automatic,hours=6):
        if automatic:SourceGrant.load(self.grant_path)
        self.settings={"automatic":bool(automatic),"interval_hours":max(1,min(168,float(hours)))}
        self.settings_path.write_text(json.dumps(self.settings),encoding="utf-8")
        self.next_run=0

    def start(self):
        if self.closed or self.running:return
        SourceGrant.load(self.grant_path)  # Validate on UI thread before starting.
        self._launch(self.sync,'正在同步来源目录与修订')

    def import_export(self,path):
        if self.closed or self.running:raise SourceError('请先停止当前同步，再导入导出包。')
        SourceGrant.load(self.grant_path)
        from source_export import MediaWikiExportSource
        sync=WikiSynchronizer(self.cache,self.grant_path,
            lambda grant:MediaWikiExportSource(path,grant,self.data_dir/'imports',self.cancel))
        self._launch(sync,'正在验证本地导出包，验证通过后进入待审核区')

    def rebuild_cached(self):
        if self.closed or self.running:raise SourceError('请先停止当前来源处理。')
        self._launch(LocalProjectionRebuild(self.cache),'正在重新整理本地原文；不请求网站，新结果需重新审核')

    def _launch(self,synchronizer,status):
        self.cancel=threading.Event();cancel=self.cancel
        self.status=status
        def emit(event):
            if event.get("kind")=="status":self.status=event["text"]
            self.callback(event)
        def work():
            try:
                run=synchronizer.run(cancel,emit)
                if run.get('input_kind')=='local_projection_rebuild':
                    self.status=f"本地原文已重新整理 {run['reparsed']} 页；新结果需重新审核，本轮未请求网站"
                else:self.status=f"本轮{ '完成' if run['status']=='success' else '存在缺口' }：更新 {run['fetched']} 页，未变化 {run['unchanged']} 页"
            except InterruptedError:self.status="同步已停止，已缓存页面可在下次复用"
            except AccessDenied as error:
                self.settings["automatic"]=False
                try:self.settings_path.write_text(json.dumps(self.settings),encoding="utf-8")
                except OSError:pass
                self.status=str(error)+" 自动同步已关闭。"
            except SourceError as error:self.status=str(error)
            except Exception:self.status="同步未完成，已保留缓存；请检查来源状态"
            finally:
                if not isinstance(synchronizer,LocalProjectionRebuild):
                    self.next_run=time.monotonic()+self.settings["interval_hours"]*3600
                emit({"kind":"finished","text":self.status})
        self.thread=threading.Thread(target=work,daemon=True,name="story-source-sync");self.thread.start()

    def tick(self):
        if not self.closed and self.settings["automatic"] and not self.running and time.monotonic()>=self.next_run:
            try:self.start()
            except SourceError as error:
                self.settings["automatic"]=False;self.status=str(error)
                self.callback({"kind":"status","text":self.status})

    def stop(self):self.cancel.set()

    def close(self):
        self.closed=True;self.stop()
