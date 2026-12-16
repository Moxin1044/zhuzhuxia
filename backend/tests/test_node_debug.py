import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.deps import Principal
from app.engine.http_engine import FetchResult
from app.engine.workflow import GraphError, upstream_graph
from app.models import Base, Project, Run, Workflow
from app.routers.compat_data import debug_node


GRAPH = {
    'nodes': [
        {'id': 'start', 'type': 'flow.start', 'config': {'url': 'https://example.com/source'}},
        {'id': 'request', 'type': 'http.request', 'config': {}},
        {'id': 'extract', 'type': 'extract.list', 'config': {}},
        {'id': 'store', 'type': 'data.store', 'config': {}},
        {'id': 'page', 'type': 'paginate', 'config': {}},
    ],
    'edges': [{'source': a, 'target': b} for a, b in [('start', 'request'), ('request', 'extract'), ('extract', 'store'), ('store', 'page'), ('page', 'request')]],
}


class DebugPathTests(unittest.TestCase):
    def test_debug_cuts_downstream_nodes_and_pagination_loop(self):
        graph = upstream_graph(GRAPH, GRAPH['nodes'][1])
        self.assertEqual([node['id'] for node in graph['nodes']], ['start', 'request'])
        self.assertEqual(graph['edges'], [{'source': 'start', 'target': 'request'}])

    def test_disconnected_debug_target_reports_missing_connection(self):
        graph = deepcopy(GRAPH)
        graph['nodes'].append({'id': 'unconnected', 'type': 'http.request', 'config': {}})
        with self.assertRaisesRegex(GraphError, '未连接'):
            upstream_graph(graph, graph['nodes'][-1])


class NodeDebugTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        self.project = Project(tenant_id='tenant', created_by='user', name='debug-test', config={})
        self.db.add(self.project)
        self.db.flush()
        self.workflow = Workflow(tenant_id='tenant', project_id=self.project.id, graph=GRAPH)
        self.db.add(self.workflow)
        self.db.flush()
        self.project.workflow_id = self.workflow.id
        self.db.commit()
        self.principal = Principal(
            user=SimpleNamespace(id='user', role='operator'),
            tenant=SimpleNamespace(id='tenant'),
        )

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_project_debug_loads_upstream_before_http(self):
        response = FetchResult(url='https://example.com/source', status=200, text='ok')
        with patch('app.engine.http_engine.HttpClient.request', return_value=response) as request:
            result = debug_node({'project_id': self.project.id, 'node': GRAPH['nodes'][1]}, self.principal, self.db)
        self.assertTrue(result['ok'], result)
        self.assertEqual(request.call_args.args[:2], ('GET', 'https://example.com/source'))
        self.assertEqual(result['upstream_nodes'], ['start'])
        self.assertEqual(result['input']['url'], 'https://example.com/source')
        self.assertEqual(self.db.scalar(select(Run)).status, 'completed')

    def test_debug_uses_unsaved_canvas_not_old_saved_workflow(self):
        graph = deepcopy(GRAPH)
        graph['nodes'][0]['config']['url'] = 'https://example.com/edited'
        with patch('app.engine.http_engine.HttpClient.request', return_value=FetchResult(url='https://example.com/edited', status=200)) as request:
            result = debug_node({'project_id': self.project.id, 'node': graph['nodes'][1], 'graph': graph}, self.principal, self.db)
        self.assertTrue(result['ok'], result)
        self.assertEqual(request.call_args.args[1], 'https://example.com/edited')
        self.assertEqual(self.workflow.graph['nodes'][0]['config']['url'], 'https://example.com/source')

    def test_failed_debug_is_not_marked_completed(self):
        with patch('app.engine.http_engine.HttpClient.request', return_value=FetchResult(url='https://example.com/source', status=500)):
            result = debug_node({'project_id': self.project.id, 'node': GRAPH['nodes'][1]}, self.principal, self.db)
        self.assertFalse(result['ok'])
        self.assertEqual(self.db.scalar(select(Run)).status, 'failed')

    def test_preview_recognizes_upstream_json_without_executing_target(self):
        graph = deepcopy(GRAPH)
        graph['nodes'][2] = {'id': 'extract', 'type': 'extract.json', 'config': {'path': '$.not_configured_yet'}}
        with patch('app.engine.http_engine.HttpClient.request', return_value=FetchResult(url='https://example.com/source', status=200, json_data={'items': [{'title': 'Book'}]})):
            result = debug_node({'project_id': self.project.id, 'graph': graph, 'node': graph['nodes'][2], 'preview_input': True}, self.principal, self.db)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['source'], {'items': [{'title': 'Book'}]})
        self.assertEqual(result['upstream_nodes'], ['start', 'request'])


if __name__ == '__main__':
    unittest.main()
