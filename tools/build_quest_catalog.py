"""Build a traceable task menu from local verified exports; no network or publishing."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'prototype'))
from quest_catalog import build_catalog
from prepare_wiki_corpus import prepare


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exports',type=Path,nargs='+')
    parser.add_argument('--candidates',type=Path,required=True)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--extra-title',action='append',default=[])
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    pages,*_=prepare(args.exports)
    candidates=json.loads(args.candidates.read_text(encoding='utf-8'))
    baseline=json.loads(args.baseline.read_text(encoding='utf-8'))
    catalog,report=build_catalog(pages,candidates,baseline,args.extra_title)
    args.output.mkdir(exist_ok=False,parents=True)
    for name,data in (('quests.json',catalog),('report.json',report)):
        (args.output/name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({key:value for key,value in report.items() if key!='relations'},ensure_ascii=True))


if __name__=='__main__':main()
