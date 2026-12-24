"""真实 Qt 控件集成检查；默认使用 offscreen，不会弹出窗口。"""
import time
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from xuntu.main_window import MainWindow
from xuntu.application_service import ApplicationService
from xuntu.integration import mock_bundle
from xuntu.auth_service import AuthService
from xuntu.database import Database


def check():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    temporary = TemporaryDirectory(prefix="xuntu_smoke_")
    window = MainWindow(ApplicationService(Path(temporary.name) / "test.sqlite3", demo=True, modules=mock_bundle()))
    window.show()
    app.processEvents()
    output = Path(__file__).parent / "artifacts"
    output.mkdir(exist_ok=True)
    assert window.grab().save(str(output / "01_login.png"))
    s = window.service

    def wait_tasks():
        deadline = time.monotonic() + 15
        while any(getattr(p, "task", None) and p.task.busy for p in window.pages.values()):
            if time.monotonic() > deadline:
                raise AssertionError("后台任务没有按时完成")
            QTest.qWait(20)
        app.processEvents()

    # 登录、普通用户权限、导航切换。
    window.auth.login()
    assert s.current_user == "student"
    assert window.root_stack.currentIndex() == 1
    assert window.nav["admin"].isHidden()
    window.navigate("admin")
    assert window.current_page == "dashboard"
    try:
        s.list_users()
    except ValueError:
        pass
    else:
        raise AssertionError("普通用户不应读取用户列表")

    # 定时器模拟分析 → 选择课程 → 生成讲义 → 完成学习。
    window.nav["job"].click()
    wait_tasks()
    job = window.pages["job"]
    job.fill_sample()
    job.analyze_button.click()
    wait_tasks()
    QTest.qWait(800)
    assert s.job and job.to_learning.isEnabled()
    app.processEvents()
    assert window.grab().save(str(output / "02_job.png"))
    job.to_learning.click()
    wait_tasks()
    learning = window.pages["learning"]
    learning.courses.setCurrentRow(0)
    assert learning.content.toPlainText()
    learning.generate.click()
    wait_tasks()
    QTest.qWait(800)
    assert "模拟讲义" in learning.lecture.toPlainText()
    learning.complete.click()
    wait_tasks()
    assert s.own_learning()[0]["status"] == "已完成"
    assert len(s.own_learning()) == 1, "重建列表不能为未阅读课程创建记录"
    assert not learning.complete.isEnabled()
    app.processEvents()
    assert window.grab().save(str(output / "03_learning.png"))
    job_id = s.job["id"]
    s.analyze_job(s.job["title"], s.job["description"])
    assert s.job["id"] == job_id, "相同岗位重复分析不应清空当前学习上下文"

    # 空回答校验、逐题提交、完成评价、历史数据快照。
    window.nav["interview"].click()
    wait_tasks()
    interview = window.pages["interview"]
    interview.start()
    wait_tasks()
    interview.submit()
    wait_tasks()
    assert not interview.session["answers"]
    interview.answer.setPlainText("我会先明确输入约束，再在数据转换边界捕获具体异常。")
    app.processEvents()
    assert window.grab().save(str(output / "04_interview.png"))
    interview.submit_button.click()
    wait_tasks()
    interview.answer.setPlainText("使用当前用户标识筛选记录，再按学习时间排序。")
    interview.submit_button.click()
    wait_tasks()
    interview.answer.setPlainText("在工作线程调用接口，用信号通知主线程更新状态。")
    interview.submit_button.click()
    wait_tasks()
    assert not interview.active
    assert len(s.own_interviews()) == 1
    assert "未评估回答正确性" in interview.report.toPlainText()
    window.navigate("history", {"tab": "interview"})
    history = window.pages["history"]
    assert history.interview_table.rowCount() == 1
    assert history.learning_table.rowCount() == 1
    history.search.setText("不存在的课程")
    assert history.learning_table.rowCount() == 0
    window.navigate("dashboard")
    app.processEvents()
    assert window.grab().save(str(output / "05_dashboard.png"))

    # 个人设置保存与重新登录。
    window.navigate("settings")
    settings = window.pages["settings"]
    settings.nickname.setText("原型体验者")
    settings.save_profile()
    assert "原型体验者" in window.user_label.text()
    settings.old_password.setText("Demo12345!")
    settings.new_password.setText("new12345")
    settings.confirmation.setText("new12345")
    settings.save_password()
    window.logout()

    # 注册账号不能读取其他用户记录或继承岗位。
    window.auth.reg_username.setText("new_user")
    window.auth.reg_password.setText("Demo12345!")
    window.auth.reg_confirmation.setText("Demo12345!")
    window.auth.register()
    window.auth.password.setText("Demo12345!")
    window.auth.login()
    assert s.current_user == "new_user"
    assert s.job is None and s.own_learning() == [] and s.own_interviews() == []
    window.navigate("job")
    assert not job.description.toPlainText()
    window.logout()

    # 管理员课程发布影响 Learning，账号停用由服务校验。
    window.auth.username.setText("admin")
    window.auth.password.setText("Admin12345!")
    window.auth.login()
    window.navigate("admin")
    assert window.current_page == "admin" and not window.nav["admin"].isHidden()
    s.save_course(None, "团队协作", "沟通", "# 团队协作\n\n约定接口与验收条件。", True)
    assert len(s.list_courses()) == 4
    s.update_user("new_user", "user", False)
    window.pages["admin"].refresh()
    app.processEvents()
    assert window.grab().save(str(output / "06_admin.png"))
    window.logout()
    try:
        s.login("new_user", "Demo12345!")
    except ValueError as exc:
        assert "停用" in str(exc)
    else:
        raise AssertionError("停用账号不应登录")
    s.login("student", "new12345")
    assert len(s.own_interviews()) == 1 and len(s.own_learning()) == 1
    window.on_login()
    # 提前结束场次仍可保存，且不会重复写入。
    window.navigate("interview")
    interview.start()
    wait_tasks()
    interview.answer.setPlainText("尚未提交的草稿")
    # 对确认框给出确定的用户选择，检查真实导航与保存分支。
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
        window.nav["history"].click()
        wait_tasks()
    assert window.current_page == "interview" and interview.active
    assert interview.answer.toPlainText() == "尚未提交的草稿"
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        window.nav["history"].click()
        wait_tasks()
    assert window.current_page == "history" and not interview.active
    interview.finish()
    wait_tasks()
    assert len(s.own_interviews()) == 2
    assert s.own_interviews()[0]["status"] == "提前结束"
    # 跨窗口角色变化和停用：界面同步，历史和密码输入清理。
    manager = AuthService(Database(s.db.path))
    manager.login("admin", "Admin12345!")
    manager.update_user("student", "admin", True)
    window.check_session()
    assert not window.nav["admin"].isHidden()
    window.navigate("admin")
    manager.update_user("student", "user", True)
    window.check_session()
    assert window.current_page == "dashboard" and window.nav["admin"].isHidden()
    manager.update_user("student", "user", False)
    window.check_session()
    assert window.root_stack.currentIndex() == 0 and s.current_user is None
    assert history.learning_table.rowCount() == 0 and history.interview_table.rowCount() == 0
    assert not window.auth.password.text() and not job.description.toPlainText()
    window.close()
    temporary.cleanup()
    print("PASS: 导航、分析、学习、面试、历史、设置、注册、账号隔离及管理员权限。")
    print(f"页面截图：{output}")


if __name__ == "__main__":
    check()
