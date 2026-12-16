import unittest
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_db
from app.engine.http_engine import HttpClient
from app.engine.safe_transport import ValidatedTransport
from app.models import ApiToken, Base, GeoRequest, Project, Tenant, User, utcnow
from app.routers import geo
from app.security import hash_api_token
from app.services.geo import DEFAULT_ORIGIN, locate


class GeoTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        self.db.add_all([Tenant(id='t', name='Tenant', slug='t'), Tenant(id='x', name='Other', slug='x')])
        self.db.add_all([User(id='a', tenant_id='t', username='a', role='operator'),
                         User(id='b', tenant_id='t', username='b', role='operator'),
                         User(id='admin', tenant_id='t', username='admin', role='admin')])
        self.db.commit()
        self.db.add_all([Project(id='p', tenant_id='t', name='mine', created_by='a'),
                         Project(id='q', tenant_id='t', name='peer', created_by='b')])
        self.db.commit()
        app = FastAPI()
        app.include_router(geo.router, prefix='/api')
        app.include_router(geo.router, prefix='/api/v1')
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close(); self.db.close(); self.engine.dispose()

    def headers(self, user='a', scopes=None):
        raw = f'{user}-{len(self.db.scalars(select(ApiToken)).all())}'
        self.db.add(ApiToken(user_id=user, tenant_id='t', token_hash=hash_api_token(raw), scopes=scopes or ['*']))
        self.db.commit()
        return {'X-API-Token': raw}

    def event(self, ip='8.8.8.8', age=5, project='p', tenant='t', status=200):
        self.db.add(GeoRequest(tenant_id=tenant, project_id=project, run_id='r', ip=ip, status=status,
                               created_at=utcnow() - timedelta(minutes=age)))
        self.db.commit()

    def test_auth_and_scopes_cannot_be_bypassed_using_legacy_path(self):
        self.assertEqual(self.client.get('/api/v1/geo/traffic').status_code, 401)
        for prefix in ['/api', '/api/v1']:
            self.assertEqual(self.client.get(prefix + '/geo/traffic', headers=self.headers(scopes=['tools:read'])).status_code, 403)
        headers = self.headers(scopes=['system:read'])
        self.assertEqual(self.client.get('/api/v1/geo/origin', headers=headers).status_code, 200)
        self.assertEqual(self.client.put('/api/v1/geo/origin', headers=headers, json=DEFAULT_ORIGIN).status_code, 403)

    def test_default_origin_and_user_isolated_settings(self):
        a, b = self.headers(), self.headers('b')
        self.assertEqual(self.client.get('/api/v1/geo/origin', headers=a).json(), DEFAULT_ORIGIN)
        payload = {'name': '上海', 'latitude': 31.23, 'longitude': 121.47}
        self.assertEqual(self.client.put('/api/v1/geo/origin', headers=a, json=payload).json(), payload)
        self.assertEqual(self.client.get('/api/v1/geo/origin', headers=b).json(), DEFAULT_ORIGIN)
        self.assertEqual(self.client.get('/api/v1/geo/traffic', headers=a).json()['origin'], payload)

    def test_reject_invalid_coordinates_and_windows(self):
        headers = self.headers()
        for latitude in [91, -91, 'NaN', 'Infinity', None]:
            payload = {**DEFAULT_ORIGIN, 'latitude': latitude}
            self.assertEqual(self.client.put('/api/v1/geo/origin', headers=headers, json=payload).status_code, 422)
        self.assertEqual(self.client.get('/api/v1/geo/traffic?minutes=100', headers=headers).status_code, 422)

    def test_time_window_aggregation_and_tenant_project_isolation(self):
        self.event(); self.event(status=500); self.event(ip='127.0.0.1')
        self.event(age=45); self.event(age=1441)
        self.event(project='q'); self.event(tenant='x'); self.event(age=-10)
        location = {'name': '测试位置', 'country': 'US', 'latitude': 40, 'longitude': -73}
        with patch('app.routers.geo.locate', side_effect=lambda ip: location if ip == '8.8.8.8' else None):
            result = self.client.get('/api/v1/geo/traffic?minutes=30', headers=self.headers(scopes=['data:read'])).json()
            self.assertEqual((result['total'], result['failed'], result['mapped'], result['unmapped']), (3, 1, 2, 1))
            self.assertEqual(result['points'][0]['count'], 2)
            admin = self.client.get('/api/v1/geo/traffic?minutes=60', headers=self.headers('admin')).json()
            self.assertEqual(admin['total'], 5)

    def test_all_supported_windows_and_empty_results(self):
        headers = self.headers()
        for minutes in [30, 60, 360, 720, 1440]:
            result = self.client.get(f'/api/v1/geo/traffic?minutes={minutes}', headers=headers)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()['total'], 0)
            self.assertEqual(result.json()['points'], [])

    def test_unknown_and_private_ips_do_not_get_fabricated_locations(self):
        for ip in ['', 'invalid', '127.0.0.1', '192.168.1.1', '::1']:
            self.assertIsNone(locate(ip))

    def test_http_records_actual_peer_each_redirect_and_does_not_store_secrets(self):
        ctx = SimpleNamespace(db=self.db, project=SimpleNamespace(id='p'), run=SimpleNamespace(id='r', tenant_id='t'),
                              requests=0, data_policy={}, throttle=lambda url: None, domain_gate=lambda url: None)
        client = HttpClient(ctx)
        response1 = httpx.Response(302, headers={'location': 'https://example.org/next'},
                                  extensions={'spider_peer_ip': '8.8.8.8'})
        response2 = httpx.Response(200, text='secret response', extensions={'spider_peer_ip': '1.1.1.1'})
        network = Mock(); network.request.side_effect = [response1, response2]
        with patch.object(client, '_get_client', return_value=network), patch('app.engine.http_engine.validate_url'):
            result = client.get('https://example.com/?token=secret')
        self.assertTrue(result.ok)
        self.db.commit()
        rows = self.db.scalars(select(GeoRequest).order_by(GeoRequest.created_at)).all()
        self.assertEqual([row.ip for row in rows], ['8.8.8.8', '1.1.1.1'])
        self.assertEqual([row.status for row in rows], [302, 200])
        self.assertNotIn('secret', str([row.__dict__ for row in rows]))

    def test_network_error_is_counted_without_guessing_dns_ip(self):
        ctx = SimpleNamespace(db=self.db, project=SimpleNamespace(id='p'), run=SimpleNamespace(id='r', tenant_id='t'),
                              requests=0, data_policy={}, throttle=lambda url: None, domain_gate=lambda url: None)
        client = HttpClient(ctx)
        network = Mock(); network.request.side_effect = httpx.ConnectError('failed')
        with patch.object(client, '_get_client', return_value=network), patch('app.engine.http_engine.validate_url'):
            self.assertFalse(client.get('https://example.com').ok)
        self.db.commit()
        row = self.db.scalar(select(GeoRequest))
        self.assertEqual((row.ip, row.status), ('', 0))

    def test_transport_captures_peer_before_response_is_closed(self):
        stream = Mock(); stream.get_extra_info.return_value = ('1.1.1.1', 443)
        response = httpx.Response(200, extensions={'network_stream': stream})
        with ValidatedTransport(allow_private=False, allow_hosts=[]) as transport:
            with patch('httpx.HTTPTransport.handle_request', return_value=response):
                result = transport.handle_request(httpx.Request('GET', 'https://example.com'))
        self.assertEqual(result.extensions['spider_peer_ip'], '1.1.1.1')

    def test_real_socket_ip_is_captured_even_when_connection_is_closed(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Connection', 'close')
                self.end_headers()
                self.wfile.write(b'ok')

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with httpx.Client(transport=ValidatedTransport(allow_private=True, allow_hosts=[])) as client:
                response = client.get(f'http://127.0.0.1:{server.server_port}/')
                self.assertEqual(response.text, 'ok')
                self.assertTrue(response.is_closed)
                self.assertEqual(response.extensions['spider_peer_ip'], '127.0.0.1')
        finally:
            server.shutdown(); server.server_close(); worker.join()

    def test_destination_limit_preserves_complete_total(self):
        self.db.add_all([GeoRequest(tenant_id='t', project_id='p', run_id='r', ip=f'2001:4860::{i:x}', status=200)
                         for i in range(1002)])
        self.db.commit()
        location = {'name': '位置', 'country': 'US', 'latitude': 40, 'longitude': -73}
        with patch('app.routers.geo.locate', return_value=location):
            response = self.client.get('/api/v1/geo/traffic', headers=self.headers()).json()
        self.assertTrue(response['truncated'])
        self.assertEqual(response['total'], 1002)
        self.assertEqual(response['mapped'], 1000)
        self.assertEqual(response['unmapped'], 2)
