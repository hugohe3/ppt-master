#!/usr/bin/env python3
"""PPT Master - Web Conversion Security Tests

Check URL validation, TLS defaults, and failure paths with in-memory responses.

Usage:
    python3 -m unittest discover -s skills/ppt-master/scripts/tests -p test_web_to_md_security.py

Dependencies:
    requests, beautifulsoup4
"""

import io
import json
import socket
import ssl
import sys
import tempfile
import unittest
from collections import namedtuple
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from urllib3.util.ssl_ import resolve_cert_reqs

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import source_to_md  # noqa: E402

WEB_BACKEND_DIR = SCRIPTS_DIR / 'source_to_md'
if str(WEB_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(WEB_BACKEND_DIR))

import web_to_md  # noqa: E402


PUBLIC_URL = 'https://8.8.8.8/page'


class _CurlHeaders(web_to_md.requests.structures.CaseInsensitiveDict):
    def get_list(self, name):
        return [self[name]] if name in self else []


@contextmanager
def _offline_transport(routes, use_curl):
    """Replace transmission while retaining requests' preparation and redirects."""
    visited = []
    responses = []

    def respond(url):
        visited.append(url)
        status, headers = routes[url]
        response = web_to_md.requests.Response()
        response.url = url
        response.status_code = status
        response.headers = _CurlHeaders(headers)
        response._content = b'public content'
        response.raw = io.BytesIO(response._content)
        responses.append(response)
        return response

    def send(adapter, request, **kwargs):
        response = respond(request.url)
        response.request = request
        return response

    backend = SimpleNamespace(get=Mock(side_effect=lambda url, **kwargs: respond(url)))
    with patch.object(web_to_md, 'curl_requests', backend if use_curl else None), \
            patch.object(web_to_md.requests.adapters.HTTPAdapter, 'send', send):
        yield visited, responses


def _dns_answer(address, port=0):
    family = socket.AF_INET6 if ':' in address else socket.AF_INET
    return [(family, socket.SOCK_STREAM, 6, '', (address, port))]


def _http_socket():
    """Provide a socket substitute to exercise the real urllib3 connection path."""
    sock = Mock()
    sock.makefile.side_effect = lambda *args, **kwargs: io.BytesIO(
        b'HTTP/1.1 200 OK\r\nContent-Length: 6\r\nConnection: close\r\n\r\npublic'
    )
    return sock


