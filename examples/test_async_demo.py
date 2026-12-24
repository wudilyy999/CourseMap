"""运行：.venv/bin/python -m unittest discover -s examples -p 'test_async_demo.py' -v"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from functools import partial
from pathlib import Path
import time
import unittest

from PySide6.QtCore import QThread, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from async_demo import DemoWindow, mock_model_call


class AsyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.window = DemoWindow(partial(mock_model_call, duration=0.5))
        self.window.show()

    def tearDown(self):
        self.window.close()
        self.wait_until(lambda: self.window.thread is None)
        self.window.close()
        self.app.processEvents()

    def wait_until(self, condition, timeout=5000):
        deadline = time.monotonic() + timeout / 1000
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(condition(), "后台线程未在预期时间结束")

    def test_success_gui_responsive_and_no_duplicate(self):
        invocations = []
        def call(*args):
            invocations.append(QThread.currentThread() == self.app.thread())
            return mock_model_call(*args, duration=0.5)
        self.window.model_call = call
        ticks = []
        timer = QTimer(self.window)
        timer.setInterval(20)
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start()
        self.window.start_button.click()
        self.assertFalse(self.window.start_button.isEnabled())
        thread = self.window.thread
        self.window.start_task()
        self.assertIs(self.window.thread, thread)
        output = Path(__file__).resolve().parent.parent / "artifacts"
        output.mkdir(exist_ok=True)
        QTest.qWait(100)
        self.window.grab().save(str(output / "07_async_processing.png"))
        self.wait_until(lambda: self.window.thread is None)
        self.assertEqual(invocations, [False], "任务必须只在后台执行一次")
        self.assertGreater(len(ticks), 3, "等待期间主线程定时器仍应持续运行")
        self.assertIn("岗位分析", self.window.result.toPlainText())
        self.assertTrue(self.window.start_button.isEnabled())
        self.window.grab().save(str(output / "08_async_success.png"))

    def test_failure_restores_controls_and_can_retry(self):
        self.window.fail_checkbox.setChecked(True)
        self.window.start_button.click()
        self.wait_until(lambda: self.window.thread is None)
        self.assertIn("失败", self.window.status.text())
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertTrue(self.window.input.isEnabled())
        self.window.fail_checkbox.setChecked(False)
        self.window.task.setCurrentText("学习讲义")
        self.window.start_button.click()
        self.wait_until(lambda: self.window.thread is None)
        self.assertIn("学习讲义", self.window.result.toPlainText())

    def test_bad_return_format(self):
        self.window.model_call = lambda *args: None
        self.window.start_task()
        self.wait_until(lambda: self.window.thread is None)
        self.assertIn("返回格式错误", self.window.status.text())
        self.assertTrue(self.window.start_button.isEnabled())

    def test_close_cooperatively_stops_worker(self):
        self.window.start_task()
        QTest.qWait(50)
        self.window.close()
        self.assertTrue(self.window.close_pending)
        self.wait_until(lambda: self.window.thread is None)
        self.wait_until(lambda: not self.window.isVisible())

    def test_empty_input_does_not_start_thread(self):
        self.window.input.clear()
        self.window.start_task()
        self.assertIsNone(self.window.thread)
        self.assertIn("请先输入", self.window.status.text())


if __name__ == "__main__":
    unittest.main()
