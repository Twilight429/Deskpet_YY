"""Read-only views of prepared transcript snapshots. Never publishes materials."""
import json
from pathlib import Path
from transcript_branches import flow_key,option_target

MAX_BYTES = 256 * 1024 * 1024


def text_of(item):
    value = item.get('text')
    if isinstance(value, str) and value.strip():
        return value
    localized = item.get('texts')
    if isinstance(localized, dict):
        return next((localized[key] for key in ('zh-Hans', 'zh-CN', 'zh')
                     if isinstance(localized.get(key), str)), '')
    return ''


def load_preview(path):
    rows, seen = [], set()
    with Path(path).open('rb') as source:
        consumed = 0
        number = 0
        while True:
            line = source.readline(MAX_BYTES - consumed + 1)
            if not line:
                break
            number += 1
            consumed += len(line)
            if consumed > MAX_BYTES or number > 50000:
                raise ValueError('预览文件过大，请按任务分包。')
            if not line.strip():
                continue
            row = json.loads(line)
            if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                    or row['id'] in seen or not isinstance(row.get('chapter_raw'), dict)
                    or row.get('reviewed') is not False or row.get('eligible_for_model') is not False):
                raise ValueError(f'第 {number} 行不是有效的待审章节预览。')
            if (type(row.get('chapter_index')) is not int or row['chapter_index'] < 0
                    or any(not isinstance(row.get(key), str) for key in
                           ('story_name', 'story_id', 'quest_id', 'source_url'))):
                raise ValueError(f'第 {number} 行缺少有效的章节或来源信息。')
            chapter = row['chapter_raw']
            dialogues = chapter.get('dialogues', [])
            if not isinstance(dialogues, list) or any(
                    not isinstance(d, dict) or not isinstance(d.get('options', []), list)
                    or any(not isinstance(o, dict) for o in d.get('options', [])) for d in dialogues):
                raise ValueError(f'第 {number} 行的对话或选项结构无效。')
            seen.add(row['id'])
            rows.append(row)
    return rows


def chapter_title(row):
    return str(row['chapter_raw'].get('title') or f"章节 {row.get('chapter_index', 0) + 1}")


def searchable(row):
    chapter = row['chapter_raw']
    parts = [str(row.get('story_name', '')), str(row.get('story_id', '')), chapter_title(row)]
    for dialogue in chapter.get('dialogues', []):
        parts.extend((str(dialogue.get('speaker', '')), text_of(dialogue)))
        parts.extend(text_of(option) for option in dialogue.get('options', []))
    return '\n'.join(parts).casefold()


def render_chapter(row):
    chapter = row['chapter_raw']
    mapping = {'candidate': '仅有名称匹配候选', 'ambiguous': '有多个任务候选', 'unmatched': '尚无任务对应'}.get(row.get('mapping_status'), '待核对')
    lines = [f"{row.get('story_name', '')} / {chapter_title(row)}",
             '待审资料 · 仅供整理，不进入对话或语音',
             f"任务对应：{mapping}",
             f"来源：{row.get('source_url', '')}",
             f"故事编号：{row.get('story_id', '')} · 任务编号：{row.get('quest_id', '')}",
             f"章节视图：{row.get('chapter_source', '未注明')}（不同视图的章节编号不通用）",
             f"来源修订：{row.get('source_revision', 'unknown')} · 来源数据版本：{row.get('source_version', 'unknown')}",
             f"站点核查标记：{'是' if row.get('arrangedComplete') is True else '否' if row.get('arrangedComplete') is False else '未知'}；顺序风险计数：{row.get('flowOrderRiskCount') if row.get('flowOrderRiskCount') is not None else '未知'}",
             '以下保留来源排列。选项是备选分支，跳转编号不代表已经发生的事件。', '']
    if chapter.get('flows'):
        lines.append('章节流程：' + json.dumps(chapter['flows'], ensure_ascii=False))
    for dialogue in chapter.get('dialogues', []):
        speaker = dialogue.get('speaker') or '未注明说话人'
        lines.extend([f"[{dialogue.get('id', '?')}] {speaker}：{text_of(dialogue)}"])
        if type(dialogue.get('talkId')) is int:
            scope=flow_key(dialogue)
            label=(f'{scope[0]} / {scope[1]}/{scope[2]}' if scope else '流程未明')
            lines.append(f'  流程内对白编号：{dialogue["talkId"]} · {label}')
        if dialogue.get('jumpToId') is not None:
            lines.append('  跳转目标：' + str(dialogue['jumpToId']))
        for index, option in enumerate(dialogue.get('options', []), 1):
            lines.append(f"  备选 {index}：{text_of(option)}")
            try:
                target=option_target(option)
                if target is not None:
                    lines.append('    跳转目标：' + str(target) + '（当前流程内的对白编号，未确认选择）')
                elif isinstance(option.get('branchOutcome'),dict):
                    lines.append('    分支后果：' + str(option['branchOutcome'].get('type','未知')) + '（未解析为对白跳转）')
            except ValueError:
                lines.append('    跳转字段冲突或无效，待核对')
        if dialogue.get('sourcePath'):
            lines.append('  原文位置：' + str(dialogue['sourcePath']))
    if not chapter.get('dialogues'):
        lines.append('本章节没有可展示的对话，需对照完整原始数据。')
    return '\n'.join(lines)
