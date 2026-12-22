"""使用临时目录与模拟接口验证桌面来源管理及设置页，禁止调用外部服务。"""
import json
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import desktop_admin
from generation_control import TaskManager
import reporting
import storage


class AdminTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module in (storage, reporting):
            replace = patch.object(module, "DATA_DIR", self.root)
            replace.start()
            self.addCleanup(replace.stop)
        storage.save_sources([{"sourceId": "A", "status": "ready"}, {"sourceId": "B"}])
        storage.save_settings({"apiKey": "private-text", "imageApiKey": "private-image",
                               "baseUrl": "https://text.example/v1", "model": "test",
                               "imageBaseUrl": "https://image.example/v1", "imageModel": "image-test"})
        self.queue = Queue()
        self.tasks = TaskManager(self.queue)
        self.addCleanup(self.tasks.shutdown)
        self.host = Mock()
        self.host.settings.side_effect = storage.load_settings
        self.host.submit.side_effect = lambda kind, fn: self.tasks.submit(kind, fn) and {"running": True}
        self.admin = desktop_admin.Admin(self.host)

    def check_public(self, value):
        payload = json.dumps(value)
        self.assertNotIn("private-text", payload)
        self.assertNotIn("private-image", payload)

    def test_keys_are_not_echoed_or_overwritten_by_empty_strings(self):
        snap = self.admin.snapshot()
        self.check_public(snap)
        self.assertTrue(snap["settings"]["hasApiKey"])
        self.assertTrue(snap["settings"]["hasImageApiKey"])
        result = self.admin.handle("admin.save", {"settings": {"apiKey": "", "imageApiKey": " ",
                                                               "timeoutSeconds": "46", "model": "新模型"}})
        self.check_public(result)
        settings = storage.load_settings()
        self.assertEqual(settings["timeoutSeconds"], 46)
        self.assertEqual(settings["apiKey"], "private-text")
        self.assertEqual(settings["imageApiKey"], "private-image")
        result = self.admin.handle("admin.save", {"settings": {"imageApiKey": "new-key"}, "clear": ["apiKey"]})
        self.assertNotIn("new-key", json.dumps(result))
        self.assertFalse(self.admin.snapshot()["settings"]["hasApiKey"])
        self.assertEqual(storage.load_settings()["imageApiKey"], "new-key")

    def test_validation_happens_before_save(self):
        before = storage.load_settings()
        for name, bad in [("temperature", "NaN"), ("retries", "-2"), ("maxQuestionsPerItem", "0"),
                          ("textImageSize", "6x8"), ("imageTimeoutSeconds", "abc")]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.admin.handle("admin.save", {"settings": {name: bad, "model": "无效"}})
        self.assertEqual(storage.load_settings(), before)

    def test_native_chooser_import_and_clear_background(self):
        original = self.root / "photo.jpg"
        Image.new("RGB", (90, 40), "green").save(original)
        out = self.root / "results"
        self.host.choose.side_effect = [str(out), str(original)]
        self.assertEqual(self.admin.handle("admin.choose", {"kind": "folder"})["path"], str(out))
        preview = self.admin.handle("admin.choose", {"kind": "background"})
        self.assertTrue(preview["preview"].startswith("data:image/png;base64,"))
        self.assertFalse(storage.load_settings()["textImageBackgroundPath"])
        patch_data = {"settings": {"outputDir": str(out), "textImageSize": "512x512"}, "background": "replace"}
        with patch.object(storage, "save_settings", side_effect=OSError()), self.assertRaises(OSError):
            self.admin.handle("admin.save", patch_data)
        self.admin.handle("admin.save", patch_data)
        original.unlink()
        self.assertTrue(out.is_dir())
        self.assertTrue((self.root / storage.load_settings()["textImageBackgroundPath"]).is_file())
        self.assertTrue(self.admin.handle("admin.preview", {})["preview"].startswith("data:image/png;base64,"))
        self.admin.handle("admin.save", {"settings": {}, "background": "clear"})
        self.assertEqual(storage.load_settings()["textImageBackgroundPath"], "")

    def test_text_connection_hides_responses_and_failures(self):
        for response in ("private-text", RuntimeError("模型接口 HTTP 401：private-text")):
            with patch("question_generator.test_connection", side_effect=[response]) as test:
                self.admin.handle("admin.test", {"modelKind": "text", "settings": {"model": "另一个模型"}})
                event = self.queue.get(timeout=4)
                self.check_public(event)
                self.assertEqual(event["ok"], isinstance(response, str))
                self.assertEqual(test.call_args.args[0]["model"], "另一个模型")
                self.assertEqual(test.call_args.args[0]["apiKey"], "private-text")
                self.assertNotIn("imageApiKey", test.call_args.args[0])
                self.assertEqual(storage.load_settings()["model"], "test")

    def test_image_test_requires_confirmation_and_no_retry(self):
        def generate(prompt, settings, folder, number):
            self.assertEqual(settings["imageRetries"], 0)
            self.assertEqual(settings["imageApiKey"], "private-image")
            self.assertNotIn("apiKey", settings)
            (folder / "images").mkdir()
            Image.new("RGB", (3, 3)).save(folder / "images" / "0001.png")
            return {"imageStatus": "success", "imagePath": "images/0001.png"}
        payload = {"modelKind": "image", "settings": {"temperature": "not used"}}
        with patch("image_generator.generate_image", side_effect=generate) as test:
            with self.assertRaises(ValueError):
                self.admin.handle("admin.test", payload)
            test.assert_not_called()
            self.admin.handle("admin.test", dict(payload, confirmed=True))
            done = self.queue.get(timeout=4)
        self.check_public(done)
        self.assertTrue(done["ok"], done)
        self.assertTrue(Path(done["imagePath"]).is_file())
        test.assert_called_once()

    def test_add_toggle_verify_concurrent_updates_and_site_list(self):
        data = {"sourceId": "C", "name": "示例站", "url": "https://example.org", "status": "ready"}
        self.admin.handle("admin.add", data)
        self.assertEqual(storage.load_sources()[-1]["status"], "pending")
        with self.assertRaises(ValueError):
            self.admin.handle("admin.add", data)
        for invalid in ({"sourceId": "../D"}, {"sourceId": "D", "url": "http://example.org"},
                        {"sourceId": "D", "listUrlTemplate": "http://example.org/{num}"}):
            with self.assertRaises(ValueError):
                self.admin.handle("admin.add", dict(data, **invalid))

        def verify(source, settings):
            self.check_public(settings)
            if source["sourceId"] == "A":
                self.admin.handle("admin.toggle", {"ids": ["A"]})
            return {"passed": True, "sourceId": source["sourceId"]}

        with patch("crawler.verify_source", side_effect=verify):
            self.admin.handle("admin.verify", {"ids": ["A", "B"]})
            event = self.queue.get(timeout=4)
        self.assertTrue(event["ok"], event)
        self.assertEqual((event["total"], event["skipped"]), (2, 1))
        self.assertEqual([s["status"] for s in storage.load_sources()], ["disabled", "ready", "pending"])
        self.admin.handle("admin.list", {})
        self.host.open_path.assert_called_once_with(self.root / "reports" / "网站名单.md")
        self.assertTrue((self.root / "reports" / "核验日志.md").is_file())
        self.admin.handle("admin.toggle", {"ids": ["A"]})
        self.assertEqual(storage.load_sources()[0]["status"], "pending")
