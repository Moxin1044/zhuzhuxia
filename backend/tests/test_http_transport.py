import ssl
import unittest
from unittest.mock import patch

import httpcore
import httpx

from app.engine.http_engine import HttpClient


class Stream:
    def __init__(self):
        self.response = b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok'
        self.writes = []
        self.sni = None
        self.verify_mode = None

    def read(self, max_bytes, timeout=None):
        result, self.response = self.response, b''
        return result

    def write(self, buffer, timeout=None):
        self.writes.append(bytes(buffer))

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.sni = server_hostname
        self.verify_mode = ssl_context.verify_mode
        return self

    def get_extra_info(self, info):
        return None

    def close(self):
        pass


class HttpTransportTests(unittest.TestCase):
    def test_actual_transport_pins_ip_and_preserves_tls_and_host(self):
        stream = Stream()
        with patch('app.services.ssrf.resolve_host', return_value=['8.8.8.8']), patch('app.engine.safe_transport.resolve_host', return_value=['8.8.8.8']), patch.object(httpcore.SyncBackend, 'connect_tcp', return_value=stream) as connect:
            with HttpClient() as client:
                result = client.get('https://example.com/path')
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.text, 'ok')
        self.assertEqual(connect.call_args.args, ('8.8.8.8', 443))
        self.assertEqual(stream.sni, 'example.com')
        self.assertEqual(stream.verify_mode, ssl.CERT_REQUIRED)
        self.assertIn(b'Host: example.com\r\n', b''.join(stream.writes))

    def test_rebinding_at_connect_returns_error_without_connecting(self):
        with patch('app.services.ssrf.resolve_host', return_value=['8.8.8.8']), patch('app.engine.safe_transport.resolve_host', return_value=['127.0.0.1']), patch.object(httpcore.SyncBackend, 'connect_tcp') as connect:
            with HttpClient() as client:
                result = client.get('https://example.com/path')
        self.assertFalse(result.ok)
        self.assertIn('SSRF', result.error)
        connect.assert_not_called()

    def test_307_preserves_json_body(self):
        requests = []

        def handler(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(307, headers={'location': '/next'})
            return httpx.Response(200, json={'ok': True})

        with httpx.Client(transport=httpx.MockTransport(handler)) as transport, patch('app.engine.http_engine.validate_url'), patch.object(HttpClient, '_get_client', return_value=transport):
            with HttpClient() as client:
                result = client.post('https://example.com/start', json_body={'value': 1})
        self.assertTrue(result.ok)
        self.assertEqual(requests[1].method, 'POST')
        self.assertEqual(requests[1].content, requests[0].content)

    def test_cross_origin_redirect_drops_credentials_and_303_drops_body(self):
        requests = []

        def handler(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(303, headers={'location': 'https://other.example/next'})
            return httpx.Response(200, text='ok')

        with httpx.Client(transport=httpx.MockTransport(handler)) as transport, patch('app.engine.http_engine.validate_url'), patch.object(HttpClient, '_get_client', return_value=transport):
            with HttpClient() as client:
                result = client.post('https://example.com/start', headers={'Authorization': 'Bearer secret', 'Cookie': 'sid=secret'}, cookies={'sid': 'secret'}, json_body={'value': 1})
        self.assertTrue(result.ok)
        self.assertIn('authorization', requests[0].headers)
        self.assertNotIn('authorization', requests[1].headers)
        self.assertNotIn('cookie', requests[1].headers)
        self.assertEqual(requests[1].method, 'GET')
        self.assertEqual(requests[1].content, b'')
