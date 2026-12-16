import unittest
from unittest.mock import patch

from fastapi import WebSocketDisconnect
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Project, Run, RunEvent, Task, TakeoverSession
from app.routers import ws


class Socket:
    def __init__(self, actions=()):
        self.actions = iter(actions)
        self.messages = []
        self.code = None

    async def accept(self):
        pass

    async def send_json(self, value):
        self.messages.append(value)

    async def receive_json(self):
        try:
            return next(self.actions)
        except StopIteration:
            raise WebSocketDisconnect()

    async def close(self, code):
        self.code = code


class WebSocketTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.principal = {'tenant_id': 'tenant', 'user_id': 'alice', 'role': 'operator'}
        with self.sessions() as db:
            db.add_all([
                Project(id='own', tenant_id='tenant', created_by='alice', name='own'),
                Project(id='other', tenant_id='tenant', created_by='bob', name='other'),
                Project(id='foreign', tenant_id='foreign', created_by='alice', name='foreign'),
            ])
            for project in ('own', 'other', 'foreign'):
                tenant = 'foreign' if project == 'foreign' else 'tenant'
                db.add(Run(id=project, tenant_id=tenant, project_id=project, status='running'))
                db.add(Task(tenant_id=tenant, project_id=project, run_id=project, status='queued'))
            db.add(TakeoverSession(id='takeover', tenant_id='tenant', run_id='other'))
            db.commit()
        self.db_patch = patch.object(ws, 'SessionLocal', self.sessions)
        self.auth_patch = patch.object(ws, 'ws_principal', return_value=self.principal)
        self.db_patch.start()
        self.auth_patch.start()

    def tearDown(self):
        self.auth_patch.stop()
        self.db_patch.stop()
        self.engine.dispose()

    async def test_other_owner_and_foreign_runs_are_rejected(self):
        for run_id in ('other', 'foreign'):
            socket = Socket()
            await ws.run_stream(socket, run_id, token='test', since=0)
            self.assertEqual(socket.code, 4401)
            self.assertFalse(any(m['type'] == 'ready' for m in socket.messages))

    async def test_admin_can_see_tenant_but_not_foreign(self):
        self.principal['role'] = 'admin'
        with self.sessions() as db:
            self.assertIsNotNone(ws._visible_run(db, self.principal, 'other'))
            self.assertIsNone(ws._visible_run(db, self.principal, 'foreign'))

    async def test_queue_is_filtered_by_owner(self):
        socket = Socket()
        await ws.queue_stream(socket, token='test')
        self.assertEqual(socket.messages[0]['data']['positions'], {'queued': 1})

    async def test_takeover_of_other_project_is_rejected(self):
        socket = Socket()
        await ws.takeover_stream(socket, 'takeover', token='test')
        self.assertEqual(socket.code, 4401)

    async def test_viewer_cannot_cancel(self):
        self.principal['role'] = 'viewer'
        socket = Socket([{'action': 'cancel'}])
        await ws.run_stream(socket, 'own', token='test', since=0)
        with self.sessions() as db:
            self.assertFalse(db.get(Run, 'own').cancel_requested)
        self.assertTrue(any(m['type'] == 'error' for m in socket.messages))

    async def test_owner_can_cancel(self):
        socket = Socket([{'action': 'cancel'}])
        await ws.run_stream(socket, 'own', token='test', since=0)
        with self.sessions() as db:
            self.assertTrue(db.get(Run, 'own').cancel_requested)

    async def test_finished_stream_drains_all_batches_and_respects_cursor(self):
        with self.sessions() as db:
            db.get(Run, 'own').status = 'completed'
            db.add_all([RunEvent(tenant_id='tenant', run_id='own', message=str(i)) for i in range(401)])
            db.commit()
        for since, count in ((0, 401), (200, 201), (401, 0)):
            socket = Socket()
            await ws.run_stream(socket, 'own', token='test', since=since)
            ids = [event['id'] for msg in socket.messages if msg['type'] == 'events' for event in msg['items']]
            self.assertEqual(len(ids), count)
            self.assertEqual(len(set(ids)), count)
            self.assertEqual(socket.messages[-1]['type'], 'finished')
