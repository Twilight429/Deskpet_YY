"""Deterministic retrieval planning; no persona training or model dependency."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

RULES = json.loads((Path(__file__).resolve().parent/"story_resources"/"retrieval_rules.json").read_text(encoding="utf-8"))

ENTITY_SOURCE=json.loads((Path(__file__).resolve().parent/'story_resources/retrieval_entities.json').read_text(encoding='utf-8'))
CHARACTER_NAME_EXCLUSIONS = {name: re.compile(pattern) for name, pattern in
                             RULES.get('character_name_exclusions', {}).items()}


def _entity_key(value):
    return re.sub(r'[^\w\u3400-\u9fff]','',canonicalize(value)).casefold()


def _mentions_character(name, text):
    excluded = CHARACTER_NAME_EXCLUSIONS.get(name)
    return name.casefold() in (excluded.sub('', text) if excluded else text).casefold()


@lru_cache(maxsize=256)
def mentioned_entities(question):
    text=_entity_key(question)
    return tuple(name for name in ENTITY_SOURCE['entities'] if _entity_key(name) in text)


def _topic_alternatives(text, topics, generic):
    """Recognize adjacent known choices; the rest of the query stays required."""
    matches = list(re.finditer(r'还是|或者|或是', text))
    if not matches:
        return []
    concrete={canonicalize(t) for t in topics
              if len(_entity_key(t))>1 and canonicalize(t) not in generic}
    groups=[]
    for match in matches:
        left=text[:match.start()].rstrip(' ，、,')
        right=text[match.end():].lstrip(' ，、,')
        before=[t for t in concrete if left.endswith(t)]
        after=[t for t in concrete if right.startswith(t)]
        if before and after:
            a=max(before,key=len);b=max(after,key=len)
            if a!=b:groups.append({a,b})
    return groups


def topic_supported(question,item,people,topics=()):
    """Require user-mentioned known entities in evidence, not just one person.

    The lexicon contains public page names only; neither locked text nor names
    absent from the user's question are added to model context. This is not
    general semantic understanding or proof that an excerpt answers a question.
    """
    text=canonicalize(question)
    entities = mentioned_entities(question)
    named = {person for person in people if _mentions_character(person, text)}
    # Reviewed material tags also cover concrete event terms with no wiki page
    # of their own. Only terms already in the question participate; locked
    # evidence and metadata are never appended to model input.
    source_text = ' '.join([item['text'], item.get('title', ''), item.get('section', ''),
                            *item.get('terms', []), *item.get('characters', [])])
    body = _entity_key(source_text)
    if not all(_entity_key(name) in body for name in entities):
        return False
    if not all(_mentions_character(name, source_text) if name in CHARACTER_NAME_EXCLUSIONS
               else _entity_key(name) in body for name in named):
        return False
    generic_topics={canonicalize(term) for term in RULES.get('generic_topic_terms',[])}
    alternatives=_topic_alternatives(text,topics,generic_topics)
    for topic in topics:
        if len(_entity_key(topic))<=1 or canonicalize(topic) not in text:continue
        if canonicalize(topic) in generic_topics:continue
        if _entity_key(topic) in body:continue
        if any(canonicalize(topic) in group and any(_entity_key(t) in body for t in group)
               for group in alternatives):continue
        # Sharing a task is not evidence that this excerpt covers a concrete
        # object or event. Ordinary descriptive terms are explicitly exempted
        # above; concrete topics (or an explicit alternative) must occur in metadata
        # or text itself, even when both excerpts have the same progress gate.
        return False
    return True


@lru_cache(maxsize=4096)
def canonicalize(text):
    text = unicodedata.normalize("NFKC", text)
    for canonical, variants in RULES["aliases"].items():
        for variant in sorted(variants, key=len, reverse=True):
            text = re.sub(re.escape(variant), canonical, text, flags=re.I)
    return text


def plan(question, eligible, subtitles=(), history=()):
    """Select an explicit referent first; latest subtitles/user context can resolve one.

    Decisions mean evidence availability, not a factual answer or player emotion diagnosis.
    """
    text = canonicalize(question)
    anchors = set()
    people_anchors=set()
    for item in eligible:
        if '漂泊者' in item['characters']:
            anchors.add('漂泊者')
        people_anchors.update(person for person in item['characters'] if person and person!='漂泊者')
        anchors.update(x for x in item["terms"] if len(x)>1)

    def mentions(value):
        return {word for word in anchors if word.lower() in value.lower()} | {
            person for person in people_anchors if _mentions_character(person, value)
        }

    explicit = mentions(text)
    vague_emotion = re.search(RULES["emotion_pattern"], text)
    referential = re.search(RULES["reference_pattern"], text)
    supports = []
    if vague_emotion and not explicit and not referential:
        return {"mode":"empathy", "query":text, "reason":"玩家只表达感受，不自动将此前剧情当作其原因。"}
    # Prefer the newest subtitle/user utterance that has a recognized referent.
    if not explicit and (referential or vague_emotion):
        candidates=[]
        for subtitle in reversed(subtitles):
            value=canonicalize(subtitle['text']);speaker=canonicalize(subtitle.get('speaker',''))
            if speaker in people_anchors and not any(_mentions_character(person, value) for person in people_anchors):
                value=speaker+'：'+value
            candidates.append(value)
        candidates += [h["text"] for h in reversed(history) if h.get("role")=="user"]
        for value in candidates:
            value = canonicalize(value)
            if mentions(value):
                people={person for person in people_anchors if _mentions_character(person, value)}
                if re.match(r"^(他|她)(?!们)",text) and len(people)>1:
                    return {"mode":"clarify", "query":text, "reason":"近期片段涉及多个人物，单数指代仍不明确，请补充名字。"}
                supports = [value]
                break
    if not explicit and not supports:
        if vague_emotion:
            return {"mode":"empathy", "query":text, "reason":"玩家表达感受，但没有明确剧情指向，无需强行配素材。"}
        if referential:
            return {"mode":"clarify", "query":text, "reason":"人物或事件指代不明，请玩家补充对象。"}
    facets = [name for name, pattern in RULES["required_facets"].items() if re.search(pattern, text)]
    return {"mode":"search", "query":text+" "+" ".join(supports), "facets":facets,
            "reason":"结合显式关注点与近期上下文查找资料。"}
