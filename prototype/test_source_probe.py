"""Offline checks for the bounded public-source diagnostic, never a real wiki."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
import urllib.error

from tools.probe_huiji_source import LIMIT,Probe,response_diagnostic


class Response(io.BytesIO):
    code=200
    headers={'Content-Type':'application/json'}


class Clock:
    now=0
    def __init__(self):self.sleeps=[]
    def time(self):return self.now
    def sleep(self,seconds):self.sleeps.append(seconds);self.now+=seconds


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='source-probe-test-',dir=Path(__file__).parent)
        self.base=Path(self.temp.name);self.opener=Mock();self.clock=Clock()
        self.probe=Probe(self.base,self.opener,self.clock.time,self.clock.sleep)
        self.prints=redirect_stdout(io.StringIO());self.prints.__enter__()
    def tearDown(self):self.prints.__exit__(None,None,None);self.temp.cleanup()
    def test_success_records_hash_and_enforces_two_second_spacing(self):
        body=b'{"query":{}}';self.opener.open.side_effect=[Response(body),Response(body)]
        self.assertEqual(self.probe.request('one',{'meta':'siteinfo'}),{'query':{}})
        self.probe.request('two',{'meta':'siteinfo'})
        self.assertEqual(self.clock.sleeps,[2])
        record=json.loads((self.base/'one.json').read_text(encoding='utf-8'))
        self.assertEqual(record['sha256'],hashlib.sha256(body).hexdigest());self.assertEqual(record['status'],200)
    def test_access_denial_prevents_all_further_requests(self):
        self.opener.open.side_effect=urllib.error.HTTPError('test',403,'Forbidden',{'Content-Type':'text/html'},io.BytesIO(b'challenge'))
        self.assertIsNone(self.probe.request('first',{'meta':'siteinfo'}))
        with self.assertRaises(RuntimeError):self.probe.request('second',{'meta':'siteinfo'})
        self.opener.open.assert_called_once();self.assertTrue(self.probe.stopped)
    def test_oversized_response_is_marked_truncated(self):
        self.opener.open.return_value=Response(b'x'*(LIMIT+1));self.probe.request('large',{})
        record=json.loads((self.base/'large.json').read_text(encoding='utf-8'))
        self.assertTrue(record['truncated']);self.assertEqual((self.base/'large.response').stat().st_size,LIMIT)
        self.assertTrue(self.probe.stopped)
    def test_bounded_request_budget(self):
        self.opener.open.side_effect=[Response(b'{}') for _ in range(3)]
        for i in range(3):self.probe.request('sample'+str(i),{})
        with self.assertRaises(RuntimeError):self.probe.request('extra',{})
        self.assertEqual(self.opener.open.call_count,3)
    def test_write_action_and_record_path_are_rejected_before_network(self):
        with self.assertRaises(ValueError):self.probe.request('write',{'action':'delete'})
        with self.assertRaises(ValueError):self.probe.request('../outside',{})
        self.opener.open.assert_not_called()
    def test_html_or_api_error_is_not_reported_as_success(self):
        for body in (b'<html>challenge</html>',b'{"error":{"code":"maxlag"}}'):
            probe=Probe(self.base,self.opener,self.clock.time,self.clock.sleep)
            self.opener.open.return_value=Response(body)
            self.assertIsNone(probe.request('bad',{}));self.assertTrue(probe.stopped)
    def test_redirect_error_is_recorded_and_stops(self):
        self.opener.open.side_effect=urllib.error.HTTPError('test',302,'Redirect',{},io.BytesIO())
        self.probe.request('redirect',{});self.assertTrue(self.probe.stopped)

    def test_challenge_diagnostic_keeps_only_public_headers(self):
        result=response_diagnostic(403,{'CF-Mitigated':'challenge','CF-Ray':'public-ray',
            'Set-Cookie':'secret','Authorization':'secret'},b'<html>blocked</html>')
        self.assertEqual(result['classification'],'edge_challenge')
        self.assertEqual(result['public_headers'],{'cf-mitigated':'challenge','cf-ray':'public-ray'})
        self.assertNotIn('secret',json.dumps(result))

    def test_challenge_body_and_mediawiki_errors_are_distinguished(self):
        self.assertEqual(response_diagnostic(403,{},b'/cdn-cgi/challenge-platform/')['classification'],'edge_challenge')
        error=response_diagnostic(200,{},b'{"error":{"code":"maxlag"}}')
        self.assertEqual(error['classification'],'mediawiki_error');self.assertEqual(error['api_error_code'],'maxlag')
        self.assertEqual(response_diagnostic(429,{'Retry-After':'60'},b'')['classification'],'rate_limited')
        self.assertEqual(response_diagnostic(200,{},b'[]')['classification'],'unexpected_body')


if __name__=='__main__':unittest.main()
