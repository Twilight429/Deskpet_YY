"""Download only the official v4 inference assets; never uploads user data."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import time
import urllib.request
import urllib.parse
import zipfile

BASE = Path(__file__).resolve().parent
REPO = BASE / "runtime" / "GPT-SoVITS"
TARGET = REPO / "GPT_SoVITS" / "pretrained_models"
USER_AGENT = "EchoCompanion-local-setup/1.0"


def request_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req,timeout=90) as r:return json.load(r)


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(8*1024*1024),b""):h.update(chunk)
    return h.hexdigest()


def download(url,path,size=None,sha=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists() and (size is None or path.stat().st_size==size) and (sha is None or digest(path)==sha):
        print("Ready:",path.name,flush=True);return
    temp=path.with_suffix(path.suffix+".part")
    for attempt in range(4):
        try:
            offset=temp.stat().st_size if temp.exists() else 0
            headers={"User-Agent":USER_AGENT}
            if offset:headers["Range"]=f"bytes={offset}-"
            req=urllib.request.Request(url,headers=headers)
            with urllib.request.urlopen(req,timeout=120) as r:
                resume=offset and r.status==206
                done=offset if resume else 0
                report=done//(100*1024*1024)
                with temp.open("ab" if resume else "wb") as f:
                    while True:
                        block=r.read(1024*1024)
                        if not block:break
                        f.write(block);done+=len(block)
                        current=done//(100*1024*1024)
                        if current>report:print(f"{path.name}: {done//1048576} MiB",flush=True);report=current
            if size is not None and temp.stat().st_size!=size:raise IOError("Incomplete download")
            if sha is not None and digest(temp)!=sha:raise IOError("SHA256 verification failed")
            temp.replace(path);print("Downloaded:",path.name,flush=True);return
        except Exception as e:
            print(f"Retry {attempt+1} {path.name}: {e}",flush=True)
            if attempt==3:raise
            time.sleep(2+attempt*2)


def main():
    # Reuse the reviewed revision instead of silently following the latest model release.
    manifest=json.loads((BASE/"model-download-manifest.json").read_text(encoding="utf-8"))
    repo=manifest["repository"]
    revision=manifest["revision"]
    wanted=manifest["files"]
    def one(item):
        url=f"https://huggingface.co/{repo}/resolve/{revision}/"+urllib.parse.quote(item["path"],safe="/")
        download(url,TARGET/item["path"],item.get("size"),item.get("lfs",{}).get("oid"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(one,wanted))
    g2pw_info=manifest["g2pw"]
    text_root=REPO/"GPT_SoVITS"/"text"
    def ready(item):
        path=text_root/item["path"]
        return path.is_file() and path.stat().st_size==item["size"] and digest(path)==item["sha256"]
    if all(ready(item) for item in g2pw_info["files"]):
        print("G2PW already verified; no archive download needed.",flush=True)
        return
    g2pw=BASE/"runtime"/"G2PWModel.zip"
    download(g2pw_info["url"],g2pw,g2pw_info["size"],g2pw_info["sha256"])
    with zipfile.ZipFile(g2pw) as archive:
        for item in g2pw_info["files"]:
            relative=Path(item["path"])
            if ".." in relative.parts or relative.is_absolute() or ":" in item["path"]:
                raise ValueError("Unsafe archive path")
            archive.extract(item["path"],text_root)
    if not all(ready(item) for item in g2pw_info["files"]):
        raise IOError("G2PW extracted file verification failed")
    # The verified extracted files are sufficient for runtime; keep no duplicate archive.
    g2pw.unlink()
    print("All official inference models downloaded and verified.",flush=True)


if __name__=="__main__":main()
