"""Generic batch/data helper nodes (split, regex_list, expand)."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.engine.nodes import n_data_expand, n_data_regex_list, n_data_split


def runtime(items=None):
    rt = SimpleNamespace(
        input={}, previous={}, node_outputs={}, vars={}, record={},
        ctx=SimpleNamespace(items=items or [], state={}, params={}, emit=MagicMock()),
        current_url='', status=0, json_data=None,
    )
    return rt


class DataBatchNodeTests(unittest.TestCase):
    def test_split_extracts_unique_urls_and_copies_fields(self):
        rt = runtime()
        rt.ctx.params = {'urls': 'https://example.com/a  https://example.com/b\nhttps://example.com/a'}
        result = n_data_split({'id': 'split', 'config': {'source': '{{params.urls}}', 'copy_to': ['id']}}, rt)
        self.assertEqual(result['status'], 'success')
        self.assertEqual([i['url'] for i in rt.ctx.items],
                         ['https://example.com/a', 'https://example.com/b'])
        self.assertEqual(rt.ctx.items[0]['id'], 'https://example.com/a')

    def test_regex_list_and_expand_keep_fields(self):
        rt = runtime([{'id': 1, 'content_html': '<img src="https://example.com/a.jpg"><img src="https://example.com/a.jpg">',
                       'content': 'large text'}])
        n_data_regex_list({'id': 're', 'config': {'source_field': 'content_html',
                                                  'pattern': r'https?://[^\s"\'<>]+\.jpg',
                                                  'target_field': 'media_urls'}}, rt)
        self.assertEqual(rt.ctx.items[0]['media_urls'], ['https://example.com/a.jpg'])
        n_data_expand({'id': 'ex', 'config': {'fields': ['media_urls'], 'target_field': 'url',
                                              'keep_fields': ['id'], 'filter_pattern': r'^https?://'}}, rt)
        self.assertEqual(rt.ctx.items, [{'id': 1, 'url': 'https://example.com/a.jpg'}])

    def test_expand_empty_returns_empty(self):
        rt = runtime([{'id': 1, 'media_urls': []}])
        result = n_data_expand({'id': 'ex', 'config': {'fields': ['media_urls'], 'target_field': 'url'}}, rt)
        self.assertEqual(result['status'], 'empty')
        self.assertEqual(rt.ctx.items, [])

    def test_save_text_batch_writes_each_record(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.config import settings
        from app.engine.nodes import n_save_text

        with tempfile.TemporaryDirectory() as td:
            with patch.object(settings, 'artifact_dir', Path(td)):
                rt = runtime([{'id': 1, 'title': 'a', 'content': 'hello'},
                              {'id': 2, 'title': 'b', 'content': ''},
                              {'id': 3, 'title': 'c', 'content': 'world'}])
                result = n_save_text({'id': 'save', 'config': {
                    'content': '{{record.content}}', 'filename': '{{record.id}}.txt', 'subdir': 't'}}, rt)
                self.assertEqual(result['status'], 'success')
                self.assertEqual(result['output']['saved'], 2)
                self.assertEqual(result['output']['skipped'], 1)
                self.assertTrue(Path(rt.ctx.items[0]['text_path']).exists())
                self.assertTrue(Path(rt.ctx.items[2]['text_path']).exists())
                self.assertNotIn('text_path', rt.ctx.items[1])

    def test_media_aes_cbc_decrypt(self):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from app.engine.nodes import _decrypt_media_bytes

        plain = b'hello image bytes'
        pad = 16 - (len(plain) % 16)
        padded = plain + bytes([pad]) * pad
        enc = Cipher(algorithms.AES(b'0123456789abcdef'), modes.CBC(b'abcdef0123456789')).encryptor()
        cipher = enc.update(padded) + enc.finalize()
        out = _decrypt_media_bytes(cipher, {'key': '0123456789abcdef', 'iv': 'abcdef0123456789'})
        self.assertEqual(out, plain)


if __name__ == '__main__':
    unittest.main()
