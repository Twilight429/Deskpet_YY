"""Native synchronization coverage and explicit, progress-mapped review."""
import tkinter as tk
from tkinter import ttk,filedialog,messagebox

from source_sync import SourceGrant,SourceError
from source_parser import PARSER_VERSION


def open_source_window(app):
    controller=app.sources;cache=controller.cache
    win=tk.Toplevel(app.root);win.title("剧情来源 · 同步与覆盖");win.geometry("720x570");win.minsize(700,540)
    win.attributes("-topmost",app.topmost)
    frame=ttk.Frame(win,padding=14);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="按授权范围更新目录、修订和缓存；新内容需审核后才进入对话。").pack(anchor="w")
    status=tk.StringVar();ttk.Label(frame,textvariable=status,wraplength=680).pack(anchor="w",pady=8)
    coverage=tk.StringVar();ttk.Label(frame,textvariable=coverage,wraplength=680).pack(anchor="w",pady=8)
    ttk.Label(frame,text="全游戏覆盖尚未验收。分类目录遍历完成不等于已取得全部任务剧情。",wraplength=680).pack(anchor="w",pady=8)
    row=ttk.Frame(frame);row.pack(fill="x",pady=8)
    def safe(fn):
        try:fn();refresh()
        except (SourceError,ValueError,OSError) as error:messagebox.showinfo("剧情来源",str(error),parent=win)
    def load_grant():
        path=filedialog.askopenfilename(parent=win,title="导入以实际站方许可为依据的授权范围记录",filetypes=[("授权记录","*.json")])
        if path:controller.install_grant(path)
    ttk.Button(row,text="导入授权范围记录",command=lambda:safe(load_grant)).pack(side="left")
    start=ttk.Button(row,text="立即同步",command=lambda:safe(controller.start));start.pack(side="left",padx=6)
    stop=ttk.Button(row,text="停止同步",command=controller.stop);stop.pack(side="left")
    ttk.Button(row,text="审核待入库片段",command=lambda:open_review_window(app)).pack(side="right")
    def load_export():
        path=filedialog.askopenfilename(parent=win,title="导入已获准用于检索与模型上下文的鸣潮灰机 XML",filetypes=[('MediaWiki XML','*.xml')])
        if path:controller.import_export(path)
    local_row=ttk.Frame(frame);local_row.pack(fill='x',pady=4)
    import_xml=ttk.Button(local_row,text="导入已获准的 XML 导出包",command=lambda:safe(load_export));import_xml.pack(side='left')
    rebuild=ttk.Button(local_row,text="重新整理本地原文",command=lambda:safe(controller.rebuild_cached));rebuild.pack(side='left',padx=6)
    from transcript_window import open_transcript_window
    ttk.Button(local_row,text='整理者：补充剧情预览',command=lambda:open_transcript_window(app)).pack(side='left')
    automatic=tk.BooleanVar(value=controller.settings["automatic"])
    hours=tk.StringVar(value=str(controller.settings["interval_hours"]))
    options=ttk.Frame(frame);options.pack(fill="x",pady=8)
    ttk.Checkbutton(options,text="桌宠运行期间定时同步",variable=automatic).pack(side="left")
    ttk.Label(options,text="间隔（小时）").pack(side="left",padx=8)
    ttk.Combobox(options,textvariable=hours,values=[1,6,12,24,72,168],width=5,state="readonly").pack(side="left")
    def save():
        try:controller.configure(automatic.get(),float(hours.get()))
        except (SourceError,ValueError,OSError):automatic.set(controller.settings["automatic"]);raise
    ttk.Button(options,text="保存",command=lambda:safe(save)).pack(side="left",padx=8)
    ttk.Separator(frame).pack(fill="x",pady=10)
    ttk.Label(frame,text="没有授权时不会发起批量请求。授权范围记录只记录已有许可，不能代替站方许可。\n已有的本地 JSON 素材包仍可从剧情素材窗口导入。",wraplength=680).pack(anchor="w")
    report_box=ttk.Frame(frame);report_box.pack(fill='both',expand=True,pady=10)
    report=tk.Text(report_box,height=7,wrap="word");report.pack(side='left',fill="both",expand=True)
    scrollbar=ttk.Scrollbar(report_box,orient='vertical',command=report.yview);scrollbar.pack(side='right',fill='y')
    report.configure(yscrollcommand=scrollbar.set)
    last_report=None
    def refresh():
        nonlocal last_report
        status.set(controller.status)
        current=cache.coverage()
        coverage.set(f"缓存页面：{sum(current['pages'].values())} · 活跃片段：{current['active_chunks']} · 已审核：{current['reviewed_mapped_chunks']} · 待审核：{current['pending_chunks']} · 已排除：{current['excluded_chunks']}")
        try:SourceGrant.load(controller.grant_path);allowed=True
        except SourceError:allowed=False
        start.configure(state="normal" if allowed and not controller.running else "disabled")
        import_xml.configure(state="normal" if allowed and not controller.running else "disabled")
        rebuild.configure(state='disabled' if controller.running else 'normal')
        stop.configure(state="normal" if controller.running else "disabled")
        run=current['last_run']
        labels={'success':'本轮完成','partial':'本轮存在缺口','error':'同步出错','cancelled':'已停止','running':'进行中'}
        origin={'local_mediawiki_xml':'本地 XML 导出包（仅文件内范围）','mediawiki_api':'网站接口'}.get(run.get('input_kind'),'尚无有效输入记录')
        raw=(f"最近同步：{labels.get(run.get('status'),'尚未执行')}\n"
             f"输入来源：{origin}\n"
             f"目录遍历：{'已完成' if run.get('inventory_complete') else '未完成'}；本轮目录页数：{run.get('inventory_count',0)}\n"
             f"本轮更新：{run.get('fetched',0)}；未变化：{run.get('unchanged',0)}；跳过旧修订：{run.get('older_skipped',0)}；异常：{run.get('errors',0)}\n"
             f"缺失页面：{current['pages'].get('missing',0)}；读取异常：{current['pages'].get('error',0)}；无可提取正文：{current['pages_without_text']}\n"
             f"授权来源范围已全部校对：{'是' if current['source_scope_complete'] else '否'}\n"
             "全游戏剧情覆盖：待补齐授权素材与任务目录后另行验收。")
        if raw!=last_report:
            report.configure(state="normal");report.delete("1.0","end");report.insert("end",raw);report.configure(state="disabled");last_report=raw
    timer=None
    def poll():
        nonlocal timer
        refresh();timer=win.after(1000,poll)
    def close():
        if timer:win.after_cancel(timer)
        win.destroy()
    win.protocol("WM_DELETE_WINDOW",close);win.bind("<Escape>",lambda _:close());poll()
    return win


