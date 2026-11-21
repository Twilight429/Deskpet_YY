"""Small, public read-only Huiji availability probe; no bulk synchronization."""
from __future__ import annotations
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

ORIGIN = 'https://wuwa.huijiwiki.com'
OUTPUT = Path(__file__).resolve().parents[1] / 'prototype' / 'data' / 'source-probes'
LIMIT = 2 * 1024 * 1024
INTERVAL = 2.0
USER_AGENT = 'DeskpetYY-source-probe/0.1 (public read-only availability test)'
PUBLIC_HEADERS = ('server', 'date', 'cf-ray', 'cf-mitigated', 'cf-cache-status',
                  'retry-after', 'content-type')


def response_diagnostic(status, headers, data, oversized=False):
    """Classify evidence without copying cookies, credentials or challenge tokens."""
    public = {name: str(headers.get(name, headers.get(name.title(), '')))[:256]
              for name in PUBLIC_HEADERS}
    public = {name: value for name, value in public.items() if value}
    # Header mappings from HTTP and our offline fixtures may differ in casing.
    for key, value in headers.items():
        if key.lower() in PUBLIC_HEADERS:
            public[key.lower()] = str(value)[:256]
    sample = data[:65536].decode('utf-8', errors='replace')
    challenge = (public.get('cf-mitigated', '').lower() == 'challenge'
                 or bool(re.search(r'challenge-platform|cf_chl|cf-chl', sample, re.I)))
    parsed = None
    try:
        parsed = json.loads(data) if not oversized else None
    except (ValueError, UnicodeDecodeError):
        pass
    if oversized:
        kind = 'response_too_large'
    elif challenge:
        kind = 'edge_challenge'
    elif status == 429:
        kind = 'rate_limited'
    elif status in (401, 403):
        kind = 'access_denied'
    elif status != 200:
        kind = 'http_error'
    elif isinstance(parsed, dict) and 'error' in parsed:
        kind = 'mediawiki_error'
    elif isinstance(parsed, dict):
        kind = 'json_ok'
    else:
        kind = 'unexpected_body'
    result = {'classification': kind, 'public_headers': public}
    if isinstance(parsed, dict) and isinstance(parsed.get('error'), dict):
        code = parsed['error'].get('code')
        if isinstance(code, str):
            result['api_error_code'] = code[:100]
    return result

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

class Probe:
    def __init__(self, output=OUTPUT, opener=None, clock=time.monotonic, sleep=time.sleep, max_requests=3):
        self.output = Path(output)
        self.opener = opener or urllib.request.build_opener(NoRedirect())
        self.clock, self.sleep = clock, sleep
        self.last = None
        self.stopped = False
        self.max_requests=max_requests
        self.requests=0

    def request(self, name, params):
        if self.stopped:
            raise RuntimeError('Probe stopped after access denial or oversized response')
        if self.requests>=self.max_requests:raise RuntimeError('Public probe request limit reached')
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}',name):raise ValueError('Invalid probe record name')
        if params.get('action','query')!='query':raise ValueError('Only read-only query actions are allowed')
        if self.last is not None:
            delay = INTERVAL - (self.clock() - self.last)
            if delay > 0:
                self.sleep(delay)
        query = {'action': 'query', 'format': 'json', 'formatversion': '2', **params}
        url = ORIGIN + '/api.php?' + urllib.parse.urlencode(query)
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        record = {'name': name, 'url': url, 'at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
        self.last = self.clock()
        self.requests+=1
        try:
            try:
                response = self.opener.open(req, timeout=25)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                status = response.code
                data = response.read(LIMIT + 1)
                record.update(status=status, content_type=response.headers.get('Content-Type'))
                diagnostic_headers = response.headers
            oversized = len(data) > LIMIT
            if oversized:
                data = data[:LIMIT]
            record.update(bytes_saved=len(data), sha256=hashlib.sha256(data).hexdigest(), truncated=oversized)
            record.update(response_diagnostic(status, diagnostic_headers, data, oversized))
            self.stopped = oversized or status != 200
            parsed=None
            if not self.stopped:
                try:
                    parsed=json.loads(data)
                    record['json_object']=isinstance(parsed,dict)
                    if not isinstance(parsed,dict) or 'error' in parsed:self.stopped=True
                except (ValueError,UnicodeDecodeError):
                    record['json_object']=False;self.stopped=True
            self.output.mkdir(parents=True, exist_ok=True)
            (self.output / (name + '.response')).write_bytes(data)
            (self.output / (name + '.json')).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(record, ensure_ascii=False))
            if self.stopped or status != 200:
                return None
            return parsed
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            self.stopped = True
            record['error'] = type(error).__name__
            record['classification'] = 'network_error'
            self.output.mkdir(parents=True, exist_ok=True)
            (self.output / (name + '.json')).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(record, ensure_ascii=False))
            return None

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task-prefix', action='store_true', help='仅查询档案回顾/前缀的前 10 项，并读取首项修订')
    args = parser.parse_args(argv)
    # Each invocation has a unique folder and never overwrites previous evidence.
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    probe = Probe(OUTPUT / stamp)
    if args.task_prefix:
        result = probe.request('prefix', {'list': 'allpages', 'apprefix': '档案回顾/', 'aplimit': '10'})
        pages = (result or {}).get('query', {}).get('allpages', [])
        if pages and not probe.stopped:
            probe.request('prefix_revision', {'prop': 'revisions', 'pageids': str(pages[0]['pageid']), 'rvprop': 'ids|timestamp|content', 'rvslots': 'main'})
    else:
        requests = [
            ('siteinfo', {'meta': 'siteinfo'}),
            ('category', {'list': 'categorymembers', 'cmtitle': '分类:剧情梗概', 'cmtype': 'page|subcat', 'cmlimit': '10'}),
            ('revisions', {'prop': 'revisions', 'titles': '今汐/经历|安可/经历', 'rvprop': 'ids|timestamp|content', 'rvslots': 'main'}),
        ]
        for name, params in requests:
            if probe.stopped:
                break
            probe.request(name, params)
    return 1 if probe.stopped else 0

if __name__ == '__main__':
    raise SystemExit(main())
