"""Bounded public GET transport with connection reuse and normal proxy routing.

No concurrency, credentials, browser disguise, or retry of HTTP denials. Callers
still own their persistent HTTP cooldown and collection/checkpoint budgets.
"""
import base64
from http.client import HTTPSConnection, HTTPException, IncompleteRead, RemoteDisconnected
from io import BytesIO
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, getproxies, proxy_bypass, urlopen


class PersistentHTTPFetch:
    def __init__(self, max_response=8 * 1024 * 1024, headers=None, timeout=30,
                 min_interval=1, connection_factory=HTTPSConnection,
                 proxies=getproxies, bypass=proxy_bypass, fallback=urlopen,
                 monotonic=time.monotonic, sleep=time.sleep):
        self.max_response, self.timeout, self.min_interval = max_response, timeout, min_interval
        self.headers = dict(headers or {'User-Agent': 'MTG-Price-Viewer/1.0', 'Accept': 'application/json'})
        self.connection_factory, self.proxies, self.bypass, self.fallback = connection_factory, proxies, bypass, fallback
        self.monotonic, self.sleep = monotonic, sleep
        self.connection, self.route, self.last_start = None, None, None
        self.network_requests, self.reconnects = 0, 0
        self.last_headers, self.last_url = {}, None

    def close(self):
        if self.connection is not None:
            self.connection.close()
        self.connection, self.route = None, None

    def pace(self):
        if self.last_start is not None:
            delay = max(0, self.min_interval - (self.monotonic() - self.last_start))
            if delay:
                self.sleep(delay)
        self.last_start = self.monotonic()
        self.network_requests += 1

    def read(self, response):
        body = response.read(self.max_response + 1)
        if len(body) > self.max_response:
            raise ValueError('Public retail response exceeds size limit')
        remaining = getattr(response, 'length', None)
        if isinstance(remaining, int) and remaining > 0:
            raise IncompleteRead(body, remaining)
        return body

    def __call__(self, url):
        self.last_headers, self.last_url = {}, None
        target = urlsplit(url)
        if target.scheme != 'https' or not target.hostname or target.username or target.password:
            raise ValueError('Retail transport requires an HTTPS URL without credentials')
        proxy_url = None if self.bypass(target.hostname) else self.proxies().get('https')
        proxy = urlsplit(proxy_url) if proxy_url else None
        # Unusual proxy schemes retain urllib's existing routing; never silently
        # use a direct connection because a configured proxy is unsupported here.
        if proxy and (proxy.scheme != 'http' or not proxy.hostname):
            self.close(); self.pace()
            with self.fallback(Request(url, headers=self.headers), timeout=self.timeout) as response:
                self.last_headers = response.headers
                self.last_url = response.geturl() if hasattr(response, 'geturl') else url
                return self.read(response)
        route = (target.hostname, target.port or 443, proxy_url)
        path = target.path or '/'
        if target.query:
            path += '?' + target.query
        reconnectable = (RemoteDisconnected, IncompleteRead, ConnectionResetError,
                         BrokenPipeError, TimeoutError, ssl.SSLEOFError)
        for attempt in range(2):
            try:
                if self.route != route or self.connection is None:
                    self.close()
                    if proxy:
                        self.connection = self.connection_factory(proxy.hostname, proxy.port or 80, timeout=self.timeout)
                        tunnel_headers = {}
                        if proxy.username:
                            auth = unquote(proxy.username) + ':' + unquote(proxy.password or '')
                            tunnel_headers['Proxy-Authorization'] = 'Basic ' + base64.b64encode(auth.encode()).decode()
                        self.connection.set_tunnel(target.hostname, target.port or 443, headers=tunnel_headers)
                    else:
                        self.connection = self.connection_factory(target.hostname, target.port or 443, timeout=self.timeout)
                    self.route = route
                self.pace()
                self.connection.request('GET', path, headers=self.headers)
                response = self.connection.getresponse()
                self.last_headers, self.last_url = response.headers, url
                if response.status != 200:
                    # Do not read a denial body: its timeout/disconnect must not
                    # turn a known 403/429 into a reconnect attempt.
                    self.close()
                    raise HTTPError(url, response.status, response.reason, response.headers, BytesIO())
                body = self.read(response)
                if response.will_close:
                    self.close()
                return body
            except reconnectable as error:
                self.close()
                if attempt:
                    raise URLError(error) from error
                self.reconnects += 1
            except HTTPException as error:
                self.close()
                raise URLError(error) from error
            except BaseException:
                self.close()
                raise

    def stats(self):
        return {'networkRequests': self.network_requests, 'connectionRetries': self.reconnects,
                'maxConnectionRetriesPerGet': 1, 'minIntervalSeconds': self.min_interval}
