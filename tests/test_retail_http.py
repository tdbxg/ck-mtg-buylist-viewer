from io import BytesIO
from pathlib import Path
import ssl
import sys
import unittest
from http.client import RemoteDisconnected
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from retail_http import PersistentHTTPFetch


class Response(BytesIO):
    def __init__(self, body=b'{}', status=200, close=False):
        super().__init__(body)
        self.status, self.reason, self.headers, self.will_close = status, 'response', {}, close


class Connection:
    def __init__(self, actions):
        self.actions, self.requests, self.closed, self.tunnel = actions, [], False, None
    def request(self, method, path, headers):
        self.requests.append((method, path, dict(headers)))
    def set_tunnel(self, host, port, headers):
        self.tunnel = (host, port, headers)
    def getresponse(self):
        action = self.actions.pop(0)
        if isinstance(action, BaseException): raise action
        return action
    def close(self): self.closed = True


class RetailHttpTests(unittest.TestCase):
    def make(self, groups, **kwargs):
        created = []
        def factory(host, port, timeout):
            c = Connection(groups.pop(0)); created.append((host, port, c)); return c
        fetch = PersistentHTTPFetch(connection_factory=factory, proxies=lambda: {},
                                    bypass=lambda _: False, min_interval=0, **kwargs)
        return fetch, created

    def test_reuses_connection_preserves_headers_and_url(self):
        fetch, made = self.make([[Response(b'first'), Response(b'second')]], headers={'User-Agent':'Original/1','Accept-Encoding':'gzip'})
        self.assertEqual(fetch('https://store.test/products?page=1'), b'first')
        self.assertEqual(fetch('https://store.test/products?page=2'), b'second')
        self.assertEqual(len(made), 1)
        self.assertEqual(fetch.last_headers, {})
        self.assertEqual(fetch.last_url, 'https://store.test/products?page=2')
        self.assertEqual(made[0][2].requests[1], ('GET','/products?page=2',{'User-Agent':'Original/1','Accept-Encoding':'gzip'}))
        fetch.close(); self.assertTrue(made[0][2].closed)

    def test_denied_http_never_retries(self):
        for status in (401,403,429,451,500,302):
            with self.subTest(status=status):
                fetch, made = self.make([[Response(b'denied',status)]])
                with self.assertRaises(HTTPError) as caught: fetch('https://store.test/p')
                self.assertEqual(caught.exception.code,status)
                self.assertEqual(caught.exception.read(),b''); caught.exception.close()
                self.assertEqual(fetch.stats()['networkRequests'],1)
                self.assertTrue(made[0][2].closed)

    def test_denial_body_cannot_trigger_connection_retry(self):
        denied=Response(status=429)
        def broken_read(*_): raise TimeoutError('denial body timed out')
        denied.read=broken_read
        fetch,made=self.make([[denied]])
        with self.assertRaises(HTTPError) as caught: fetch('https://store.test/p')
        self.assertEqual(caught.exception.code,429); caught.exception.close()
        self.assertEqual(fetch.network_requests,1);self.assertEqual(fetch.reconnects,0)

    def test_one_reconnect_only_and_retry_is_paced(self):
        fetch, made = self.make([[RemoteDisconnected('EOF')], [Response()]])
        clock=[0.0]; sleeps=[]
        fetch.min_interval=1; fetch.monotonic=lambda:clock[0]
        def sleep(delay): sleeps.append(delay); clock[0]+=delay
        fetch.sleep=sleep
        fetch('https://store.test/p')
        self.assertEqual(sleeps,[1.0]); self.assertEqual(fetch.reconnects,1)
        self.assertEqual(fetch.network_requests,2); self.assertEqual(len(made),2)
        failed, made = self.make([[RemoteDisconnected('EOF')],[RemoteDisconnected('EOF')]])
        with self.assertRaises(URLError): failed('https://store.test/p')
        self.assertEqual(len(made),2)

    def test_truncated_content_length_retries_at_most_once(self):
        partial=Response(b'{');partial.length=5
        fetch,made=self.make([[partial],[Response(b'{}')]])
        self.assertEqual(fetch('https://store.test/p'),b'{}')
        self.assertEqual(len(made),2)

    def test_certificate_failure_does_not_retry_or_disable_tls(self):
        fetch, made = self.make([[ssl.SSLCertVerificationError('untrusted')]])
        with self.assertRaises(ssl.SSLCertVerificationError): fetch('https://store.test/p')
        self.assertEqual(len(made),1)

    def test_existing_http_proxy_uses_connect_credentials_only_in_tunnel(self):
        fetch, made = self.make([[Response()]])
        fetch.proxies=lambda:{'https':'http://name:password@proxy.test:3128'}
        fetch('https://store.test/p')
        host,port,c=made[0]
        self.assertEqual((host,port),('proxy.test',3128))
        self.assertEqual(c.tunnel[:2],('store.test',443))
        self.assertIn('Proxy-Authorization',c.tunnel[2])
        self.assertNotIn('Proxy-Authorization',c.requests[0][2])
        self.assertNotIn('password',str(fetch.stats()))

    def test_other_proxy_preserves_urllib_routing_and_no_proxy_is_respected(self):
        fetch, made = self.make([[Response()]])
        fetch.proxies=lambda:{'https':'https://proxy.test:443'}
        called=[]
        fetch.fallback=lambda req,timeout:(called.append(req.full_url),Response(b'proxy'))[1]
        self.assertEqual(fetch('https://store.test/p'),b'proxy')
        self.assertFalse(made); self.assertEqual(called,['https://store.test/p'])
        fetch.bypass=lambda _:True
        fetch('https://store.test/p'); self.assertEqual(made[0][0],'store.test')

    def test_response_limit_and_server_close_and_origin_change(self):
        fetch, made=self.make([[Response(b'xxxx')]],max_response=3)
        with self.assertRaises(ValueError):fetch('https://store.test/p')
        self.assertEqual(len(made),1);self.assertTrue(made[0][2].closed)
        fetch,made=self.make([[Response(close=True)],[Response()],[Response()]])
        fetch('https://one.test/a');fetch('https://one.test/b');fetch('https://two.test/c')
        self.assertEqual([x[0] for x in made],['one.test','one.test','two.test'])
        self.assertTrue(made[1][2].closed)

    def test_refuses_credentials_and_cleartext(self):
        fetch,made=self.make([])
        for url in ('http://store.test/p','https://secret@store.test/p'):
            with self.assertRaises(ValueError):fetch(url)
        self.assertFalse(made)


if __name__=='__main__':unittest.main()
