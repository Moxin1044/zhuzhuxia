import unittest
import json
from pathlib import Path
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api_contract import require_business_scope
from app.db import get_db
from app.engine.nodes import REGISTRY, NodeSpec
from app.engine.workflow import validate_graph
from app.engine.http_engine import FetchResult
from app.engine.runner import execute_run
from app.models import ApiToken, Base, ExportJob, Project, Record, Run, Schedule, Task, Tenant, User
from app.routers import auth, compat_ops, public_api
from app.security import hash_api_token
from app.services.quotas import effective_quota


class PublicApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        self.db.add_all([Tenant(id='tenant', name='Tenant', slug='tenant'), Tenant(id='other', name='Other', slug='other')])
        self.db.add_all([User(id='user', tenant_id='tenant', username='user', role='operator'),
                         User(id='peer', tenant_id='tenant', username='peer', role='operator'),
                         User(id='viewer', tenant_id='tenant', username='viewer', role='viewer')])
        self.db.commit()
        self.project = Project(id='project', tenant_id='tenant', name='mine', created_by='user')
        self.peer = Project(id='peer-project', tenant_id='tenant', name='peer', created_by='peer')
        self.foreign = Project(id='foreign', tenant_id='other', name='foreign', created_by='user')
        self.db.add_all([self.project, self.peer, self.foreign])
        self.db.commit()
        app = FastAPI()
        app.include_router(public_api.router, prefix='/api')
        app.include_router(auth.router, prefix='/api')
        app.include_router(compat_ops.router, prefix='/api', dependencies=[Depends(require_business_scope)])
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def token(self, scopes=None, user='user', tenant='tenant', expired=False):
        raw = f'test-token-{len(self.db.scalars(select(ApiToken)).all())}'
        self.db.add(ApiToken(user_id=user, tenant_id=tenant, token_hash=hash_api_token(raw), scopes=scopes or [],
                             expires_at=datetime.utcnow() - timedelta(days=1) if expired else None))
        self.db.commit()
        return {'X-API-Token': raw}

    def test_auth_required_invalid_and_expired(self):
        self.assertEqual(self.client.get('/api/v1/projects').status_code, 401)
        self.assertEqual(self.client.get('/api/v1/projects', headers={'X-API-Token': 'invalid'}).status_code, 401)
        self.assertEqual(self.client.get('/api/v1/projects', headers=self.token(expired=True)).status_code, 401)

    def test_guide_available_to_authenticated_users_without_repository_access(self):
        self.assertEqual(self.client.get('/api/v1/guide').status_code, 401)
        response = self.client.get('/api/v1/guide', headers=self.token(['data:read']))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('X-API-Token', response.json()['markdown'])

    def test_token_tenant_must_match_user(self):
        self.assertEqual(self.client.get('/api/v1/projects', headers=self.token(tenant='other')).status_code, 401)

    def test_restricted_token_cannot_mint_full_access_token(self):
        response = self.client.post('/api/auth/api-tokens', headers=self.token(['projects:read']),
                                    json={'name': 'escalation', 'scopes': ['*']})
        self.assertEqual(response.status_code, 403, response.text)

    def test_user_project_isolation_and_scope(self):
        headers = self.token(['projects:read'])
        response = self.client.get('/api/v1/projects', headers=headers)
        self.assertEqual([p['id'] for p in response.json()], ['project'])
        for project_id in ['peer-project', 'foreign']:
            self.assertEqual(self.client.get(f'/api/v1/projects/{project_id}', headers=headers).status_code, 404)
        self.assertEqual(self.client.post('/api/v1/projects', json={'name': 'denied'}, headers=headers).status_code, 403)
        self.assertEqual(self.client.post('/api/projects', json={'name': 'denied'}, headers=headers).status_code, 403)

    def test_wildcard_scope_does_not_bypass_viewer_role(self):
        headers = self.token(['*'], user='viewer')
        self.assertEqual(self.client.get('/api/v1/tools', headers=headers).status_code, 200)
        self.assertEqual(self.client.post('/api/v1/projects', json={'name': 'denied'}, headers=headers).status_code, 403)

    def test_create_and_trigger_project(self):
        headers = self.token(['projects:write', 'runs:write', 'runs:read'])
        created = self.client.post('/api/v1/projects', headers=headers, json={'name': 'created', 'start_url': 'https://example.com'})
        self.assertEqual(created.status_code, 200, created.text)
        project_id = created.json()['id']
        response = self.client.post(f'/api/v1/projects/{project_id}/runs', headers=headers, json={'params': {'test': True}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'queued')
        run_id = response.json()['id']
        self.assertEqual(self.client.get(f'/api/v1/runs/{run_id}', headers=headers).status_code, 200)

    def test_tasks_scoped_and_paginated(self):
        for i, project_id in enumerate(['project', 'project', 'peer-project', 'foreign']):
            self.db.add(Task(id=f'task-{i}', tenant_id='other' if project_id == 'foreign' else 'tenant', project_id=project_id, kind='run'))
        self.db.commit()
        headers = self.token(['runs:read'])
        first = self.client.get('/api/v1/tasks?limit=1&offset=0', headers=headers)
        second = self.client.get('/api/v1/tasks?limit=1&offset=1', headers=headers)
        self.assertEqual(len(first.json()), 1)
        self.assertEqual(len(second.json()), 1)
        self.assertNotEqual(first.json()[0]['id'], second.json()[0]['id'])
        self.assertEqual(first.json()[0]['project_id'], 'project')
        self.assertEqual(self.client.get('/api/v1/tasks?limit=0', headers=headers).status_code, 422)

    def test_schedule_and_run_mutations_cannot_access_peer(self):
        self.db.add(Run(id='peer-run', tenant_id='tenant', project_id='peer-project', status='queued'))
        self.db.add(Task(id='peer-task', tenant_id='tenant', project_id='peer-project', kind='run'))
        self.db.add(Schedule(id='peer-schedule', tenant_id='tenant', project_id='peer-project', name='peer', cron='0 3 * * *'))
        self.db.commit()
        headers = self.token(['*'])
        for path in ['/runs/peer-run/cancel', '/runs/peer-run/retry', '/tasks/peer-task/cancel', '/tasks/peer-task/retry', '/schedules/peer-schedule/run-now']:
            self.assertEqual(self.client.post('/api/v1' + path, headers=headers).status_code, 404, path)
        self.assertEqual(self.client.patch('/api/v1/schedules/peer-schedule', headers=headers, json={'enabled': False}).status_code, 404)
        self.assertEqual(self.client.delete('/api/v1/schedules/peer-schedule', headers=headers).status_code, 404)

    def test_records_pagination_and_isolation(self):
        for i in range(3):
            self.db.add(Record(tenant_id='tenant', project_id='project', data={'i': i}, unique_key=str(i), content_hash=str(i)))
        self.db.commit()
        headers = self.token(['data:read'])
        response = self.client.get('/api/v1/projects/project/records?page=2&page_size=2', headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['total'], 3)
        self.assertEqual(len(response.json()['items']), 1)
        self.assertEqual(self.client.get('/api/v1/projects/peer-project/records', headers=headers).status_code, 404)

    def test_exports_are_project_scoped(self):
        self.db.add(ExportJob(id='peer-export', tenant_id='tenant', project_id='peer-project', fmt='csv'))
        self.db.commit()
        headers = self.token(['*'])
        self.assertEqual(self.client.get('/api/v1/exports', headers=headers).json(), [])
        self.assertEqual(self.client.get('/api/v1/exports/peer-export/download', headers=headers).status_code, 404)
        self.assertEqual(self.client.delete('/api/v1/exports/peer-export', headers=headers).status_code, 404)

    def test_future_tools_discovered_and_executable_without_api_whitelist(self):
        spec = NodeSpec(type='test.future', label='future', category='test', description='test',
                        runner=lambda node, rt: {'status': 'success', 'output': {'previous': rt.input, 'config': node['config']}})
        with patch.dict(REGISTRY, {'test.future': spec}):
            headers = self.token(['tools:read', 'tools:write'])
            catalog = self.client.get('/api/v1/tools', headers=headers).json()['items']
            self.assertIn('test.future', [tool['type'] for tool in catalog])
            result = self.client.post('/api/v1/tools/test.future/execute', headers=headers,
                                      json={'project_id': 'project', 'config': {'x': 1}, 'input': {'step': 1}})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertTrue(result.json()['ok'], result.text)
            self.assertEqual(result.json()['output'], {'previous': {'step': 1}, 'config': {'x': 1}})
            self.assertEqual(self.client.post('/api/v1/tools/test.future/execute', headers=headers,
                             json={'project_id': 'peer-project'}).status_code, 404)
            self.assertEqual(self.client.post('/api/v1/tools/test.future/execute', headers=self.token(['tools:read']),
                             json={'project_id': 'project'}).status_code, 403)

    def test_count_quotas_removed_but_safety_limits_retained(self):
        self.assertEqual(effective_quota({'tenants': 1, 'max_projects': 2, 'tasks': 3, 'runs_per_day': 4, 'concurrency': 2}), {'concurrency': 2})

    def test_html_tool_output_can_feed_extraction_in_a_followup_call(self):
        headers = self.token(['tools:write'])
        result = self.client.post('/api/v1/tools/extract.list/execute', headers=headers, json={
            'project_id': 'project',
            'input': {'url': 'https://example.com', 'body': '<article><h2>Product A</h2></article>'},
            'config': {'container': 'article', 'fields': [{'name': 'title', 'selector': 'h2', 'kind': 'css'}]},
        })
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(result.json()['ok'], result.text)
        self.assertEqual(result.json()['output']['items'][0]['title'], 'Product A')

    def test_openapi_includes_v1_operations_and_tool_schema(self):
        schema = self.client.app.openapi()
        self.assertIn('/api/v1/projects/{project_id}/records', schema['paths'])
        call = schema['paths']['/api/v1/tools/{tool_type}/execute']['post']
        self.assertIn('requestBody', call)
        self.assertIn('X-API-Token', [p['name'] for p in call['parameters']])

    def test_documented_workflow_uses_registered_tools_and_valid_graph(self):
        example = Path(__file__).resolve().parents[2] / 'docs' / 'examples' / 'workflow.json'
        graph = json.loads(example.read_text(encoding='utf-8'))['graph']
        self.assertEqual(validate_graph(graph), [])
        self.assertTrue(all(node['type'] in REGISTRY for node in graph['nodes']))

    def test_documented_workflow_runs_and_records_are_readable_via_api(self):
        headers = self.token(['*'])
        created = self.client.post('/api/v1/projects', headers=headers, json={'name': 'end-to-end'}).json()
        example = Path(__file__).resolve().parents[2] / 'docs' / 'examples' / 'workflow.json'
        payload = json.loads(example.read_text(encoding='utf-8'))
        saved = self.client.put(f"/api/v1/projects/{created['id']}/workflow", headers=headers, json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        triggered = self.client.post(f"/api/v1/projects/{created['id']}/runs", headers=headers,
                                     json={'params': {'url': 'https://example.com'}}).json()
        with patch('app.engine.runner.SessionLocal', lambda: Session(self.engine, expire_on_commit=False)), \
                patch('app.engine.http_engine.HttpClient.request', return_value=FetchResult(
                    url='https://example.com', status=200, text='<h1>API example</h1>')), \
                patch('app.services.notifier.notify_event'):
            result = execute_run(triggered['id'])
        self.assertEqual(result['status'], 'completed', result)
        records = self.client.get(f"/api/v1/projects/{created['id']}/records", headers=headers).json()
        self.assertEqual(records['total'], 1, records)
        self.assertEqual(records['items'][0]['data']['title'], 'API example')
