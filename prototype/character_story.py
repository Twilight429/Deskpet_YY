"""Curated character recaps and their explicit chat requests."""
from pathlib import Path
import json
import re


TIMELINES = json.loads((Path(__file__).parent / "story_resources" / "character_timelines.json").read_bytes())
CHARACTERS = {"秧秧": "秧秧", "yangyang": "秧秧", "爱弥斯": "爱弥斯", "aemeath": "爱弥斯"}
NAME = "(?P<name>" + "|".join(CHARACTERS) + ")"
TOPIC = r"(?:人物)?(?:剧情|故事|经历|回顾|时间线|剧情线|成长轨迹|成长线|角色弧光)"
RECAP_REQUEST = re.compile(
    r"(?:(?:请|能不能|可以)(?:帮我)?|帮我|我想)?(?:(?:按|根据)(?:我(?:的|现在的)?)?(?:主线|剧情)?进度)?(?:给我)?"
    r"(?:看看|聊聊|说说|讲讲|回顾|梳理|串起?|总结|整理)?(?:一下)?(?:把)?"
    + NAME
    + r"(?:从出场到现在|从初遇到现在|到目前为止|一路走来|一路)?"
    + rf"(?:(?:的?跨章节)?的?{TOPIC}(?:串起来|串一下|回顾(?:一下)?)?|(?:都)?(?:经历了什么|发生了什么|走到了哪一步|有什么变化))"
    + r"(?:吧|吗|呢)?",
    re.IGNORECASE,
)


def recap_character(text):
    def match_request(request):
        return RECAP_REQUEST.fullmatch(re.sub(r"[\s，,:：。？！?!]+", "", request))

    match = match_request(text) or match_request(re.sub(r"^\s*秧秧\s*[,，:：]", "", text))
    return CHARACTERS[match["name"].lower()] if match else None


def recap_text(character, events):
    if not events:
        return f"你确认过的进度里，暂时没有可回顾的{character}剧情。可以在设置里选择你实际完成的任务。"
    intro = f"按你确认的剧情，我把{character}的经历串起来了。"
    return "\n\n".join([intro, *(event["summary"] for event in events)])
