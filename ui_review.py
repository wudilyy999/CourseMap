"""实际启动 Qt 窗口，逐页截图并检查三种窗口尺寸；使用独立临时库。

默认使用原生平台插件；无图形会话时可加 --offscreen。
"""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback
import time

parser = argparse.ArgumentParser()
parser.add_argument("--offscreen", action="store_true")
args = parser.parse_args()
if args.offscreen:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
from unittest.mock import patch

from xuntu.main_window import MainWindow
from xuntu.application_service import ApplicationService
from xuntu.integration import mock_bundle


def main():
    app = QApplication([])
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    output = Path(__file__).parent / "artifacts" / "visual_refresh"
    output.mkdir(parents=True, exist_ok=True)
    results = {"platform": app.platformName(), "screenshots": [], "resize_checks": []}
    errors = []
    with TemporaryDirectory(prefix="xuntu_visual_") as directory:
        window = MainWindow(ApplicationService(Path(directory) / "review.sqlite3", demo=True, modules=mock_bundle()))
        window.show()

        def wait_tasks():
            deadline = time.monotonic() + 15
            while any(getattr(p, "task", None) and p.task.busy for p in window.pages.values()):
                assert time.monotonic() < deadline, "后台请求超时"
                QTest.qWait(20)
            app.processEvents()

        def settle():
            app.processEvents()
            QTest.qWait(100)

        def capture(name):
            settle()
            filename = name + ".png"
            assert window.grab().save(str(output / filename))
            results["screenshots"].append(filename)

        def review():
            try:
                capture("01_login")
                window.resize(960, 680)
                capture("01_login_small")
                window.auth.toggle.click()
                capture("01_register_small")
                assert window.auth.reg_confirmation.isVisible()
                assert window.auth.tabs.height() >= window.auth.tabs.currentWidget().minimumSizeHint().height()
                window.auth.toggle.click()
                window.resize(1280, 900)
                window.auth.login()
                capture("02_dashboard_empty")
                window.resize(960, 680)
                settle()
                dashboard = window.pages["dashboard"]
                assert window.containers["dashboard"].verticalScrollBar().maximum() == 0
                examples = dashboard.first.findChildren(QPushButton, "entry")
                assert len(examples) == 3
                job = window.pages["job"]
                for example in examples:
                    QTest.mouseClick(example, Qt.MouseButton.LeftButton)
                    assert window.current_page == "job" and window.service.job is None
                    assert example.accessibleName() in job.title.text() and job.description.toPlainText()
                    job.title.clear()
                    job.description.clear()
                    window.navigate("dashboard")
                job.title.setText("我的草稿")
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
                    examples[0].click()
                assert job.title.text() == "我的草稿" and not job.description.toPlainText()
                job.title.clear()
                window.resize(1280, 900)
                window.navigate("learning")
                capture("03_learning_empty")
                window.navigate("history")
                capture("04_history_empty")
                window.navigate("job")
                job = window.pages["job"]
                job.fill_sample()
                job.analyze_button.click()
                capture("05_job_loading")
                assert job.loading.isVisible() and not job.analyze_button.isEnabled()
                wait_tasks()
                capture("06_job_result")
                assert job.to_learning.isEnabled()
                job.to_learning.click()
                learning = window.pages["learning"]
                learning.courses.setCurrentRow(0)
                capture("07_learning_content")
                learning.generate.click()
                capture("08_lecture_loading")
                assert learning.loading.isVisible() and not learning.generate.isEnabled()
                wait_tasks()
                capture("09_learning_lecture")
                assert "模拟讲义" in learning.lecture.toPlainText()
                learning.complete.click()
                learning.courses.setCurrentRow(1)
                window.navigate("interview")
                interview = window.pages["interview"]
                capture("10_interview_setup")
                interview.start()
                wait_tasks()
                interview.answer.setPlainText("我会先校验输入，再在类型转换、网络或文件访问边界捕获具体异常。例如把岗位分析的失败原因转换成用户能理解的提示，并保留输入方便重试。")
                interview.submit_button.click()
                wait_tasks()
                assert len(interview.bubbles) == 3
                assert any(b.user for b in interview.bubbles)
                interview.answer.setPlainText("查询时从当前会话获取 user_id，并按时间倒序读取学习记录。")
                capture("11_interview_chat")
                # 最新问题和上一条回答均应留在可视区，而不是被画布空白推出。
                answer_bubble = interview.bubbles[1]
                scroll_top = interview.chat.verticalScrollBar().value()
                assert answer_bubble.y() + answer_bubble.height() > scroll_top
                assert interview.bubbles[-1].y() - scroll_top < interview.chat.viewport().height()
                interview.submit_button.click()
                wait_tasks()
                interview.answer.setPlainText("将请求放到工作线程，通过信号交回主线程更新界面，设置超时并允许重试。")
                interview.submit_button.click()
                wait_tasks()
                capture("12_interview_report")
                window.navigate("dashboard")
                capture("13_dashboard")
                assert [v.text() for v in window.pages["dashboard"].metric_values] == ["2", "1", "1"]
                window.navigate("history")
                capture("14_history")
                window.navigate("settings")
                capture("15_settings")
                window.logout()
                assert not any((window.user_label.text(), window.avatar.text(), dashboard.welcome.text(),
                                dashboard.target.text(), dashboard.target.toolTip(), window.auth.username.text()))
                assert not any(label.text() for pair in dashboard.recent for label in pair)
                window.auth.username.setText("admin")
                window.auth.password.setText("Admin12345!")
                window.auth.login()
                window.navigate("admin")
                capture("16_admin_users")
                window.pages["admin"].tabs.setCurrentIndex(1)
                capture("17_admin_courses")
                # 管理员也走一遍学习流程，缩放时检查阅读和聊天内部布局。
                window.pages["job"].refresh()
                window.pages["job"].fill_sample()
                window.pages["job"].analyze()
                wait_tasks()
                for width, height in ((960, 680), (960, 720), (1280, 900), (1540, 1000)):
                    window.resize(width, height)
                    settle()
                    for key in window.pages:
                        window.navigate(key)
                        if key == "learning":
                            learning.courses.setCurrentRow(0)
                        settle()
                        scroll = window.containers[key]
                        excess = scroll.horizontalScrollBar().maximum()
                        results["resize_checks"].append({"page": key, "width": window.width(), "height": window.height(), "horizontal_overflow": excess})
                        assert excess == 0, f"{key}: {width}x{height} 横向溢出 {excess}"
                    window.navigate("learning")
                    capture(f"18_learning_{width}x{height}")
                # 单独验证长回答、多个气泡在最小窗口中自动换行。
                window.resize(960, 720)
                window.navigate("interview")
                interview.reset()
                interview.start()
                wait_tasks()
                interview.answer.setPlainText("我会先明确输入约束，并结合实际项目描述处理步骤。" * 20)
                interview.submit()
                wait_tasks()
                settle()
                assert interview.chat.horizontalScrollBar().maximum() == 0
                for bubble in interview.bubbles:
                    assert bubble.bubble.width() < interview.chat.viewport().width()
                capture("19_interview_small")
                interview.finish()
                wait_tasks()
                # 取消加载和退出后不允许旧账号的结果回写。
                window.navigate("learning")
                learning.courses.setCurrentRow(0)
                learning.generate.click()
                window.logout()
                wait_tasks()
                assert not learning.task.busy
                assert window.service.current_user is None
                results["status"] = "passed"
            except Exception:
                errors.append(traceback.format_exc())
                results["status"] = "failed"
                results["error"] = errors[-1]
            finally:
                window.pages["interview"].reset()
                window.close()
                (output / "review_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                app.quit()

        QTimer.singleShot(250, review)
        app.exec()
    print(json.dumps({"status": results["status"], "platform": results["platform"], "screenshots": len(results["screenshots"]), "resize_checks": len(results["resize_checks"]), "output": str(output)}, ensure_ascii=False))
    if errors:
        print(errors[-1])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
