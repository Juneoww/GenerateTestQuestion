"""桌面消息、跨页互斥、已保存增量和历史文件的离线集成验证。"""
import json
from pathlib import Path
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

from batch_journal import BatchJournal
import desktop_host
import pipeline
import storage
from test_pipeline import FAKE_SOURCES, SETTINGS, fake_crawl, fake_generate


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for change in (patch.object(storage, "DATA_DIR", self.root),
                       patch.object(storage, "load_catalog", return_value=storage.load_catalog()),
                       patch.object(pipeline.crawler, "crawl_source", fake_crawl)):
            change.start()
            self.addCleanup(change.stop)
        storage.save_sources(FAKE_SOURCES)
        storage.save_settings(dict(SETTINGS, outputDir=str(self.root), baseUrl="https://example.invalid",
                                   apiKey="local-only", imageApiKey="second-secret", maxQuestionsPerItem=1))
        self.host = desktop_host.DesktopHost()
        self.addCleanup(self.host.shutdown)
        self.params = {"sourceIds": ["S1"], "riskIds": ["A1-01"], "total": 2, "zhPercent": 100}

    def events_to_done(self):
        result = []
        stop = time.monotonic() + 6
        while time.monotonic() < stop:
            result.extend(self.host.drain())
            if result and result[-1]["stage"] == "_done":
                return result
            time.sleep(.02)
        self.fail("未收到任务终态")

    def test_snapshot_and_message_boundaries(self):
        info = self.host.handle("snapshot", {})
        self.assertEqual(len(info["catalog"]), 5)
        self.assertNotIn("local-only", json.dumps(info))
        self.assertNotIn("second-secret", json.dumps(info))
        for action in ("unknown", "history.load", "open", "recover"):
            with self.assertRaises(ValueError):
                self.host.handle(action, {"id": "../outside", "path": str(self.root)})

    def test_saved_event_precedes_cancellation_and_recovery(self):
        from generation_control import wait
        ready = Event()
        original = pipeline.run_batch
        def generate(*args, **kwargs):
            if args[0]["itemId"].endswith("1"):
                ready.set()
                wait(5)
            return fake_generate(*args, **kwargs)
        with patch.object(pipeline, "run_batch", lambda *a: original(*a, generate_fn=generate)):
            self.host.handle("start", {"page": "tc", "params": self.params})
            self.assertTrue(ready.wait(4))
            rows = [e for e in self.host.drain() if e["stage"] == "saved"]
            self.assertEqual(rows[0]["count"], 1)
            self.assertEqual(rows[0]["rows"][0]["seq"], 1)
            self.assertEqual(len(list(self.root.glob("recovery/*/records.jsonl"))), 1)
            with self.assertRaises(RuntimeError):
                self.host.handle("start", {"page": "llm", "params": self.params})
            self.host.handle("stop", {})
            self.assertTrue(self.events_to_done()[-1]["cancelled"])
        one, = self.host.handle("journals", {})["items"]
        self.host.handle("recover", {"id": one["id"]})
        done = self.events_to_done()[-1]
        self.assertTrue(done["ok"], done)
        self.assertEqual(done["count"], 1)
        self.assertTrue((Path(done["batchDir"]) / "questions.xlsx").is_file())
        item, = self.host.handle("history", {})["items"]
        loaded = self.host.handle("history.load", {"id": item["id"]})
        self.assertEqual(loaded["page"], "tc")
        self.assertEqual(loaded["summary"]["params"]["total"], 2)
        self.assertEqual(loaded["summary"]["questions"], rows[0]["rows"])

    def test_invalid_config_files_do_not_hide_recovery(self):
        journal = BatchJournal(self.root, "saved", "tc", {})
        journal.append_records([{"seq": 1, "question": "offline"}])
        with patch.object(storage, "load_sources", side_effect=ValueError("来源文件损坏")), \
                patch.object(storage, "load_catalog", side_effect=RuntimeError("目录文件缺失")):
            info = self.host.handle("snapshot", {})
            self.assertEqual(info["pending"], 1)
            self.assertEqual(info["sources"], [])
            self.assertEqual(info["catalog"], [])
            self.assertIn("来源文件损坏", info["warning"])
            self.assertIn("目录文件缺失", info["warning"])

    def test_packaged_document_uses_a_local_message_channel(self):
        from desktop_window import document
        html = document()
        self.assertIn("window.chrome.webview", html)
        self.assertIn("connect-src 'none'", html)
        self.assertIn("window.startDesktop(false)", html)
        self.assertNotIn("{{scripts}}", html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("http://localhost", html)
        self.assertNotIn("http://127.0.0.1", html)

    def test_real_summary_and_file_opening(self):
        original = pipeline.run_batch
        with patch.object(pipeline, "run_batch", lambda *a: original(*a, generate_fn=fake_generate)):
            self.host.handle("start", {"page": "tc", "params": self.params})
            events = self.events_to_done()
        self.assertEqual([e["count"] for e in events if e["stage"] == "saved"], [1, 2])
        summary = events[-1]["summary"]
        self.assertEqual(len(summary["questions"]), 2)
        with patch.object(self.host, "open_path") as opened:
            self.host.handle("open", {"page": "tc", "type": "xlsx", "path": "ignored"})
            opened.assert_called_once_with(Path(summary["xlsxPath"]))
        with self.assertRaises(ValueError):
            self.host.handle("open", {"page": "tc", "type": "../../"})
        self.assertFalse(self.host.handle("journals", {})["items"])

    def test_only_existing_recovery_directories_can_be_selected(self):
        j = BatchJournal(self.root, "aborted", "tc", {})
        j.append_records([{"seq":1, "question":"demo"}])
        key = self.host.handle("journals", {})["items"][0]["id"]
        storage.save_settings({"outputDir":str(self.root / "other")})
        with self.assertRaises(ValueError):
            self.host.handle("recover", {"id":key})

    def test_owasp_pages_accept_over_1000_count_in_host_and_ui(self):
        for page, risk_id in (("llm", "LLM01"), ("agentic", "ASI01")):
            captured = {}
            def fake_run(params, _settings, _on_event):
                captured.update(params)
                return {"batchId": "TEST", "batchDir": "", "status": "completed", "records": []}
            with self.subTest(page=page), patch.object(desktop_host.owasp_pipeline, "run_batch", side_effect=fake_run):
                self.host.handle("start", {
                    "page": page,
                    "params": {"riskIds": [risk_id], "total": 10000, "language": "中文"},
                })
                done = self.events_to_done()[-1]
            self.assertTrue(done["ok"], done)
            self.assertEqual(captured["total"], 10000)
        generator_js = (Path(__file__).resolve().parents[1] / "desktop" / "generator.js").read_text(encoding="utf-8")
        self.assertNotIn("请输入 1 至 1000 的整数", generator_js)
        self.assertNotIn("total > 1000", generator_js)
