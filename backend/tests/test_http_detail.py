"""Generic detail-page enrichment node tests (no network)."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.engine.http_engine import FetchResult
from app.engine.nodes import n_http_detail


def runtime(items):
    return SimpleNamespace(
        input={}, previous={}, node_outputs={}, vars={}, record={},
        ctx=SimpleNamespace(items=items, state={}, params={}, emit=MagicMock()),
        current_url='', status=0, json_data=None,
        login=MagicMock(), http=MagicMock(), set_html=MagicMock(),
    )


class HttpDetailTests(unittest.TestCase):
    def test_html_mode_merges_fields_and_counts_failures(self):
        items = [
            {'title': 'A', 'url': 'https://example.com/a'},
            {'title': 'B', 'url': 'https://example.com/b'},
        ]
        rt = runtime(items)
        rt.http.request.side_effect = lambda method, url, **kw: (
            FetchResult(url=url, status=200, text='<div class="body">  Hello <b>world</b> </div>')
            if url.endswith('/a') else FetchResult(url=url, status=404, text='')
        )
        result = n_http_detail({'id': 'detail', 'config': {
            'fields': [{'name': 'content', 'selector': '.body', 'attr': 'text'}],
            'delay_ms': 0,
        }}, rt)
        self.assertEqual(result['output'], {'fetched': 1, 'failed': 1, 'skipped': 0, 'total': 2})
        self.assertEqual(items[0]['content'], 'Hello world')
        self.assertNotIn('content', items[1])

    def test_json_mode_supports_template_url_and_json_path(self):
        items = [{'id': '123', 'url': 'https://example.com/thread/123'}]
        rt = runtime(items)
        rt.http.request.return_value = FetchResult(
            url='https://example.com/api/posts?q=123', status=200,
            json_data={'data': [{'attributes': {'contentHtml': '<p>hi</p>'}}]},
        )
        result = n_http_detail({'id': 'detail', 'config': {
            'mode': 'json',
            'url_template': 'https://example.com/api/posts?q={{record.id}}',
            'fields': [{'name': 'content_raw', 'path': 'data.0.attributes.contentHtml'}],
            'delay_ms': 0,
        }}, rt)
        self.assertEqual(result['output']['fetched'], 1)
        args, kwargs = rt.http.request.call_args
        self.assertEqual(args[1], 'https://example.com/api/posts?q=123')
        self.assertEqual(items[0]['content_raw'], '<p>hi</p>')


if __name__ == '__main__':
    unittest.main()
