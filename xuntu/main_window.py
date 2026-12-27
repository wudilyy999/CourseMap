from pathlib import Path

from PySide6.QtCore import QCoreApplication, QDir, QLibraryInfo, QSize, Qt, QTimer, QTranslator
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QMainWindow, QMessageBox, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from .pages.admin import AdminPage
from .pages.auth import AuthPage
from .pages.coach import CoachPage
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.interview import InterviewPage
from .pages.job import JobPage
from .pages.learning import LearningPage
from .pages.settings import SettingsPage
from .pages.progress import ProgressPage
from .application_service import ApplicationService
from .auth_service import Permission, AuthenticationError
from .widgets import brand, button, divider, feedback, label
from .icons import glyph, navigation_icon


class MainWindow(QMainWindow):
    def __init__(self, service=None):
        super().__init__()
        from .font_setup import ensure_fonts
        ensure_fonts()
        self.service = service or ApplicationService()
        self.translator = QTranslator(self)
        if self.translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            QCoreApplication.installTranslator(self.translator)
        self.setWindowTitle("循图——岗位学习与面试辅导系统")
        self.resize(1280, 900)
        self.setMinimumSize(960, 680)
        QDir.setSearchPaths('cm', [str(Path(__file__).resolve().parents[1] / 'resources')])
        self.setStyleSheet((Path(__file__).parent / "styles.qss").read_text(encoding="utf-8"))
        self.root_stack = QStackedWidget()
        self.setCentralWidget(self.root_stack)
        self.auth = AuthPage(self.service)
        self.root_stack.addWidget(self.auth)
        shell = QWidget()
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(202)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 23, 14, 18)
        side.setSpacing(5)
        logo = brand()
        logo.setContentsMargins(3, 0, 0, 0)
        side.addLayout(logo)
        side.addSpacing(24)
        side.addWidget(label("学习空间", "navSection"))
        self.pages = {
            "dashboard": DashboardPage(self.service), "job": JobPage(self.service),
            "coach": CoachPage(self.service), "learning": LearningPage(self.service), "interview": InterviewPage(self.service),
            "progress": ProgressPage(self.service), "history": HistoryPage(self.service), "settings": SettingsPage(self.service),
            "admin": AdminPage(self.service),
        }
        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("pages")
        self.nav = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.containers = {}
        names = {"dashboard": "学习工作台", "job": "岗位分析", "learning": "课程学习", "coach": "备考教练",
                 "interview": "面试练习", "progress": "成长与核验", "history": "历史记录", "settings": "用户设置", "admin": "管理中心"}
        for key, page in self.pages.items():
            if key == "history":
                side.addSpacing(12)
                side.addWidget(label("个人", "navSection"))
            nav = button("  " + names[key], lambda checked=False, k=key: self.navigate(k))
            nav.setObjectName("navButton")
            nav.setCheckable(True)
            nav.setIcon(navigation_icon(key))
            nav.setIconSize(QSize(20, 20))
            self.group.addButton(nav)
            self.nav[key] = nav
            side.addWidget(nav)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(page)
            self.containers[key] = scroll
            self.page_stack.addWidget(scroll)
            page.navigate.connect(self.navigate)
            page.changed.connect(self.sync_header)
            page.message.connect(lambda text: self.statusBar().showMessage(text, 5000))
        side.addStretch()
        self.engine_label = label(self.service.engine_label.split(" · ")[0], "smallMuted", False)
        self.engine_label.setToolTip(self.service.engine_label)
        engine = QHBoxLayout()
        engine.setContentsMargins(11, 0, 0, 7)
        dot = label("", wrap=False)
        dot.setPixmap(glyph("spark").pixmap(16, 16))
        engine.addWidget(dot)
        engine.addWidget(self.engine_label, 1)
        side.addLayout(engine)
        side.addWidget(divider())
        identity = QHBoxLayout()
        identity.setContentsMargins(6, 10, 0, 0)
        identity.setSpacing(9)
        self.avatar = label("", "avatar", False)
        self.avatar.setFixedSize(36, 36)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        identity.addWidget(self.avatar)
        details = QVBoxLayout()
        details.setSpacing(2)
        self.user_label = label("", "userIdentity", False)
        self.role = label("", "smallMuted", False)
        details.addWidget(self.user_label)
        details.addWidget(self.role)
        identity.addLayout(details, 1)
        exit_button = button("", self.logout)
        exit_button.setObjectName("quietButton")
        exit_button.setIcon(glyph("logout", "#617973"))
        exit_button.setIconSize(QSize(18, 18))
        exit_button.setAccessibleName("退出登录")
        exit_button.setToolTip("退出登录")
        identity.addWidget(exit_button)
        side.addLayout(identity)
        outer.addWidget(sidebar)
        outer.addWidget(self.page_stack, 1)
        self.root_stack.addWidget(shell)
        self.auth.authenticated.connect(self.on_login)
        self.current_page = "dashboard"
        self.session_timer = QTimer(self)
        self.session_timer.setInterval(1500)
        self.session_timer.timeout.connect(self.check_session)
        self.close_pending = False
        for page in self.pages.values():
            if hasattr(page, "task"):
                page.task.settled.connect(self.try_pending_close)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().hide()
        self.statusBar().messageChanged.connect(lambda message: self.statusBar().setVisible(bool(message)))

    def sync_header(self):
        self.engine_label.setText(self.service.ai.label if self.service.ai else self.service.engine_label.split(' · ')[0])
        self.engine_label.setToolTip(self.service.ai_label if self.service.ai else self.service.engine_label)
        if self.service.current_user is None:
            return
        user = self.service.user
        admin = user["role"] == "admin"
        nickname = user["nickname"]
        self.user_label.setText(self.user_label.fontMetrics().elidedText(nickname, Qt.TextElideMode.ElideRight, 80))
        self.avatar.setText(nickname[:1].upper())
        role = "管理员" if admin else "用户"
        self.role.setText(role + (" · 演示" if self.service.demo else " · 本机"))
        self.user_label.setToolTip(user["nickname"])
        if not admin and not self.nav["admin"].isHidden():
            self.pages["admin"].reset_session()
        self.nav["admin"].setVisible(admin)

    def on_login(self):
        self.pages["interview"].reset()
        self.pages["job"].reset_session()
        self.sync_header()
        self.root_stack.setCurrentIndex(1)
        self.navigate("dashboard")
        self.session_timer.start()

    def check_session(self):
        try:
            self.service.user  # 重新读取账号状态和会话版本。
        except AuthenticationError:
            self.end_session("登录已失效，请重新登录。")
            return
        self.sync_header()
        if self.current_page == "admin" and not self.service.is_admin:
            self.navigate("dashboard")
            self.statusBar().showMessage("管理权限已变更，已返回主页。", 5000)

    def can_leave_interview(self, on_done=None):
        interview = self.pages["interview"]
        if interview.task.busy:
            self.statusBar().showMessage("面试请求仍在执行，请稍候。", 4000)
            return False
        if not interview.active:
            return True
        if interview.session.get("evaluation_pending"):
            interview.reset()
            return True
        try:
            self.service.user
        except AuthenticationError:
            self.end_session("登录已失效，未提交内容已清除。")
            return True
        choice = QMessageBox.question(
            self, "面试尚未结束", "是否结束面试并离开？已提交回答将保存，未提交内容不会保存。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return False
        interview.finish(on_done)
        return False

    def navigate(self, key, payload=None):
        if self.service.current_user is None or key not in self.pages:
            return
        permission = {
            "dashboard": Permission.OWN_HISTORY, "job": Permission.ANALYZE,
            "coach": Permission.LEARN, "learning": Permission.LEARN, "interview": Permission.INTERVIEW,
            "history": Permission.OWN_HISTORY, "settings": Permission.SETTINGS,
            "progress": Permission.OWN_HISTORY,
            "admin": Permission.MANAGE_USERS,
        }[key]
        if not self.service.can(permission):
            self.nav[self.current_page].setChecked(True)
            self.statusBar().showMessage("当前账号没有访问此页面的权限。", 5000)
            if self.service.current_user is None:
                self.end_session("登录已失效，请重新登录。")
            return
        if key != "interview" and not self.can_leave_interview(lambda: self.navigate(key, payload)):
            self.nav[self.current_page].setChecked(True)
            return
        if key != self.current_page:
            self.statusBar().clearMessage()
        if self.current_page == 'coach' and key != 'coach':
            self.pages['coach'].save_draft()
        try:
            self.pages[key].refresh(payload)
        except AuthenticationError:
            self.end_session("登录已失效，请重新登录。")
            return
        except ValueError as exc:
            self.nav[self.current_page].setChecked(True)
            self.statusBar().showMessage(str(exc), 5000)
            return
        if key != self.current_page or payload:
            self.containers[key].verticalScrollBar().setValue(0)
        self.page_stack.setCurrentWidget(self.containers[key])
        if not self.isActiveWindow() or any(item.hasFocus() for item in self.nav.values()):
            self.nav[key].setFocus()
        self.nav[key].setChecked(True)
        self.current_page = key

    def logout(self):
        if not self.can_leave_interview(self.logout):
            return
        self.end_session("已退出登录。")

    def end_session(self, message):
        self.session_timer.stop()
        self.pages["job"].reset_session()
        self.pages["interview"].reset()
        self.pages["coach"].save_draft()
        self.service.logout()
        self.user_label.clear()
        self.nav["admin"].hide()
        # 清除上一用户的缓存展示，返回登录后不留个人记录或密码。
        self.user_label.setToolTip("")
        for key in ("coach", "learning", "progress", "history", "settings", "admin"):
            self.pages[key].reset_session()
        job = self.pages["job"]
        job.snapshot = None
        job.title.clear()
        job.description.clear()
        job.result.clear()
        self.avatar.clear()
        self.role.clear()
        self.pages["dashboard"].reset_session()
        self.auth.tabs.setCurrentIndex(0)
        self.auth.username.clear()
        self.auth.reg_username.clear()
        self.auth.password.clear()
        self.auth.reg_password.clear()
        self.auth.reg_confirmation.clear()
        feedback(self.auth.feedback, message)
        self.statusBar().clearMessage()
        self.root_stack.setCurrentIndex(0)

    def try_pending_close(self):
        if self.close_pending and not any(getattr(p, "task", None) and p.task.busy for p in self.pages.values()):
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if any(getattr(p, "task", None) and p.task.busy for p in self.pages.values()):
            self.close_pending = True
            self.statusBar().showMessage("正在等待后台请求结束，随后关闭窗口。")
            event.ignore()
        elif self.can_leave_interview(self.close):
            self.session_timer.stop()
            self.pages["coach"].save_draft()
            event.accept()
        else:
            event.ignore()