def open_review_window(app):
    cache=app.sources.cache
    win=tk.Toplevel(app.root);win.title("素材审核 · 可能包含后续剧情");win.geometry("850x650")
    frame=ttk.Frame(win,padding=12);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="此处展示来源中的未解锁内容，供素材整理者校对。玩家请使用普通检索窗口。",wraplength=810).pack(anchor="w")
    status=tk.StringVar(value="请选择片段阅读，并逐项确定揭晓任务；不要按整个人物页面批量开放。")
    ttk.Label(frame,textvariable=status,wraplength=810).pack(anchor="w",pady=6)
    tree=ttk.Treeview(frame,columns=("section","revision","review"),height=7,selectmode="browse")
    tree.heading("#0",text="来源页");tree.heading("section",text="小节");tree.heading("revision",text="修订");tree.heading("review",text="状态")
    tree.column("#0",width=220);tree.column("section",width=260);tree.column("revision",width=90);tree.column("review",width=90)
    tree.pack(fill="x")
    footer=ttk.Frame(frame);footer.pack(side="bottom",fill="x")
    details=tk.Text(frame,wrap="word",height=15);details.pack(fill="both",expand=True,pady=8)
    row=ttk.Frame(footer);row.pack(fill="x")
    ttk.Label(row,text="揭晓任务").pack(side="left")
    gate=tk.StringVar();picker=ttk.Combobox(row,textvariable=gate,state="readonly",width=48,values=[q["label"] for q in app.story.catalog["quests"]]);picker.pack(side="left",padx=8)
    chunks={};selected=None
    def refresh():
        nonlocal selected
        selected=None;chunks.clear();tree.delete(*tree.get_children())
        details.configure(state="normal");details.delete("1.0","end");details.configure(state="disabled");gate.set("")
        for item in cache.list_chunks():
            chunks[item['id']]=item
            label='待重新整理' if item['parser_version']!=PARSER_VERSION else '已审核' if item['reviewed'] else '待审核'
            tree.insert("","end",iid=item['id'],text=item['title'],values=(item['section'],item['revision'],label))
    def select(_=None):
        nonlocal selected
        if not tree.selection():return
        selected=chunks[tree.selection()[0]]
        details.configure(state="normal");details.delete("1.0","end")
        warning={'contains_templates':'包含未展开的模板，请对照来源核对',
                 'needs_database_fields':'部分字段来自未取得的物品数据库，当前文字不完整',
                 'needs_media_transcription':'正文含图片，需要先对照原图和文字',
                 'needs_reference_review':'脚注缺少定义或有冲突，请先核对引用来源',
                 'projected_templates':'已按已知模板提取文字，请对照来源核对；选项属于备选分支'}.get(selected['warning'],'请核对文本与揭晓位置')
        state_text='已确认有更新，等待新正文' if selected.get('source_state')=='stale' else (
            '来源核验未完成' if selected.get('source_state')!='ready' else '当前缓存')
        if selected['parser_version']!=PARSER_VERSION:state_text+='；需重新整理本地原文'
        details.insert("end",f"{selected['title']} / {selected['section']}\n修订：{selected['revision']} · {state_text} · {warning}\n\n{selected['text']}")
        published=next((m for m in cache.reviewed_materials() if m['id']==selected['id']),None)
        if published and published.get('required_tasks'):
            details.insert('1.0','同时需完成：'+'、'.join(app.story.quests[q]['label'] for q in published['required_tasks'])+'\n')
        details.configure(state="disabled")
        gate.set(app.story.quests.get(selected['gate'],{}).get('label',''))
    tree.bind("<<TreeviewSelect>>",select)
    def review():
        if selected is None:return
        key=next((q['id'] for q in app.story.catalog['quests'] if q['label']==gate.get()),None)
        try:
            cache.review(selected['id'],key,app.story,selected['revision'],expected_text=selected['text'])
            app.publish_sources();refresh();status.set("已校对并发布该片段；只有满足任务进度时才参与检索。")
        except (ValueError,OSError) as error:messagebox.showinfo("素材审核",str(error),parent=win)
    ttk.Button(row,text="确认校对并入库",command=review,style="Primary.TButton").pack(side="left")
    ttk.Button(footer,text="刷新片段列表",command=refresh).pack(anchor="w",pady=6)
    refresh();return win
