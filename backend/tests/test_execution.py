"""执行链路回归测试：使用内存数据库，不访问站点或生产数据。"""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.engine.runner import execute_run
from app.engine.workflow import GraphError, run_graph, validate_graph
from app.models import Base, Project, Run, Task
from app.tasks import queue
from app.tasks.worker import Worker


GRAPH = {"nodes": [{"id": "start", "type": "flow.start", "config": {}}], "edges": []}


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.sessions()
        self.project = Project(tenant_id="tenant", name="test")
        self.db.add(self.project)
        self.db.flush()
        self.run = Run(tenant_id="tenant", project_id=self.project.id, graph_snapshot=GRAPH)
        self.db.add(self.run)
        self.db.flush()
        self.task = queue.enqueue(self.db, tenant_id="tenant", project_id=self.project.id, run_id=self.run.id)
        self.runner_session = patch("app.engine.runner.SessionLocal", self.sessions)
        self.runner_session.start()
        self.notify = patch("app.services.notifier.notify_event")
        self.notify.start()

    def tearDown(self):
        self.notify.stop()
        self.runner_session.stop()
        self.db.close()
        self.engine.dispose()

    def claim(self):
        return queue.claim_next(self.db, worker_id="worker")

    def refresh(self):
        self.db.expire_all()
        return self.db.get(Task, self.task.id), self.db.get(Run, self.run.id)

    def test_success_persists_task_in_execution_session(self):
        execute_run(self.run.id, task=self.claim())
        task, run = self.refresh()
        self.assertEqual((task.status, run.status), ("completed", "completed"))
        self.assertIsNone(task.lease_until)
        self.assertIsNotNone(run.started_at)

    def test_transient_failure_retries_and_can_complete(self):
        task = self.claim()
        with patch("app.engine.workflow.execute_node", side_effect=httpx.ConnectError("offline")):
            result = execute_run(self.run.id, task=task)
        self.assertEqual(result["status"], "retrying")
        task, run = self.refresh()
        self.assertEqual((task.status, run.status), ("retrying", "retrying"))
        self.assertIsNone(run.finished_at)
        task.next_run_at = datetime.utcnow() - timedelta(seconds=1)
        self.db.commit()
        execute_run(run.id, task=self.claim())
        task, run = self.refresh()
        self.assertEqual((task.status, run.status), ("completed", "completed"))
        self.assertEqual(task.attempts, 2)
        self.assertEqual(run.error, "")

    def test_configuration_failure_does_not_retry(self):
        with patch("app.engine.workflow.execute_node", side_effect=ValueError("bad config")):
            execute_run(self.run.id, task=self.claim())
        task, run = self.refresh()
        self.assertEqual((task.status, run.status), ("failed", "failed"))
        self.assertIsNone(task.lease_until)

    def test_cancel_saves_checkpoint_and_releases_lease(self):
        self.run.cancel_requested = True
        self.db.commit()
        execute_run(self.run.id, task=self.claim())
        task, run = self.refresh()
        self.assertEqual((task.status, run.status), ("canceled", "canceled"))
        self.assertIsNone(task.lease_until)
        self.assertIn("updated_at", run.checkpoint)

    def test_continue_on_error_counts_failure_once(self):
        self.run.graph_snapshot = {"nodes": [{"id": "start", "type": "flow.start", "config": {"continue_on_error": True}}], "edges": []}
        self.db.commit()
        with patch("app.engine.workflow.execute_node", side_effect=ValueError("bad node")):
            result = execute_run(self.run.id, task=self.claim())
        self.assertEqual(result["stats"]["errors"], 1)
        self.assertEqual(len(result["stats"]["nodeReports"]), 1)

    def test_heartbeat_only_renews_owned_tasks(self):
        task = self.claim()
        lease = task.lease_until
        queue.heartbeat(self.db, task.id, worker_id="other")
        self.db.refresh(task)
        self.assertEqual(task.lease_until, lease)
        queue.heartbeat(self.db, task.id, worker_id="worker", extra=60)
        self.db.refresh(task)
        self.assertGreater(task.lease_until, lease)

    def test_worker_heartbeat_renews_running_task(self):
        from app.models import WorkerNode

        worker = Worker(concurrency=1)
        node = WorkerNode(name="test", hostname="test", pid=1)
        self.db.add(node)
        self.db.commit()
        worker.node_id = node.id
        task = queue.claim_next(self.db, worker_id=node.id)
        task.lease_until = datetime.utcnow() - timedelta(seconds=1)
        self.db.commit()
        worker._running.add(task.id)
        try:
            with patch("app.tasks.worker.SessionLocal", self.sessions):
                worker.heartbeat()
            self.db.refresh(task)
            self.assertGreater(task.lease_until, datetime.utcnow())
        finally:
            worker._executor.shutdown()

    def test_cancel_retrying_run_is_terminal(self):
        self.run.status = "retrying"
        self.task.status = "retrying"
        self.db.commit()
        queue.cancel(self.db, "tenant", run_id=self.run.id)
        self.assertEqual(self.run.status, "canceled")
        self.assertIsNotNone(self.run.finished_at)

    def test_reconcile_preserves_failed_state(self):
        self.run.status = "failed"
        self.db.commit()
        self.assertEqual(queue.reconcile_finished_tasks(self.db), 1)
        self.assertEqual(self.task.status, "failed")


class GraphTests(unittest.TestCase):
    def test_invalid_structures_return_errors(self):
        for graph in ([], {"nodes": {}}, {"nodes": [None]}, {"nodes": [{"id": [], "type": []}]}, {"nodes": GRAPH["nodes"], "edges": [{"source": []}]}):
            with self.subTest(graph=graph):
                self.assertTrue(validate_graph(graph))

    def test_duplicate_and_unreachable_nodes(self):
        self.assertTrue(validate_graph({"nodes": GRAPH["nodes"] * 2}))
        self.assertTrue(validate_graph({"nodes": GRAPH["nodes"] + [{"id": "unused", "type": "flow.end"}]}))

    def test_step_limit_is_failure(self):
        from unittest.mock import MagicMock

        rt = MagicMock()
        with self.assertRaises(GraphError):
            run_graph(rt, GRAPH, max_steps=0)


if __name__ == "__main__":
    unittest.main()