class PublicUrlTests(unittest.TestCase):
    def setUp(self) -> None:
        dns_patch = patch.object(web_to_md.socket, 'getaddrinfo', side_effect=AssertionError('Unexpected DNS'))
        dns_patch.start()
        self.addCleanup(dns_patch.stop)
        options = patch.object(web_to_md, 'CurlOpt', SimpleNamespace(RESOLVE=10203, PROXY=10004))
        options.start()
        self.addCleanup(options.stop)

    def test_non_public_literal_addresses_are_rejected_without_dns(self) -> None:
        for host in ('169.254.169.254', '10.0.0.1', '172.16.0.1', '192.168.0.1',
                     '127.0.0.1', '0.0.0.0', '[::1]', '[::]', '[fe80::1]', '[fc00::1]',
                     '[::ffff:127.0.0.1]'):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, 'non-public'):
                web_to_md._validate_public_url(f'http://{host}/')

    def test_public_literal_addresses_are_accepted_without_dns(self) -> None:
        for host in ('8.8.8.8', '[2001:4860:4860::8888]'):
            with self.subTest(host=host):
                url, addresses = web_to_md._validate_public_url(f'https://{host}/')
                self.assertEqual(url, f'https://{host}/')
                self.assertEqual([str(ip) for ip in addresses], [host.strip('[]')])

    def test_non_http_or_malformed_urls_are_rejected(self) -> None:
        for url in ('file:///fixture/example.txt', 'ftp://8.8.8.8/', 'data:text/plain,hello',
                    '//8.8.8.8/', 'http:///missing-host', 'http://[::1'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                web_to_md._validate_public_url(url)

    def test_every_dns_answer_must_be_public(self) -> None:
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 0))
        private = (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('fe80::1', 0, 0, 0))
        with patch.object(web_to_md.socket, 'getaddrinfo', return_value=[public]) as resolve:
            url, addresses = web_to_md._validate_public_url('https://page.example/')
            self.assertEqual(url, 'https://page.example/')
            self.assertEqual([str(ip) for ip in addresses], ['8.8.8.8'])
            resolve.assert_called_once_with('page.example', None, type=socket.SOCK_STREAM)
        with patch.object(web_to_md.socket, 'getaddrinfo', return_value=[public, private]):
            with self.assertRaisesRegex(ValueError, 'non-public'):
                web_to_md._validate_public_url('https://page.example/')

    def test_dns_failure_or_empty_answers_fail_closed(self) -> None:
        with patch.object(web_to_md.socket, 'getaddrinfo', side_effect=socket.gaierror('unresolved')):
            with self.assertRaisesRegex(ValueError, 'Cannot validate URL hostname'):
                web_to_md._validate_public_url('https://page.example/')
        with patch.object(web_to_md.socket, 'getaddrinfo', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'Cannot resolve URL hostname'):
                web_to_md._validate_public_url('https://page.example/')

    def test_initial_url_is_checked_before_either_backend_fetches(self) -> None:
        for use_curl in (False, True):
            backend = Mock()
            with self.subTest(curl=use_curl), \
                    patch.object(web_to_md, 'curl_requests', backend if use_curl else None), \
                    patch.object(web_to_md.requests.Session, 'get', backend.get):
                with self.assertRaisesRegex(ValueError, 'non-public'):
                    web_to_md._http_get('http://169.254.169.254/latest/meta-data/')
                backend.get.assert_not_called()

    def test_final_url_is_checked_and_response_closed_for_both_backends(self) -> None:
        for use_curl in (False, True):
            for final_url in ('http://10.0.0.1/private', 'file:///fixture/example.txt'):
                response = Mock(url=final_url)
                backend = Mock()
                backend.get.return_value = response
                with self.subTest(curl=use_curl, final_url=final_url), \
                        patch.object(web_to_md, 'curl_requests', backend if use_curl else None), \
                        patch.object(web_to_md.requests.Session, 'get', backend.get):
                    with self.assertRaises(ValueError):
                        web_to_md._http_get(PUBLIC_URL)
                    response.close.assert_called_once_with()

    def test_unsafe_page_or_image_redirect_does_not_write_output(self) -> None:
        page = Mock(
            url=PUBLIC_URL,
            content=b'<html><head><title>Page</title></head><body>'
                    b'<article><p>Content</p><img src="/image.png"></article></body></html>',
            headers={'Content-Type': 'text/html; charset=utf-8'},
        )
        for unsafe_image in (False, True):
            blocked = Mock(url='http://169.254.169.254/secret')
            responses = [page, blocked] if unsafe_image else [blocked]
            with self.subTest(image=unsafe_image), \
                    patch.object(web_to_md, 'curl_requests', None), \
                    patch.object(web_to_md.requests.Session, 'get', side_effect=responses), \
                    patch.object(web_to_md.os, 'makedirs'), \
                    patch('builtins.open') as write, redirect_stdout(io.StringIO()):
                result = web_to_md.process_url(PUBLIC_URL, '/unused/result.md')
                self.assertFalse(result[0])
                self.assertIn('non-public', result[2])
                write.assert_not_called()
                blocked.close.assert_called_once_with()


class TlsVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        options = patch.object(web_to_md, 'CurlOpt', SimpleNamespace(RESOLVE=10203, PROXY=10004))
        options.start()
        self.addCleanup(options.stop)

    def test_both_http_backends_verify_by_default_and_honor_explicit_opt_out(self) -> None:
        for use_curl in (False, True):
            for kwargs, expected in (({}, True), ({'verify': False}, False)):
                backend = Mock()
                backend.get.return_value = Mock(url=PUBLIC_URL)
                with self.subTest(curl=use_curl, kwargs=kwargs), \
                        patch.object(web_to_md, 'curl_requests', backend if use_curl else None), \
                        patch.object(web_to_md.requests.Session, 'get', backend.get):
                    web_to_md._http_get(PUBLIC_URL, **kwargs)
                    self.assertIs(backend.get.call_args.kwargs['verify'], expected)
                    if use_curl:
                        self.assertEqual(backend.get.call_args.kwargs['impersonate'], web_to_md._CURL_IMPERSONATE)

    def test_pages_and_images_share_the_insecure_config(self) -> None:
        response = Mock(url=PUBLIC_URL, content=b'page', headers={'Content-Type': 'text/plain; charset=utf-8'})
        for insecure in (False, True):
            with self.subTest(insecure=insecure), patch.dict(web_to_md.CONFIG, insecure=insecure):
                with patch.object(web_to_md, '_http_get', return_value=response) as fetch:
                    web_to_md.fetch_url(PUBLIC_URL)
                    self.assertIs(fetch.call_args.kwargs['verify'], not insecure)
                content = web_to_md.BeautifulSoup('<img src="/image.png">', 'html.parser')
                with patch.object(web_to_md, '_http_get', side_effect=web_to_md._UnsafeUrlError('blocked')) as fetch, \
                        patch.object(web_to_md.os, 'makedirs'):
                    with self.assertRaises(web_to_md._UnsafeUrlError):
                        web_to_md.download_and_rewrite_images(content, PUBLIC_URL, '/unused/images', 'images')
                    self.assertIs(fetch.call_args.kwargs['verify'], not insecure)

    def test_cli_insecure_is_opt_in_and_warns(self) -> None:
        with patch.dict(web_to_md.CONFIG), \
                patch.object(web_to_md, 'process_url', return_value=(True, PUBLIC_URL, None, None)), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(web_to_md.main([PUBLIC_URL, '--insecure']), 0)
            self.assertIs(web_to_md.CONFIG['insecure'], True)
            self.assertIn('TLS certificate verification disabled', errors.getvalue())
            self.assertEqual(web_to_md.main([PUBLIC_URL]), 0)
            self.assertIs(web_to_md.CONFIG['insecure'], False)

    def test_dispatcher_forwards_insecure_to_web_backend(self) -> None:
        args, unknown = source_to_md.build_parser().parse_known_args([PUBLIC_URL, '--insecure'])
        with patch.object(source_to_md, 'run_backend', return_value=1) as run:
            self.assertEqual(source_to_md.dispatch_single(PUBLIC_URL, 'web', '/unused/result.md', args, unknown), 1)
        command, script_name = run.call_args.args
        self.assertEqual(script_name, 'web_to_md.py')
        self.assertEqual(command.count('--insecure'), 1)


class TransportBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        for guard in (
            patch.dict(web_to_md.CONFIG, allow_private_hosts=False),
            patch.object(web_to_md, 'CurlOpt', SimpleNamespace(RESOLVE=10203, PROXY=10004)),
            patch.object(web_to_md.socket, 'getaddrinfo', side_effect=AssertionError('Unexpected DNS')),
            patch.object(web_to_md.socket, 'socket', side_effect=AssertionError('Unexpected socket')),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    def test_ambiguous_urls_are_refused_before_either_transport_is_created(self) -> None:
        urls = (
            'http://127.0.0.1\\@example.com/',
            'http://8.8.8.8/path\\name',
            ' http://8.8.8.8/',
            'http://8.8.8.8/a b',
            'http://8.8.8.8/\tpath',
            'http://8.8.8.8/\r\npath',
            'http://8.8.8.8/\x00path',
            'http://8.8.8.8/\x7fpath',
            'http://8.8.8.8/\x85path',
            'http://%65xample.com/',
        )
        for use_curl in (False, True):
            for allow_private in (False, True):
                for url in urls:
                    backend = Mock()
                    with self.subTest(curl=use_curl, private=allow_private, url=url), \
                            patch.dict(web_to_md.CONFIG, allow_private_hosts=allow_private), \
                            patch.object(web_to_md, 'curl_requests', backend if use_curl else None), \
                            patch.object(web_to_md.requests, 'Session') as session:
                        with self.assertRaises(web_to_md._UnsafeUrlError):
                            web_to_md._http_get(url)
                        backend.get.assert_not_called()
                        session.assert_not_called()
                        socket.socket.assert_not_called()

    def test_ambiguous_image_urls_are_refused_before_transport(self) -> None:
        for use_curl in (False, True):
            for src in ('http://127.0.0.1\\@example.com/', 'http://8.8.8.8/&#9;image.png'):
                content = web_to_md.BeautifulSoup(f'<img src="{src}">', 'html.parser')
                backend = Mock()
                with self.subTest(curl=use_curl, src=src), tempfile.TemporaryDirectory() as tmp, \
                        patch.object(web_to_md, 'curl_requests', backend if use_curl else None), \
                        patch.object(web_to_md.requests, 'Session') as session:
                    with self.assertRaises(web_to_md._UnsafeUrlError):
                        web_to_md.download_and_rewrite_images(content, PUBLIC_URL, tmp, 'images')
                    self.assertEqual(list(Path(tmp).iterdir()), [])
                    backend.get.assert_not_called()
                    session.assert_not_called()
                    socket.socket.assert_not_called()

    def test_every_redirect_rejects_ambiguous_locations_even_with_private_opt_in(self) -> None:
        middle = 'https://8.8.8.8/middle'
        for use_curl in (False, True):
            for allow_private in (False, True):
                for location in ('http://127.0.0.1\\@example.com/', '/\tpath', 'http://%65xample.com/'):
                    routes = {PUBLIC_URL: (302, {'Location': middle}), middle: (302, {'Location': location})}
                    with self.subTest(curl=use_curl, private=allow_private, location=location), \
                            patch.dict(web_to_md.CONFIG, allow_private_hosts=allow_private), \
                            _offline_transport(routes, use_curl) as (visited, responses):
                        with self.assertRaises(web_to_md._UnsafeUrlError):
                            web_to_md._http_get(PUBLIC_URL)
                        self.assertEqual(visited, [PUBLIC_URL, middle])
                        self.assertTrue(responses[-1].raw.closed)
                        socket.socket.assert_not_called()

    def test_both_backends_send_the_prepared_url_on_every_public_hop(self) -> None:
        start = 'http://public.example/~start'
        final = 'http://public.example/~end'
        routes = {start: (302, {'Location': '/%7eend'}), final: (200, {})}
        for use_curl in (False, True):
            with self.subTest(curl=use_curl), \
                    patch.object(socket, 'getaddrinfo', return_value=_dns_answer('8.8.8.8')), \
                    _offline_transport(routes, use_curl) as (visited, _):
                response = web_to_md._http_get('HTTP://PUBLIC.EXAMPLE/%7estart')
                self.assertEqual(response.content, b'public content')
                self.assertEqual(visited, [start, final])

    def test_requests_rebinding_is_refused_before_socket_creation(self) -> None:
        for scheme in ('http', 'https'):
            for rebound in (_dns_answer('169.254.169.254'),
                            _dns_answer('8.8.8.8') + _dns_answer('169.254.169.254')):
                with self.subTest(scheme=scheme, rebound=rebound), \
                        patch.object(web_to_md, 'curl_requests', None), \
                        patch.object(socket, 'getaddrinfo', side_effect=[_dns_answer('8.8.8.8'), rebound]) as dns:
                    with self.assertRaisesRegex(web_to_md._UnsafeUrlError, 'non-public'):
                        web_to_md._http_get(f'{scheme}://rebind.example/')
                    self.assertEqual(dns.call_count, 2)
                    socket.socket.assert_not_called()

    def test_requests_rebinding_on_a_redirect_is_refused_before_its_socket(self) -> None:
        sock = _http_socket()
        sock.makefile.side_effect = lambda *args: io.BytesIO(
            b'HTTP/1.1 302 Found\r\nLocation: http://rebind.example/private\r\n'
            b'Content-Length: 0\r\nConnection: close\r\n\r\n'
        )
        with patch.object(web_to_md, 'curl_requests', None), \
                patch.object(socket, 'socket', return_value=sock) as create_socket, \
                patch.object(socket, 'getaddrinfo', side_effect=[
                    _dns_answer('8.8.8.8'), _dns_answer('169.254.169.254'),
                ]) as dns:
            with self.assertRaisesRegex(web_to_md._UnsafeUrlError, 'non-public'):
                web_to_md._http_get('http://8.8.8.8/start')
            self.assertEqual(dns.call_count, 2)
            create_socket.assert_called_once()
            sock.connect.assert_called_once_with(('8.8.8.8', 80))

    def test_curl_rebinding_on_a_redirect_is_refused_before_transport(self) -> None:
        routes = {PUBLIC_URL: (302, {'Location': 'http://rebind.example/private'})}
        with _offline_transport(routes, True) as (visited, responses), \
                patch.object(socket, 'getaddrinfo', side_effect=[
                    _dns_answer('8.8.8.8'), _dns_answer('169.254.169.254'),
                ]) as dns:
            with self.assertRaisesRegex(web_to_md._UnsafeUrlError, 'non-public'):
                web_to_md._http_get(PUBLIC_URL)
            self.assertEqual(dns.call_count, 2)
            self.assertEqual(visited, [PUBLIC_URL])
            self.assertTrue(responses[0].raw.closed)

    def test_requests_public_connections_keep_host_and_tls_verification(self) -> None:
        for scheme in ('http', 'https'):
            sock = _http_socket()
            with self.subTest(scheme=scheme), patch.object(web_to_md, 'curl_requests', None), \
                    patch.object(socket, 'getaddrinfo', return_value=_dns_answer('8.8.8.8')), \
                    patch.object(socket, 'socket', return_value=sock), \
                    patch.dict(web_to_md.os.environ, HTTP_PROXY='http://127.0.0.1:9',
                               HTTPS_PROXY='http://127.0.0.1:9', ALL_PROXY='http://127.0.0.1:9'), \
                    patch('urllib3.connection._ssl_wrap_socket_and_match_hostname',
                          return_value=namedtuple('WrappedSocket', 'socket is_verified')(sock, True)) as tls:
                response = web_to_md._http_get(f'{scheme}://public.example/')
                self.assertEqual(response.content, b'public')
                sock.connect.assert_called_once_with(('8.8.8.8', 443 if scheme == 'https' else 80))
                self.assertIn(b'Host: public.example\r\n', sock.sendall.call_args.args[0])
                if scheme == 'https':
                    self.assertEqual(tls.call_args.kwargs['server_hostname'], 'public.example')
                    self.assertEqual(resolve_cert_reqs(tls.call_args.kwargs['cert_reqs']), ssl.CERT_REQUIRED)
                    self.assertIsNone(tls.call_args.kwargs['assert_hostname'])

    def test_requests_connects_only_to_validated_ipv4_and_ipv6_answers(self) -> None:
        first, second = _http_socket(), _http_socket()
        first.connect.side_effect = OSError('unreachable')
        answers = _dns_answer('8.8.8.8') + _dns_answer('2001:4860:4860::8888')
        with patch.object(web_to_md, 'curl_requests', None), \
                patch.object(socket, 'getaddrinfo', return_value=answers), \
                patch.object(socket, 'socket', side_effect=[first, second]):
            response = web_to_md._http_get('http://public.example:8080/')
            self.assertEqual(response.content, b'public')
            first.connect.assert_called_once_with(('8.8.8.8', 8080))
            first.close.assert_called_once()
            second.connect.assert_called_once_with(('2001:4860:4860::8888', 8080))

    def test_curl_pins_public_addresses_despite_rebinding_at_transport(self) -> None:
        connected = []

        def get(url, **kwargs):
            # The answer available at connect time has changed. A pinned backend
            # uses RESOLVE instead of consulting it for its destination.
            rebound = socket.getaddrinfo('mp.weixin.qq.com', None, type=socket.SOCK_STREAM)
            self.assertEqual(rebound[0][4][0], '169.254.169.254')
            options = kwargs['curl_options']
            self.assertEqual(options[web_to_md.CurlOpt.RESOLVE], ['mp.weixin.qq.com:443:8.8.8.8'])
            connected.extend(options[web_to_md.CurlOpt.RESOLVE][0].split(':')[2:])
            self.assertEqual(options[web_to_md.CurlOpt.PROXY], '')
            self.assertEqual(kwargs['impersonate'], web_to_md._CURL_IMPERSONATE)
            self.assertIs(kwargs['allow_redirects'], False)
            return Mock(url=url, status_code=200)

        with patch.object(web_to_md, 'curl_requests', SimpleNamespace(get=get)), \
                patch.object(socket, 'getaddrinfo', side_effect=[
                    _dns_answer('8.8.8.8'), _dns_answer('169.254.169.254'), _dns_answer('8.8.8.8'),
                ]):
            web_to_md._http_get('https://mp.weixin.qq.com/')
        self.assertEqual(connected, ['8.8.8.8'])

    def test_curl_recomputes_pins_for_each_redirect_and_explicit_port(self) -> None:
        calls = []
        start = 'https://mp.weixin.qq.com/start'
        final = 'https://images.example:8443/photo'

        def get(url, **kwargs):
            calls.append((url, kwargs['curl_options'][web_to_md.CurlOpt.RESOLVE]))
            headers = _CurlHeaders({'Location': final}) if url == start else _CurlHeaders()
            return Mock(url=url, status_code=302 if url == start else 200, headers=headers)

        def resolve(host, *args, **kwargs):
            return _dns_answer('8.8.8.8' if host == 'mp.weixin.qq.com' else '2001:4860:4860::8888')

        with patch.object(web_to_md, 'curl_requests', SimpleNamespace(get=get)), \
                patch.object(socket, 'getaddrinfo', side_effect=resolve):
            web_to_md._http_get(start, stream=True)
        self.assertEqual(calls, [
            (start, ['mp.weixin.qq.com:443:8.8.8.8']),
            (final, ['images.example:8443:[2001:4860:4860::8888]']),
        ])

    def test_private_opt_in_uses_the_regular_requests_connection(self) -> None:
        sock = _http_socket()
        with patch.dict(web_to_md.CONFIG, allow_private_hosts=True), \
                patch.dict(web_to_md.os.environ, {'NO_PROXY': '*', 'no_proxy': '*'}), \
                patch.object(web_to_md, 'curl_requests', None), \
                patch.object(socket, 'getaddrinfo', return_value=_dns_answer('127.0.0.1', 80)), \
                patch.object(socket, 'socket', return_value=sock):
            self.assertEqual(web_to_md._http_get('http://127.0.0.1/').content, b'public')
            sock.connect.assert_called_once_with(('127.0.0.1', 80))

    def test_installed_curl_api_applies_resolve_without_network(self) -> None:
        try:
            from curl_cffi import Curl, CurlOpt, requests as curl_requests
        except ImportError:
            self.skipTest('optional curl_cffi is not installed')
        applied = {}
        original_setopt = Curl.setopt

        def setopt(curl, option, value):
            applied[option] = value
            return original_setopt(curl, option, value)

        url = 'https://mp.weixin.qq.com/'
        response = Mock(url=url, status_code=200)
        with patch.object(web_to_md, 'CurlOpt', CurlOpt), \
                patch.object(web_to_md, 'curl_requests', curl_requests), \
                patch.object(socket, 'getaddrinfo', return_value=_dns_answer('8.8.8.8')), \
                patch.object(Curl, 'setopt', setopt), patch.object(Curl, 'perform') as perform, \
                patch.object(curl_requests.Session, '_parse_response', return_value=response):
            self.assertIs(web_to_md._http_get(url), response)
            perform.assert_called_once()
        self.assertEqual(applied[CurlOpt.RESOLVE], ['mp.weixin.qq.com:443:8.8.8.8'])
        self.assertEqual(applied[CurlOpt.PROXY], '')
        socket.socket.assert_not_called()


class PreparedUrlEdgeTests(unittest.TestCase):
    """The parser-agreement check compares the prepared URL, and HTML padding is not ambiguity."""

    def test_idn_hosts_are_prepared_to_punycode_not_refused(self) -> None:
        prepared = web_to_md._prepare_url("https://例子.测试/路径")
        self.assertTrue(prepared.startswith("https://xn--fsqu00a.xn--0zwm56d/"), prepared)

    def test_padded_image_src_is_stripped_before_the_character_check(self) -> None:
        soup = web_to_md.BeautifulSoup('<img src=" https://8.8.8.8/a.png ">', "html.parser")
        self.assertEqual(
            web_to_md.resolve_content_image_url(soup.img, "https://8.8.8.8/"), "https://8.8.8.8/a.png"
        )
        soup = web_to_md.BeautifulSoup('<img src="https://8.8.8.8/a b.png">', "html.parser")
        with self.assertRaises(web_to_md._UnsafeUrlError):
            web_to_md.resolve_content_image_url(soup.img, "https://8.8.8.8/")


class IntakeHardeningTests(unittest.TestCase):
    def test_fake_ip_hint_lives_in_web_to_md_not_generic_public_http(self) -> None:
        import public_http

        with patch.object(public_http.socket, 'getaddrinfo', return_value=_dns_answer('198.18.0.23')):
            with self.assertRaises(public_http.UnsafeUrlError) as generic_ctx:
                public_http.validate_url('https://mp.weixin.qq.com/s/test')
            with self.assertRaises(web_to_md._UnsafeUrlError) as web_ctx:
                web_to_md._validate_public_url('https://mp.weixin.qq.com/s/test')
        self.assertIn('non-public', str(generic_ctx.exception))
        self.assertNotIn('--allow-private-hosts', str(generic_ctx.exception))
        self.assertIn('--allow-private-hosts', str(web_ctx.exception))

    def test_wechat_verification_page_strict_host_and_empty_js_content(self) -> None:
        for html_body, url, should_block in (
            (
                '<html><head><title>验证</title></head><body>'
                '<p>当前环境异常，完成验证后即可继续访问</p></body></html>',
                'https://mp.weixin.qq.com/s/abc123',
                True,
            ),
            (
                '<html><head><title>验证</title></head><body>'
                '<div id="js_content"></div><p>当前环境异常，完成验证后即可继续访问</p></body></html>',
                'https://mp.weixin.qq.com/s/emptyjs',
                True,
            ),
            (
                '<html><head><title>Guide</title></head><body>'
                '<article><p>Verify guide documentation.</p></article></body></html>',
                'https://docs.example.org/mp/verify-guide',
                False,
            ),
            (
                '<html><head><title>Short</title></head><body>'
                '<p>当前环境异常，完成验证后即可继续访问</p></body></html>',
                'https://evil-weixin.qq.com.example/post',
                False,
            ),
        ):
            with self.subTest(url=url), tempfile.TemporaryDirectory() as tmp:
                response = SimpleNamespace(
                    url=url,
                    content=html_body.encode('utf-8'),
                    headers={'Content-Type': 'text/html; charset=utf-8'},
                    encoding='utf-8',
                    apparent_encoding='utf-8',
                )
                out = Path(tmp) / 'article.md'
                with patch.object(web_to_md, 'fetch_response', return_value=response), \
                        redirect_stdout(io.StringIO()):
                    ok, _, err, saved = web_to_md.process_url(response.url, str(out), download_images=False)
                if should_block:
                    self.assertFalse(ok)
                    self.assertIsNone(saved)
                    self.assertIn('WeChat verification', err or '')
                    self.assertFalse(out.exists())
                else:
                    self.assertTrue(ok, err)
                    self.assertEqual(saved, str(out))

    def test_real_wechat_article_discussing_verification_still_succeeds(self) -> None:
        article_html = (
            '<html><head><title>风控解析</title></head><body>'
            '<div id="js_content"><p>本文讨论微信环境异常与完成验证机制。'
            + '正文内容示例。' * 40 + '</p></div></body></html>'
        )
        response = SimpleNamespace(
            url='https://mp.weixin.qq.com/s/real123',
            content=article_html.encode('utf-8'),
            headers={'Content-Type': 'text/html; charset=utf-8'},
            encoding='utf-8',
            apparent_encoding='utf-8',
        )
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(web_to_md, 'fetch_response', return_value=response), \
                redirect_stdout(io.StringIO()):
            out = Path(tmp) / 'article.md'
            ok, _, err, saved = web_to_md.process_url(response.url, str(out), download_images=False)
            self.assertTrue(ok, err)
            self.assertEqual(saved, str(out))
            self.assertIn('风控解析', out.read_text(encoding='utf-8'))

    def test_web_image_download_rejects_disguised_non_images_and_accepts_real_svg(self) -> None:
        from _image_validation import MAX_IMAGE_BYTES

        bad_payloads = [
            ('bom_html', b'\xef\xbb\xbf<!DOCTYPE html><html><body>Denied</body></html>', 'image/png'),
            ('comment_html', b'<!-- notice --><html><body>Blocked</body></html>', 'image/jpeg'),
            ('pdf_magic', b'%PDF-1.7\n%binary', 'application/pdf'),
            ('json_octet', b'{"error": "forbidden"}', 'application/octet-stream'),
        ]
        for label, payload, ctype in bad_payloads:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                resp = SimpleNamespace(
                    content=payload, headers={'Content-Type': ctype}, raise_for_status=lambda: None,
                )
                soup = web_to_md.BeautifulSoup('<p><img src="https://8.8.8.8/pic"></p>', 'html.parser')
                with patch.object(web_to_md, '_http_get', return_value=resp), redirect_stdout(io.StringIO()):
                    saved = web_to_md.download_and_rewrite_images(soup, 'https://8.8.8.8/', tmp, 'files')
                self.assertEqual(saved, 0)
                self.assertEqual(list(Path(tmp).iterdir()), [])

        # Oversized Content-Length is rejected before saving.
        with tempfile.TemporaryDirectory() as tmp:
            closed = []
            huge = SimpleNamespace(
                content=b'\x89PNG\r\n\x1a\n',
                headers={'Content-Type': 'image/png', 'Content-Length': str(MAX_IMAGE_BYTES + 1)},
                raise_for_status=lambda: None,
                close=lambda: closed.append(True),
            )
            soup = web_to_md.BeautifulSoup('<p><img src="https://8.8.8.8/huge.png"></p>', 'html.parser')
            with patch.object(web_to_md, '_http_get', return_value=huge), redirect_stdout(io.StringIO()):
                saved = web_to_md.download_and_rewrite_images(soup, 'https://8.8.8.8/', tmp, 'files')
            self.assertEqual(saved, 0)
            self.assertEqual(closed, [True])

        # Chunked streaming overflow without Content-Length stops reading and closes response.
        from _image_validation import read_bounded_response

        stream_closed = []
        streamed = SimpleNamespace(
            headers={'Content-Type': 'image/png'},
            iter_content=lambda chunk_size=65536: iter([b'a' * 16, b'b' * 16, b'c' * 16]),
            close=lambda: stream_closed.append(True),
        )
        with self.assertRaisesRegex(ValueError, 'byte limit'):
            read_bounded_response(streamed, max_bytes=20)
        self.assertEqual(stream_closed, [True])

        # Oversized leading comment followed by <!ENTITY must still be rejected.
        from _image_validation import detect_image_format

        padded_entity_svg = (
            b"<?xml version='1.0'?>"
            + b"<!-- " + b"x" * 5000 + b" -->"
            + b"<!DOCTYPE svg [<!ENTITY x 'a'>]><svg xmlns='http://www.w3.org/2000/svg'/>"
        )
        ext, kind, reason = detect_image_format(padded_entity_svg, "image/svg+xml")
        self.assertIsNone(ext)
        self.assertIsNone(kind)
        self.assertIsNotNone(reason)

        # Valid SVG at extensionless URL (including text/xml) saves as .svg with asset_kind=vector.
        svg_bytes = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"/>'
        for ctype in ('image/svg+xml', 'text/xml'):
            with self.subTest(svg_ctype=ctype), tempfile.TemporaryDirectory() as tmp:
                resp = SimpleNamespace(
                    content=svg_bytes, headers={'Content-Type': ctype}, raise_for_status=lambda: None,
                )
                soup = web_to_md.BeautifulSoup('<p><img src="https://8.8.8.8/logo"></p>', 'html.parser')
                with patch.object(web_to_md, '_http_get', return_value=resp), redirect_stdout(io.StringIO()):
                    saved = web_to_md.download_and_rewrite_images(soup, 'https://8.8.8.8/', tmp, 'files')
                self.assertEqual(saved, 1)
                self.assertTrue((Path(tmp) / 'logo.svg').is_file())
                manifest = json.loads((Path(tmp) / 'image_manifest.json').read_text(encoding='utf-8'))
                self.assertEqual(manifest[0]['asset_kind'], 'vector')

    def test_doc_to_md_html_guards_traversal_network_errors_and_lazy_fallback(self) -> None:
        import doc_to_md
        import public_http

        png_bytes = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret = root / 'secret.png'
            secret.write_bytes(png_bytes)
            article_dir = root / 'article'
            article_dir.mkdir()
            allowed = article_dir / 'ok.png'
            allowed.write_bytes(png_bytes)
            media_dir = article_dir / 'out_files'
            media_dir.mkdir()

            with redirect_stderr(io.StringIO()) as err:
                self.assertIsNone(doc_to_md._copy_local_image('../secret.png', article_dir, media_dir, 1))
                self.assertIsNone(doc_to_md._copy_local_image(secret.as_uri(), article_dir, media_dir, 2))
                self.assertIn('Refusing local HTML image outside source directory', err.getvalue())
            copied = doc_to_md._copy_local_image('ok.png', article_dir, media_dir, 3)
            self.assertEqual(copied, 'image_003.png')

            with redirect_stderr(io.StringIO()) as err:
                self.assertIsNone(
                    doc_to_md._download_remote_image('http://169.254.169.254/latest/meta-data/', media_dir, 4)
                )
                self.assertIn('Refusing remote HTML image', err.getvalue())

            # Network errors must log a sanitized warning instead of failing silently.
            with patch.object(public_http, 'get', side_effect=TimeoutError('timed out')), \
                    redirect_stderr(io.StringIO()) as err:
                self.assertIsNone(
                    doc_to_md._download_remote_image('https://user:pw@8.8.8.8/img.png?token=abc', media_dir, 5)
                )
            self.assertIn('timed out', err.getvalue())
            self.assertNotIn('pw', err.getvalue())
            self.assertNotIn('token=abc', err.getvalue())

            # Generic HTML image manifest marks saved .svg assets as vector, not bitmap.
            svg_media = article_dir / 'svg_files'
            svg_media.mkdir()
            (svg_media / 'image_001.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"/>',
                encoding='utf-8',
            )
            doc_to_md._write_generic_image_manifest(
                svg_media, 'svg_files', '![](svg_files/image_001.svg)\n', 'html_image',
            )
            svg_manifest = json.loads((svg_media / 'image_manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(svg_manifest[0]['asset_kind'], 'vector')

            # Broken lazy attributes, fragment '#', and placeholder pixel.gif must fall back to working src.
            base_uri = article_dir.as_uri() + '/'
            for tag_html in (
                '<p><img src="ok.png" data-original="missing.png"></p>',
                '<p><img src="ok.png" data-src="#"></p>',
                '<p><img src="ok.png" data-src="pixel.gif"></p>',
                '<p><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" data-src="ok.png"></p>',
            ):
                with self.subTest(tag_html=tag_html):
                    sub_media = article_dir / 'sub_files'
                    sub_media.mkdir(exist_ok=True)
                    rewritten = doc_to_md._process_html_images(
                        tag_html, article_dir, sub_media, 'sub_files', base_url=base_uri,
                    )
                    self.assertIn('sub_files/image_001.png', rewritten)

    def test_source_to_md_inspect_images_forwards_real_stdout_and_writes_nothing(self) -> None:
        import subprocess

        fake_proc = subprocess.CompletedProcess(
            args=['python3', 'web_to_md.py'],
            returncode=0,
            stdout='{"url":"https://example.invalid/story","title":"T","count":1,"images":[]}\n',
            stderr='',
        )
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / 'never_created'
            with patch.object(source_to_md.subprocess, 'run', return_value=fake_proc) as run_mock, \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                rc = source_to_md.main([
                    'https://example.invalid/story', '--inspect-images', '-o', str(out_dir / 'a.md'), '--json',
                ])
            self.assertEqual(rc, 0, err.getvalue())
            self.assertEqual(json.loads(out.getvalue())['count'], 1)
            self.assertEqual(err.getvalue(), '')
            self.assertFalse(out_dir.exists())
            self.assertNotIn('--emit-result', run_mock.call_args.args[0])

            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                rc_multi = source_to_md.main([
                    'https://example.invalid/a', 'https://example.invalid/b', '--inspect-images',
                ])
            self.assertEqual(rc_multi, 2)
            self.assertIn('single web URL', err.getvalue())

    def test_dispatcher_always_routes_wechat_to_python_web_to_md(self) -> None:
        from _dispatcher import build_conversion_command

        route = build_conversion_command('https://mp.weixin.qq.com/s/test', None)
        self.assertEqual(route.script_name, 'web_to_md.py')
        self.assertTrue(route.command[1].endswith('web_to_md.py'))

    def test_composition_recall_preview_distinguishes_missing_rasterizer_from_render_error(self) -> None:
        import composition_recall
        import svg_draft

        rows = composition_recall.load_study('studio.regions.json')[:1]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(svg_draft, '_render_png', side_effect=RuntimeError('rsvg-convert failed: bad SVG')):
                with self.assertRaises(RuntimeError) as ctx:
                    composition_recall._preview(Path(tmp) / 'err.png', rows, None)
            self.assertIn('rendering failed', str(ctx.exception))
            self.assertNotIn('rasterizer unavailable', str(ctx.exception))

            with patch.object(
                svg_draft, '_render_png',
                side_effect=RuntimeError('Install rsvg-convert or cairosvg with Cairo to preview SVG fragments'),
            ):
                with self.assertRaises(RuntimeError) as ctx2:
                    composition_recall._preview(Path(tmp) / 'missing.png', rows, None)
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    rc = composition_recall.main([
                        '--role', 'cover', '--tone', 'expressive', '--sample',
                        '--seed', '1', '--preview', str(Path(tmp) / 'cli_missing.png'),
                    ])
            self.assertIn('rasterizer unavailable', str(ctx2.exception))
            self.assertIn('.svg', str(ctx2.exception))
            self.assertEqual(rc, 1)
            self.assertIn('rasterizer unavailable', err.getvalue())
            emitted = json.loads(out.getvalue())
            self.assertEqual(len(emitted), 9)
