"""Match recently observed subtitle text to one scene in a local dialogue index."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import gzip
import json
import re
import unicodedata


INDEX_NAME = "ocr-scene-index.json.gz"
CURRENT_SCENE = re.compile(r"^(?:(?:刚才|刚刚|方才)(?:这段)?|这(?:一)?段|这一幕|这(?:几)?句|这(?:里|是(?:哪|什么))|(?:当前|现在|眼下)(?:的)?(?:剧情|场景)?)")
SCENE_QUESTION = re.compile(r"谁.{0,6}(?:说话|说的|在说|开口)|(?:说|讲|谈|聊|讨论)(?:了|的是|的)?什么|发生了?什么|(?:哪|什么)(?:一)?(?:段|幕|场|剧情|任务|场景)|怎么理解|什么意思|(?:这段|这一幕|当前剧情).{0,7}(?:讲什么|说什么|到哪|是什么)")


def is_scene_question(question):
    question = re.sub(r"^\s*(?:秧秧[，,:：]\s*)?(?:请问\s*)?", "", question)
    return bool(CURRENT_SCENE.match(question) and SCENE_QUESTION.search(question))


def dialogue_key(text):
    return re.sub(r"[^\u3400-\u9fffA-Z0-9]", "", unicodedata.normalize("NFKC", text).upper())


def _bigrams(text):
    return {text[i:i+2] for i in range(len(text)-1)}


@dataclass(frozen=True)
class SceneMatch:
    story_id: str
    chapter_sha256: str
    title: str
    line_indices: frozenset
    subtitle_indices: tuple


class SceneLocator:
    def __init__(self, scenes):
        self.scenes = scenes
        self.lines = []
        self.postings = defaultdict(list)
        for scene_index, (_, _, _, lines) in enumerate(scenes):
            for index, body in lines:
                for gram in _bigrams(body):
                    self.postings[gram].append(len(self.lines))
                self.lines.append((scene_index, index, body))

    def _best_line(self, text):
        votes = Counter(position for gram in _bigrams(text) for position in self.postings.get(gram, ()))
        candidates = {}
        for position, shared in votes.most_common(80):
            if shared < 3:
                break
            scene, line, body = self.lines[position]
            aligned = sum(block.size for block in SequenceMatcher(None, text, body, autojunk=False).get_matching_blocks())
            ratio = 2 * aligned / (len(text) + len(body))
            contained = (12 <= len(text) <= len(body) and aligned / len(text) >= .87
                         and aligned / len(body) >= .40)
            if aligned < 7 or (ratio < .77 and not contained):
                continue
            score = max(ratio, .85 * aligned / len(text) if contained else 0)
            if score > candidates.get(scene, (0, 0))[0]:
                candidates[scene] = (score, line)
        ranked = sorted(candidates.items(), key=lambda candidate: candidate[1][0], reverse=True)
        if not ranked or (len(ranked) > 1 and ranked[0][1][0] - ranked[1][1][0] < .06):
            return None
        scene, (_, line) = ranked[0]
        return scene, line

    def locate(self, subtitles):
        """Require two different lines in the newest ordered run of one scene."""
        chosen = None
        matched_lines = set()
        matched_subtitles = []
        next_line = None
        for i in range(len(subtitles) - 1, -1, -1):
            body = dialogue_key(subtitles[i]["text"])
            if len(body) < 7 or not re.search(r"[\u3400-\u9fff]", body):
                continue
            candidate = self._best_line(body)
            if candidate is None:
                break
            scene, line = candidate
            if chosen is None:
                chosen = scene
            if scene != chosen or (next_line is not None and line > next_line):
                break
            next_line = line
            matched_lines.add(line)
            matched_subtitles.append(i)
        if chosen is None or len(matched_lines) < 2:
            return None
        story, fingerprint, title, _ = self.scenes[chosen]
        return SceneMatch(story, fingerprint, title, frozenset(matched_lines), tuple(reversed(matched_subtitles)))


@lru_cache(maxsize=2)
def _read_index(path, signature):
    with gzip.open(path, "rt", encoding="utf-8") as source:
        payload = json.load(source)
    if payload["schema_version"] != 1:
        raise ValueError("Unsupported dialogue index version")
    return SceneLocator(payload["scenes"])


def load_scene_locator(path):
    try:
        stat = path.stat()
        return _read_index(path, (stat.st_mtime_ns, stat.st_size))
    except (OSError, EOFError, ValueError, TypeError, KeyError):
        return None


def scene_evidence_overlap(material, match):
    covered = set()
    sources = material.get("source_evidence")
    for source in sources if isinstance(sources, list) else ():
        if (isinstance(source, dict) and source.get("story_id") == match.story_id
                and source.get("chapter_field") == "displayChapters"
                and source.get("chapter_sha256") == match.chapter_sha256):
            indices = source.get("body_indices")
            if isinstance(indices, list):
                covered.update(index for index in indices if type(index) is int)
    if (material.get("source_story_id") == match.story_id and material.get("source_chapter_field") == "displayChapters"
            and material.get("source_chapter_sha256") == match.chapter_sha256):
        indices = material.get("source_dialogue_indices")
        if isinstance(indices, list):
            covered.update(index for index in indices if type(index) is int)
    return len(covered & match.line_indices)
