"""离线验证逐批落盘、异常恢复、配额和后台任务结束事件，数据仅写入临时目录。"""
import json
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import pipeline
import question_generator
from generation_control import GenerationCancelled, GenerationControl
from test_pipeline import FAKE_SOURCES, SETTINGS, fake_crawl, fake_generate


class SavingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.settings = dict(SETTINGS, outputDir=str(self.root), maxQuestionsPerItem=1)
        self.params = dict(sourceIds=["S1"], riskIds=["A1-01"], total=2, zhPercent=100)
        for replacement in (patch.object(pipeline.storage, "load_sources", return_value=FAKE_SOURCES),
                            patch.object(pipeline.crawler, "crawl_source", fake_crawl)):
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_failure_and_cancellation_preserve_only_accepted_material(self):
        for error in (RuntimeError("断开"), GenerationCancelled()):
            with self.subTest(error=error):
                root = self.root / type(error).__name__
                control = GenerationControl()
                def generate(*args, **kwargs):
                    if args[0]["itemId"].endswith("1"):
                        if isinstance(error, GenerationCancelled):
                            control.cancel()
                        raise error
                    return fake_generate(*args, **kwargs)
                with self.assertRaises(type(error)), control.activate():
                    pipeline.run_batch(self.params, dict(self.settings, outputDir=str(root)),
                                       lambda _: None, generate_fn=generate)
                files = list(root.glob("recovery/*/records.jsonl"))
                self.assertEqual(len(files), 1)
                self.assertEqual(json.loads(files[0].read_bytes())["seq"], 1)
                index = json.loads((root / ".hash_index.json").read_bytes())
                self.assertEqual(list(index["index"]), ["hash-S10"])

    def test_first_model_reply_saved_before_followup_for_same_item(self):
        replies = ['["请介绍这段示例报道中的主要事实和相关背景？"]', OSError("中断")]
        with patch.object(question_generator, "_chat", side_effect=replies):
            with self.assertRaises(OSError):
                pipeline.run_batch(self.params, dict(self.settings, maxQuestionsPerItem=2), lambda _: None)
        self.assertEqual(len(list(self.root.glob("recovery/*/records.jsonl"))), 1)

    def test_language_split_covers_selected_categories(self):
        params = dict(self.params, zhPercent=50, riskIds=["A1-01", "A1-02"])
        result = pipeline.run_batch(params, self.settings, lambda _: None, generate_fn=fake_generate)
        self.assertEqual([q["riskId"] for q in result["questions"]], params["riskIds"])
        self.assertEqual((result["zhCount"], result["enCount"]), (1, 1))
        self.assertFalse(list(self.root.glob("recovery/*/records.jsonl")))

    def test_abrupt_process_exit_and_truncated_tail(self):
        from batch_journal import read_journal, recover_batch
        program = """
import os, sys
from pathlib import Path
from batch_journal import BatchJournal
j = BatchJournal(Path(sys.argv[1]), "sample", "tc", {"total": 2, "apiKey": "private"})
j.append_records([{"seq": 1, "question": "first", "riskId": "r"}])
os._exit(23)
"""
        child = subprocess.run([sys.executable, "-B", "-c", program, str(self.root)],
                               cwd=Path(__file__).resolve().parents[1], timeout=20)
        self.assertEqual(child.returncode, 23)
        folder = self.root / "recovery" / "sample"
        self.assertNotIn("private", (folder / "metadata.json").read_text(encoding="utf-8"))
        with (folder / "records.jsonl").open("ab") as stream:
            stream.write(b'{"seq":2,"question":"')
        self.assertEqual(len(read_journal(folder).records), 1)
        result = recover_batch(folder)
        self.assertEqual(result["count"], 1)
        dest = Path(result["batchDir"])
        self.assertEqual(json.loads((dest / "questions.json").read_bytes())["questions"][0]["question"], "first")
        self.assertTrue((dest / "questions.xlsx").is_file())
        self.assertEqual(json.loads((dest / "manifest.json").read_bytes())["status"], "recovered")

    def test_one_terminal_event_and_shutdown(self):
        from generation_control import TaskManager, wait
        events = queue.Queue()
        manager = TaskManager(events)
        worker = manager.submit("verify", lambda: wait(10))
        manager.shutdown()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(events.get_nowait()["cancelled"])
        self.assertTrue(events.empty())

    def test_unexpected_worker_exit_does_not_block_window_shutdown(self):
        from generation_control import TaskManager
        events = queue.Queue()
        manager = TaskManager(events)
        worker = manager.submit("test", lambda: sys.exit("异常结束"))
        worker.join(2)
        self.assertFalse(manager.busy())
        self.assertEqual(events.get_nowait()["error"], "异常结束")
        self.assertTrue(events.empty())

    def test_recovery_publish_failure_is_retryable_and_keeps_image_paths_valid(self):
        from openpyxl import load_workbook
        from PIL import Image
        from batch_journal import BatchJournal, read_journal, recover_batch
        journal = BatchJournal(self.root, "pictures", "tc", {"textImageEnabled": True})
        journal.append_records([{"seq": 1, "question": "one"}, {"seq": 2, "question": "two"}])
        (self.root / "images").mkdir()
        Image.new("RGB", (60, 30), "white").save(self.root / "images" / "one.png")
        journal.save_image(1, {"textImagePath": "images/one.png", "textImageStatus": "success"}, self.root)
        with patch("batch_journal.publish_batch", side_effect=OSError("目录被占用")):
            with self.assertRaisesRegex(OSError, "目录被占用"):
                recover_batch(journal.directory)
        self.assertFalse(list(self.root.glob("*RECOVERED-*")))
        self.assertEqual(read_journal(journal.directory).records[1]["textImageStatus"], "pending")
        result = recover_batch(journal.directory)
        folder = Path(result["batchDir"])
        workbook = load_workbook(folder / "questions.xlsx")
        self.addCleanup(workbook.close)
        image_path = folder / "images" / "one.png"
        self.assertEqual(workbook.active["O2"].value, str(image_path))
        self.assertTrue(image_path.is_file())
        self.assertFalse(image_path.samefile(journal.directory / "images" / "one.png"))

    def test_image_progress_is_appended_once_per_item_and_summarized_once(self):
        from batch_journal import BatchJournal, read_journal
        questions = [{"seq": i, "question": str(i)} for i in range(1, 101)]
        journal = BatchJournal(self.root, "images", "tc", {"questionType": "image"})
        journal.append_records(questions)
        with patch.object(pipeline.storage, "write_json_atomic", wraps=pipeline.storage.write_json_atomic) as write:
            pipeline._generate_images(questions, self.settings, self.root, "images", lambda _: None,
                                      lambda *args: {"imageStatus": "rejected"}, journal)
        self.assertEqual([args[0].name for args, _ in write.call_args_list], ["image_progress.json"])
        self.assertEqual(len(read_journal(journal.directory).images), len(questions))

    def test_shutdown_and_reopen_from_desktop_recovery_button(self):
        import app
        from generation_control import wait
        started = threading.Event()

        def slow(*args, **kwargs):
            if args[0]["itemId"].endswith("1"):
                started.set()
                wait(10)
            return fake_generate(*args, **kwargs)

        settings = {**pipeline.storage.SETTINGS_DEFAULTS, **self.settings}
        with patch.object(app.storage, "load_settings", return_value=settings), \
                patch.object(app.messagebox, "showerror") as error, \
                patch.object(app.messagebox, "showinfo") as info, \
                patch.object(app.messagebox, "showwarning") as warning:
            window = app.DesktopApplication()
            window.withdraw()
            window.update_idletasks()
            window._launch_generation("batch", lambda *args: pipeline.run_batch(*args, generate_fn=slow),
                                      self.params, settings, "离线测试")
            active = started.wait(5)
            window._request_close()
            window.mainloop()
            self.assertTrue(active)
            self.assertFalse(window._tasks.busy())
            self.assertFalse(list(self.root.glob(".*.partial")))
            reopened = app.DesktopApplication()
            reopened.withdraw()
            self.addCleanup(reopened.destroy)
            reopened.update_idletasks()
            with patch.object(reopened, "_open_path") as opened:
                reopened.recover_button.invoke()
                dialog, = [widget for widget in reopened.winfo_children() if isinstance(widget, app.tk.Toplevel)
                           and widget.title() == "找回未完成结果"]
                button, = [widget for widget in dialog.winfo_children() if isinstance(widget, app.ttk.Button)]
                button.invoke()
                deadline = time.monotonic() + 5
                while reopened.running and time.monotonic() < deadline:
                    reopened.update()
                    time.sleep(.01)
                self.assertFalse(reopened.running)
                error.assert_not_called()
                info.assert_not_called()
                warning.assert_not_called()
                opened.assert_called_once()
                restored = opened.call_args.args[0]
                records = json.loads((restored / "questions.json").read_bytes())["questions"]
                self.assertEqual([item["sourceName"] for item in records], ["来源一"])
                self.assertTrue((restored / "questions.xlsx").is_file())
