"""验证素材索引的旧数据兼容、并发合并和失败保护，仅操作临时目录。"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import material_index


class MaterialIndexTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / ".hash_index.json"

    def test_shared_index_preserves_first_batch_and_other_writers(self):
        old = {"formatVersion": 1, "index": {"old": {"batchId": "first"}}}
        self.path.write_text(json.dumps(old), encoding="utf-8")

        def update(batch):
            material_index.commit_hashes(self.path, batch, ["old", batch])

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(update, ["A", "B", "C"]))
        stored = material_index.load_index(self.path)
        self.assertEqual(stored["old"], {"batchId": "first"})
        self.assertEqual(set(stored), {"old", "A", "B", "C"})

    def test_corrupt_index_is_never_replaced(self):
        for content in ('{"index":', '{"index": []}', "null", '{}'):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "索引"):
                    material_index.commit_hashes(self.path, "new", ["new"])
                self.assertEqual(self.path.read_text(encoding="utf-8"), content)

    def test_failed_update_preserves_previous_file(self):
        material_index.commit_hashes(self.path, "first", ["original"])
        with patch("storage.os.replace", side_effect=PermissionError("拒绝写入")):
            with self.assertRaises(PermissionError):
                material_index.commit_hashes(self.path, "second", ["new"])
        self.assertEqual(material_index.load_index(self.path), {"original": {"batchId": "first"}})
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])
