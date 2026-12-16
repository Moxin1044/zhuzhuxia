"""Node-to-node input binding without network requests or production database writes."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.engine.http_engine import FetchResult
from app.engine.nodes import n_api_request, n_http_request
from app.engine.runtime import resolve
from app.engine.workflow import run_graph


def runtime(input_data=None):
    return SimpleNamespace(
        input=input_data if input_data is not None else {},
        previous={}, node_outputs={}, vars={}, record={},
        ctx=SimpleNamespace(state={}, params={}, emit=MagicMock()),
        current_url='', status=0, json_data=None,
        login=MagicMock(), http=MagicMock(), set_html=MagicMock(),
    )


class InputReferenceTests(unittest.TestCase):
    def test_full_reference_preserves_types_and_does_not_alias_source(self):
        source = {'json': {'headers': {'X-Token': 'abc'}, 'values': [0, False, None], '中文': '值'}}
        rt = runtime(source)
        self.assertEqual(resolve('{{input.json.values}}', rt), [0, False, None])
        self.assertIs(resolve('{{input.json.values[1]}}', rt), False)
        self.assertIsNone(resolve('{{input.json.values[2]}}', rt))
        self.assertEqual(resolve('{{input.json.中文}}', rt), '值')
        self.assertEqual(resolve('{"enabled": {{input.json.values[1]}}, "value": {{input.json.values[2]}}}', rt), '{"enabled": false, "value": null}')
        resolved = resolve('{{input.json.headers}}', rt)
        resolved['X-Token'] = 'changed'
        self.assertEqual(source['json']['headers']['X-Token'], 'abc')

    def test_embedded_and_named_node_references(self):
        rt = runtime({'token': 'abc'})
        rt.node_outputs = {'login_node': {'output': {'token': 'xyz'}}}
        rt.previous = {'id': 'login_node', 'status': 'success'}
        self.assertEqual(resolve('Bearer {{input.token}}', rt), 'Bearer abc')
        self.assertEqual(resolve('{{nodes.login_node.output.token}}', rt), 'xyz')
        self.assertEqual(resolve('{{previous.id}}', rt), 'login_node')

    def test_http_reuses_url_and_binds_headers_params_json_body(self):
        rt = runtime({'url': 'https://example.com/inherited', 'json': {
            'token': 'abc', 'params': {'page': 0, 'enabled': False},
            'payload': {'items': [1, 2]}, 'timeout': 17,
        }})
        rt.http.request.return_value = FetchResult(url=rt.input['url'], status=200, json_data={'ok': True})
        result = n_http_request({'id': 'request', 'config': {
            'method': 'POST', 'headers': {'Authorization': 'Bearer {{input.json.token}}'},
            'params': '{{input.json.params}}', 'body': '{{input.json.payload}}',
            'body_type': 'json', 'timeout': '{{input.json.timeout}}',
        }}, rt)
        args, kwargs = rt.http.request.call_args
        self.assertEqual(args, ('POST', 'https://example.com/inherited'))
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer abc'})
        self.assertEqual(kwargs['params'], {'page': 0, 'enabled': False})
        self.assertEqual(kwargs['json_body'], {'items': [1, 2]})
        self.assertEqual(kwargs['timeout'], 17)
        self.assertEqual(result['output']['json'], {'ok': True})

    def test_manual_url_wins_and_false_json_body_is_preserved(self):
        rt = runtime({'url': 'https://example.com/inherited', 'payload': False})
        rt.http.request.return_value = FetchResult(url='https://example.com/manual', status=200)
        n_http_request({'config': {'url': 'https://example.com/manual', 'method': 'POST', 'body_type': 'json', 'body': '{{input.payload}}'}}, rt)
        self.assertEqual(rt.http.request.call_args.args[1], 'https://example.com/manual')
        self.assertIs(rt.http.request.call_args.kwargs['json_body'], False)

    def test_api_reuses_start_url_and_exposes_response_data(self):
        rt = runtime({'url': 'https://example.com/api'})
        rt.http.request.return_value = FetchResult(url=rt.input['url'], status=200, json_data={'token': 'token-value'})
        result = n_api_request({'config': {}}, rt)
        self.assertEqual(rt.http.request.call_args.args[1], 'https://example.com/api')
        self.assertEqual(result['output']['json']['token'], 'token-value')
        self.assertEqual(result['output']['url'], 'https://example.com/api')


class BranchInputTests(unittest.TestCase):
    def test_each_branch_receives_its_own_predecessor(self):
        ctx = MagicMock()
        ctx.stats = {'errors': 0}
        ctx.snapshot_stats.return_value = {}
        rt = runtime()
        rt.ctx = ctx
        rt.snapshot = lambda: {}
        graph = {
            'nodes': [{'id': name, 'type': 'flow.start' if name == 'start' else 'util.log'} for name in ['start', 'left', 'right', 'left_end', 'right_end']],
            'edges': [{'source': source, 'target': target} for source, target in [('start', 'left'), ('start', 'right'), ('left', 'left_end'), ('right', 'right_end')]],
        }
        inputs = {}

        def execute(node, current):
            inputs[node['id']] = (dict(current.input), current.previous.get('id'))
            return {'status': 'success', 'output': {'value': node['id']}}

        with patch('app.engine.workflow.execute_node', side_effect=execute):
            run_graph(rt, graph)
        self.assertEqual(inputs['left_end'], ({'value': 'left'}, 'left'))
        self.assertEqual(inputs['right_end'], ({'value': 'right'}, 'right'))
        self.assertEqual(rt.node_outputs['left']['output'], {'value': 'left'})

    def test_nodes_without_output_pass_input_through(self):
        ctx = MagicMock()
        ctx.stats = {'errors': 0}
        ctx.snapshot_stats.return_value = {}
        rt = runtime()
        rt.ctx = ctx
        rt.snapshot = lambda: {}
        graph = {'nodes': [{'id': 'start', 'type': 'flow.start'}, {'id': 'delay', 'type': 'util.delay'}, {'id': 'end', 'type': 'flow.end'}], 'edges': [{'source': 'start', 'target': 'delay'}, {'source': 'delay', 'target': 'end'}]}
        seen = []

        def execute(node, current):
            if node['id'] == 'start':
                return {'output': {'token': 'keep-me'}}
            seen.append(current.input)
            return {'status': 'success'}

        with patch('app.engine.workflow.execute_node', side_effect=execute):
            run_graph(rt, graph)
        self.assertEqual(seen, [{'token': 'keep-me'}, {'token': 'keep-me'}])


if __name__ == '__main__':
    unittest.main()
