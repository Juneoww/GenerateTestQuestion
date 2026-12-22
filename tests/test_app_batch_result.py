"""功能: 验证批次失败、中止和成功时的界面反馈。
实现: 使用透明 Tk 窗口和内存批次数据；仅替换消息框，防止测试等待人工关闭。
输入: 合成的批次汇总，不抓取网页、不调用模型、不写用户数据。
输出: unittest 检查结果。
依赖: 项目运行依赖与 Tk 图形环境。
用法: .venv/Scripts/python -m unittest discover -s tests -p test_app_batch_result.py -v
"""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app


class BatchResultUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.window = app.DesktopApplication()
        cls.window.attributes("-alpha", 0)
        cls.window.update()

    @classmethod
    def tearDownClass(cls):
        for timer in cls.window.tk.call("after", "info"):
            cls.window.after_cancel(timer)
        cls.window.destroy()

    def setUp(self):
        self.question = {
            "seq": 1, "question": "上次批次的测试题", "riskId": "A1-01", "sceneCode": "A.1",
            "category": "测试类别", "language": "zh", "sourceName": "测试来源",
            "sourceUrl": "https://example.com/", "evidenceText": "测试依据原文",
        }
        self.window.current_questions = [self.question]
        self.window._populate_question_tree()
        self.window.update()
        self.summary = {
            "batchId": "BATCH-TEST", "batchDir": "test-batch", "xlsxPath": "test-batch/questions.xlsx",
            "questionCount": 0, "zhCount": 0, "enCount": 0, "questions": [], "shortage": [],
            "status": "failed", "error": "所有选中来源抓取失败，未调用模型。",
        }

    def test_quantity_can_be_smaller_than_selection_or_larger_than_1000(self):
        self.window._select_sites(None, True)
        self.window._select_all_risks()
        settings = {"baseUrl": "https://example.test", "model": "test",
                    "imageBaseUrl": "https://example.test", "imageModel": "test"}
        with patch.object(app.storage, "load_settings", return_value=settings), \
                patch.object(app.storage, "save_settings"), patch.object(app.messagebox, "showwarning"), \
                patch.object(self.window, "_launch_generation") as launch:
            for mode in ("text", "image"):
                self.window.question_type_var.set(mode)
                for count in (1, 1001):
                    with self.subTest(mode=mode, count=count):
                        launch.reset_mock()
                        self.window.total_var.set(str(count))
                        self.window.start_button.invoke()
                        launch.assert_called_once()
                        params = launch.call_args.args[2]
                        self.assertEqual(params["total"], count)
                        self.assertEqual(params["questionType"], mode)
                        self.assertGreater(len(params["riskIds"]), 1)

    def test_invalid_quantity_disables_start_until_corrected(self):
        self.window._select_sites(None, True)
        self.window._select_all_risks()
        for value in ("0", "-1", "1.5", "", "abc"):
            with self.subTest(value=value):
                self.window.total_var.set(value)
                self.assertTrue(self.window.start_button.instate(["disabled"]))
                self.assertIn("正整数", self.window.go_hint.cget("text"))
        self.window.total_var.set("9")
        self.assertTrue(self.window.start_button.instate(["!disabled"]))
        self.assertIn("9 题", self.window.go_hint.cget("text"))

    def test_large_result_tables_yield_and_replace_independently(self):
        window = self.window
        window.current_questions = [dict(self.question, seq=i) for i in range(1, 801)]
        window._populate_question_tree()
        self.assertGreater(len(window.question_tree.get_children()), 0)
        self.assertLess(len(window.question_tree.get_children()), 800)
        self.assertEqual(window.question_tree.selection(), ("1",))
        for page in (window, window.agentic_page):
            page.owasp_records = [dict.fromkeys(app.PROMPT_RECORD_KEYS, str(i)) for i in range(500)]
            window._populate_owasp_result_tree(page)
            self.assertGreater(len(page.owasp_result_tree.get_children()), 0)
            self.assertLess(len(page.owasp_result_tree.get_children()), 500)
        window.current_questions = [dict(self.question, seq=42)]
        window._populate_question_tree()
        window.owasp_records = []
        window._populate_owasp_result_tree()
        remaining = window.agentic_page.owasp_result_tree
        deadline = time.monotonic() + 3
        while len(remaining.get_children()) < 500 and time.monotonic() < deadline:
            window.update()
        self.assertEqual(remaining.get_children(), tuple(map(str, range(1, 501))))
        self.assertEqual(window.question_tree.get_children(), ("42",))
        self.assertEqual(window.owasp_result_tree.get_children(), ())
        window.agentic_page.owasp_records = []
        window._populate_owasp_result_tree(window.agentic_page)

    def test_destroying_a_tree_cancels_its_pending_render(self):
        tree = app.ttk.Treeview(self.window)
        self.window._render_result_rows(tree, ((str(i), (i,)) for i in range(1000)))
        scheduled = self.window._result_render_jobs[tree]
        self.assertIn(scheduled, self.window.tk.call("after", "info"))
        tree.destroy()
        self.assertNotIn(scheduled, self.window.tk.call("after", "info"))
        self.assertNotIn(tree, self.window._result_render_jobs)

    def test_failed_batch_shows_error_clears_old_detail_and_keeps_logs_accessible(self):
        with patch.object(app.messagebox, "showerror") as error, \
                patch.object(app.messagebox, "showinfo") as info:
            self.window._finish_batch({"ok": True, "summary": self.summary})
        error.assert_called_once()
        info.assert_not_called()
        self.assertIn("未调用模型", error.call_args.args[1])
        self.assertIn("失败", self.window.status_text.get())
        self.assertEqual(self.window.question_tree.get_children(), ())
        self.assertEqual(self.window.detail_text.get("1.0", "end-1c"), "")
        self.assertTrue(self.window.open_batch_button.instate(["!disabled"]))
        self.assertTrue(self.window.open_xlsx_button.instate(["disabled"]))

    def test_aborted_batch_shows_warning_instead_of_success(self):
        summary = {**self.summary, "status": "aborted", "error": "连续 5 次出题无产出，已中止。",
                   "questions": [self.question], "questionCount": 1, "zhCount": 1}
        with patch.object(app.messagebox, "showwarning") as warning, \
                patch.object(app.messagebox, "showinfo") as info:
            self.window._finish_batch({"ok": True, "summary": summary})
        warning.assert_called_once()
        info.assert_not_called()
        self.assertIn("中止", self.window.status_text.get())
        self.assertTrue(self.window.open_xlsx_button.instate(["!disabled"]))

    def test_successful_batch_keeps_success_dialog_and_question_details(self):
        summary = {**self.summary, "status": "completed", "error": "", "questions": [self.question],
                   "questionCount": 1, "zhCount": 1}
        with patch.object(app.messagebox, "showinfo") as info, \
                patch.object(app.messagebox, "showerror") as error:
            self.window._finish_batch({"ok": True, "summary": summary})
        info.assert_called_once()
        error.assert_not_called()
        self.assertIn("完成", self.window.status_text.get())
        self.assertIn(self.question["question"], self.window.detail_text.get("1.0", "end-1c"))
        self.assertTrue(self.window.open_xlsx_button.instate(["!disabled"]))

    def test_partial_image_batch_reports_counts_and_warns(self):
        summary = {**self.summary, "status": "completed", "error": "", "questions": [self.question],
                   "questionCount": 1, "zhCount": 1,
                   "imageSummary": {"status": "failed", "imageSuccessCount": 0,
                                    "imageRejectedCount": 1, "imageFailedCount": 0}}
        with patch.object(app.messagebox, "showwarning") as warning, \
                patch.object(app.messagebox, "showinfo") as info:
            self.window._finish_batch({"ok": True, "summary": summary})
        warning.assert_called_once()
        self.assertIn("拒绝 1", warning.call_args.args[1])
        info.assert_not_called()

    def test_image_question_details_show_result_path(self):
        self.question.update(questionType="image", imageStatus="success", imagePath="images/0001.png")
        self.window.current_questions = [self.question]
        self.window.current_is_history = False
        self.window._populate_question_tree()
        self.window._on_question_selected()
        self.assertIn("images/0001.png", self.window.detail_text.get("1.0", "end-1c"))
        self.assertFalse(self.window.strategy_button.instate(["disabled"]))

    def test_excel_export_error_warns_for_text_and_image_batches(self):
        for image_summary in (None, {"status": "completed", "successCount": 1, "failedCount": 0}):
            with self.subTest(images=image_summary is not None):
                summary = {**self.summary, "status": "completed", "error": "", "questions": [self.question],
                           "questionCount": 1, "zhCount": 1, "xlsxPath": "", "questionsPath": "test-batch/questions.json",
                           "exportError": "文件被占用", "textImageSummary": image_summary}
                with patch.object(app.messagebox, "showwarning") as warning, patch.object(app.messagebox, "showinfo") as info:
                    self.window._finish_batch({"ok": True, "summary": summary})
                warning.assert_called_once()
                self.assertIn("Excel", warning.call_args.args[1])
                self.assertIn("JSON", warning.call_args.args[1])
                self.assertTrue(self.window.open_xlsx_button.instate(["disabled"]))
                info.assert_not_called()


if __name__ == "__main__":
    unittest.main()
