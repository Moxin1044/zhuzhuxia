import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.engine.runner import execute_run
from app.models import Base, InboxMessage, Project, Run
from app.services.run_inbox import publish_run_status
from app.tasks.scheduler import reap_stale_runs


class RunInboxTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.sessions()
        self.project = Project(id='project', tenant_id='tenant', name='采集项目', created_by='owner')
        self.run = Run(id='run', tenant_id='tenant', project_id='project', created_by='operator',
                       graph_snapshot={'nodes': [{'id': 'start', 'type': 'flow.start', 'config': {}}], 'edges': []})
        self.db.add_all([self.project, self.run])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def messages(self):
        self.db.expire_all()
        return self.db.scalars(select(InboxMessage)).all()

    def execute(self):
        with patch('app.engine.runner.SessionLocal', self.sessions), patch('app.services.notifier.notify_event'):
            return execute_run('run')

    def test_start_and_completion_sent_to_owner_and_initiator_not_tenant_broadcast(self):
        self.assertEqual(self.execute()['status'], 'completed')
        rows = self.messages()
        self.assertEqual(len(rows), 4)
        self.assertEqual({row.user_id for row in rows}, {'owner', 'operator'})
        self.assertEqual({row.payload['event'] for row in rows}, {'run.running', 'run.completed'})
        self.assertTrue(all(row.payload['project_id'] == 'project' and row.payload['run_id'] == 'run' for row in rows))

    def test_failure_and_missing_workflow_are_not_silent(self):
        with patch('app.engine.workflow.execute_node', side_effect=ValueError('invalid config')):
            self.assertEqual(self.execute()['status'], 'failed')
        self.assertIn('run.failed', {row.payload['event'] for row in self.messages()})

    def test_empty_graph_reports_failure(self):
        self.run.graph_snapshot = {}
        self.db.commit()
        self.assertFalse(self.execute()['ok'])
        self.assertEqual({row.payload['event'] for row in self.messages()}, {'run.failed'})

    def test_repeated_status_is_deduplicated_and_reads_are_independent(self):
        publish_run_status(self.db, self.run, self.project, 'completed')
        publish_run_status(self.db, self.run, self.project, 'completed')
        self.db.commit()
        rows = self.messages()
        self.assertEqual(len(rows), 2)
        rows[0].read_at = datetime.utcnow()
        self.db.commit()
        self.assertIsNone(rows[1].read_at)

    def test_same_owner_gets_one_message(self):
        self.run.created_by = 'owner'
        publish_run_status(self.db, self.run, self.project, 'running')
        self.db.commit()
        self.assertEqual(len(self.messages()), 1)

    def test_scheduler_recovery_sends_failure(self):
        self.run.status = 'running'
        self.run.heartbeat_at = datetime.utcnow() - timedelta(hours=1)
        self.db.commit()
        self.assertEqual(reap_stale_runs(self.db), 1)
        self.assertEqual({row.payload['event'] for row in self.messages()}, {'run.failed'})
