import unittest
from unittest.mock import patch

import httpcore

from app.config import Settings
from app.engine.safe_transport import ValidatedBackend
from app.services.ssrf import SSRFError, assert_public_host, validate_url


class SSRFTests(unittest.TestCase):
    def test_literal_private_addresses_rejected_without_dns(self):
        for host in ('127.0.0.1', '10.0.0.1', '[::1]', '169.254.169.254'):
            with self.assertRaises(SSRFError):
                validate_url(f'http://{host}', resolve=False)

    def test_literal_rejection_does_not_fall_back_to_dns(self):
        with patch('app.services.ssrf.resolve_host') as resolve:
            with self.assertRaises(SSRFError):
                assert_public_host('127.0.0.1')
            resolve.assert_not_called()

    def test_tcp_connect_uses_verified_ip_not_hostname(self):
        backend = ValidatedBackend(allow_private=False, allow_hosts=[])
        with patch('app.engine.safe_transport.resolve_host', return_value=['8.8.8.8']), patch.object(httpcore.SyncBackend, 'connect_tcp', return_value='stream') as connect:
            self.assertEqual(backend.connect_tcp('example.com', 443), 'stream')
            self.assertEqual(connect.call_args.args, ('8.8.8.8', 443))

    def test_rebound_or_mixed_dns_is_rejected_before_connect(self):
        backend = ValidatedBackend(allow_private=False, allow_hosts=[])
        for addresses in (['127.0.0.1'], ['8.8.8.8', '10.0.0.1']):
            with patch('app.engine.safe_transport.resolve_host', return_value=addresses), patch.object(httpcore.SyncBackend, 'connect_tcp') as connect:
                with self.assertRaises(SSRFError):
                    backend.connect_tcp('example.com', 443)
                connect.assert_not_called()

    def test_explicit_allowlist_and_private_policy_are_preserved(self):
        for backend in (
            ValidatedBackend(allow_private=True, allow_hosts=[]),
            ValidatedBackend(allow_private=False, allow_hosts=['example.com']),
        ):
            with patch('app.engine.safe_transport.resolve_host', return_value=['10.0.0.1']), patch.object(httpcore.SyncBackend, 'connect_tcp', return_value='stream'):
                self.assertEqual(backend.connect_tcp('example.com', 443), 'stream')

    def test_production_requires_fixed_secret(self):
        with patch.dict('os.environ', {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'SPIDER_SECRET_KEY'):
                Settings(env='production')
            self.assertEqual(Settings(env='production', secret_key='fixed-secret').secret_key, 'fixed-secret')

    def test_cors_can_be_configured(self):
        with patch.dict('os.environ', {'SPIDER_CORS_ORIGINS': 'https://one.example, https://two.example'}):
            self.assertEqual(Settings(env='dev').cors_origins, ['https://one.example', 'https://two.example'])
