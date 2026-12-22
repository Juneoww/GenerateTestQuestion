"""离线验证来源核验与编辑的并发合并，以及写入失败后的任务解锁。"""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import app
import generation_control
import storage


class SourceVerificationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for module in (storage, app.reporting):
            directory = patch.object(module, "DATA_DIR", Path(folder.name))
            directory.start()
            self.addCleanup(directory.stop)
        storage.save_sources([{"sourceId": "A", "status": "ready"}, {"sourceId": "C"}])
        events = Queue()
        self.host = SimpleNamespace(
            source_tree=Mock(), running=False, events=events,
            _sync_generation_busy=Mock(), _set_status=Mock(), _refresh_all=Mock(), _refresh_sources_table=Mock(),
            _tasks=generation_control.TaskManager(events),
        )
        self.host.source_tree.selection.return_value = ("A",)
        self.addCleanup(self.host._tasks.shutdown)

    def test_verify_respects_concurrent_add_and_disable(self):
        started = Event()
        resume = Event()

        def verify(source, settings):
            started.set()
            if not resume.wait(5):
                raise TimeoutError("等待并发编辑超时")
            return {"sourceId": source["sourceId"], "passed": True, "reason": ""}

        with patch.object(app.crawler, "verify_source", side_effect=verify):
            app.DesktopApplication._verify_async(self.host, False)
            try:
                self.assertTrue(started.wait(3))
                app.DesktopApplication._toggle_disabled(self.host)
                storage.save_sources([*storage.load_sources(), {"sourceId": "B"}])
            finally:
                resume.set()
            done = self.host.events.get(timeout=5)
        self.assertTrue(done["ok"], done)
        states = {source["sourceId"]: source["status"] for source in storage.load_sources()}
        self.assertEqual(states, {"A": "disabled", "B": "pending", "C": "ready"})

    def test_verify_failure_ends_busy_state(self):
        with patch.object(app.crawler, "verify_source", return_value={"sourceId": "A", "passed": True}), \
                patch.object(storage, "save_sources", side_effect=PermissionError("写入失败")):
            app.DesktopApplication._verify_async(self.host, True)
            done = self.host.events.get(timeout=5)
        self.assertFalse(done["ok"])
        with patch.object(app.messagebox, "showerror") as error:
            app.DesktopApplication._finish_verify(self.host, done)
        error.assert_called_once()
        self.assertFalse(self.host.running)
        self.assertTrue(self.host.events.empty())
