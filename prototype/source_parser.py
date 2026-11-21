"""Conservative MediaWiki section extraction; extracted content stays unreviewed."""
import hashlib
import html
import re

from wiki_projection import PARSER_VERSION, Projection


def _clean(value):
    # Notes can contain story explanations; retain their text for review.
    value=re.sub(r"<ref\b[^>]*/>","",value,flags=re.I)
    value=re.sub(r"<ref\b[^>]*>(.*?)</ref>",r"（注：\1）",value,flags=re.S|re.I)
    # Galleries contain media filenames rather than continuous narrative.
    value=re.sub(r"<gallery\b[^>]*>.*?</gallery>","",value,flags=re.S|re.I)
    def links(text):
        out=[]; i=0
        while i<len(text):
            start=text.find("[[",i)
            if start<0: out.append(text[i:]); break
            out.append(text[i:start]); j=start+2; depth=1
            while j<len(text) and depth:
                if text.startswith("[[",j): depth+=1; j+=2
                elif text.startswith("]]",j): depth-=1; j+=2
                else: j+=1
            if depth: out.append(text[start:]); break
            body=text[start+2:j-2]; target=body.split("|",1)[0].strip()
            if not re.match(r"^(?:文件|File|Image|分类|Category)\s*:",target,re.I):
                out.append(links(body.split("|",1)[1] if "|" in body else target))
            i=j
        return "".join(out)
    value=links(value)
    value=re.sub(r"\[https?://[^\s\]]+(?:\s+([^\]]*))?\]",lambda m:m[1] or "",value)
    value=re.sub(r"<br\s*/?>|</(?:p|div|li|tr|blockquote)\s*>","\n",value,flags=re.I)
    value=re.sub(r"</?[A-Za-z][^>]*>","",value)
    value=value.replace("'''","").replace("''","")
    value=html.unescape(value)
    value="\n".join(line.strip() for line in value.splitlines()
                    if line.strip() and not re.fullmatch(r"(?:__[A-Z]+__\s*)+",line.strip()))
    if re.fullmatch(r"[（(\s]*待补充[）)\s。]*",value): return ""
    return value


def readable(wikitext,title=""):
    projection=Projection(wikitext,title)
    return projection.restore(_clean(projection.text))


def split_sections(page_id,title,wikitext):
    # Expand known wrappers before detecting headings: Hide can contain sections.
    projection=Projection(wikitext,title)
    parts=[];stack=[];body=[];occurrences={}
    def flush():
        cleaned=_clean("\n".join(body))
        if not cleaned:return
        warning="contains_templates" if "{{" in cleaned else "needs_reference_review" if projection.unresolved_references else (
            "projected_templates" if projection.projected else "needs_progress_review")
        gaps={kind for token,kind in projection.gaps.items() if token in cleaned}
        if warning!='contains_templates' and gaps:
            warning='needs_media_transcription' if 'needs_media_transcription' in gaps else 'needs_database_fields'
        text=projection.restore(cleaned)
        path=" / ".join(name for _,name in stack) or "简介"
        occurrences[path]=occurrences.get(path,0)+1
        key=hashlib.sha256((path+":"+str(occurrences[path])).encode()).hexdigest()[:18]
        # Keep paragraph-sized pieces bounded without losing long sections.
        for offset in range(0,len(text),3000):
            parts.append({"id":f"huiji-{page_id}-{key}-{offset//3000}","title":title,"section":path,
                          "text":text[offset:offset+3000],"reviewed":False,
                          "parse_warning":warning})
    for line in projection.text.splitlines():
        match=re.match(r"^(={2,6})\s*(.*?)\s*\1\s*$",line)
        if match:
            flush();body=[]
            level=len(match[1]);name=projection.restore(_clean(match[2]))
            stack=[entry for entry in stack if entry[0]<level]
            stack.append((level,name))
        else:body.append(line)
    flush()
    return parts
