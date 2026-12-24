import sqlite3

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from ..icons import glyph
from ..widgets import TrailBanner, brand, button, divider, feedback, label


class _Forms(QStackedWidget):
    def sizeHint(self):
        return self.currentWidget().sizeHint()

    def minimumSizeHint(self):
        return self.currentWidget().minimumSizeHint()


class AuthPage(QWidget):
    authenticated = Signal()

    def __init__(self, service):
        super().__init__()
        self.service = service
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scene = TrailBanner(portrait=True)
        intro = QVBoxLayout(scene)
        intro.setContentsMargins(50, 44, 24, 0)
        intro.setSpacing(0)
        intro.addLayout(brand())
        intro.addStretch(1)
        intro.addWidget(label('把目标岗位，\n变成今天的练习。', 'coverTitle', False))
        intro.addSpacing(16)
        intro.addWidget(label('岗位分析、课程学习、模拟面试与复盘', 'coverDetail'))
        intro.addStretch(7)
        outer.addWidget(scene, 53)
        panel = QFrame()
        panel.setObjectName('account')
        outer.addWidget(panel, 47)
        center = QVBoxLayout(panel)
        center.setContentsMargins(30, 20, 30, 20)
        form = QWidget()
        form.setFixedWidth(360)
        content = QVBoxLayout(form)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        self.heading = label('', 'authTitle')
        content.addWidget(self.heading)
        content.addSpacing(7)
        self.hint = label('', 'muted')
        content.addWidget(self.hint)
        content.addSpacing(30)
        self.tabs = _Forms()
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        login = self._form()
        self.username = self._field(login, '账号', '请输入账号')
        self.password = self._field(login, '密码', '请输入密码', True)
        self._submit(login, '登录', self.login)
        self.password.returnPressed.connect(self.login)
        self.username.returnPressed.connect(self.password.setFocus)
        if service.demo:
            self._examples(login)
        reg = self._form()
        self.reg_username = self._field(reg, '账号', '3～24 位字母、数字或下划线')
        self.reg_password = self._field(reg, '密码', '8～128 个字符', True)
        self.reg_confirmation = self._field(reg, '确认密码', '请再次输入密码', True)
        self._submit(reg, '创建账号', self.register)
        self.reg_confirmation.returnPressed.connect(self.register)
        content.addWidget(self.tabs)
        self.feedback = label('', 'feedback')
        content.addWidget(self.feedback)
        content.addSpacing(12)
        switch = QHBoxLayout()
        switch.addStretch()
        self.prompt = label('', 'muted', False)
        switch.addWidget(self.prompt)
        self.toggle = button('', lambda: self.tabs.setCurrentIndex(1 - self.tabs.currentIndex()))
        self.toggle.setObjectName('textButton')
        switch.addWidget(self.toggle)
        switch.addStretch()
        content.addLayout(switch)
        center.addStretch()
        center.addWidget(form, 0, Qt.AlignmentFlag.AlignHCenter)
        center.addStretch()
        note = '演示空间  ·  关闭应用后清空数据' if service.demo else '个人空间  ·  学习记录保存在本机'
        if '模拟数据' in service.engine_label:
            note += '  ·  模拟数据'
        footer = label(note, 'smallMuted')
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setToolTip(service.engine_label)
        center.addWidget(footer)
        self.tabs.currentChanged.connect(self._switch)
        self._switch(0)

    def _form(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.tabs.addWidget(page)
        return box

    @staticmethod
    def _field(box, name, hint, secret=False):
        field = QLineEdit()
        field.setPlaceholderText(hint)
        field.setAccessibleName(name)
        if secret:
            field.setEchoMode(QLineEdit.EchoMode.Password)
        icon = glyph('lock' if secret else 'user', '#7d9790')
        field.addAction(icon, QLineEdit.ActionPosition.LeadingPosition)
        box.addWidget(label(name, 'fieldTitle', False))
        box.addSpacing(8)
        box.addWidget(field)
        box.addSpacing(19)
        return field

    @staticmethod
    def _submit(box, title, action):
        submit = button(title, action, True)
        submit.setObjectName('submit')
        box.addSpacing(6)
        box.addWidget(submit)
        box.addSpacing(12)

    def _examples(self, box):
        def fill(admin=False):
            self.username.setText('admin' if admin else 'student')
            self.password.setText('Admin12345!' if admin else 'Demo12345!')
            self.feedback.clear()
        self.username.setText('student')
        self.password.setText('Demo12345!')
        box.addSpacing(8)
        box.addWidget(divider())
        box.addSpacing(11)
        examples = QHBoxLayout()
        examples.addWidget(label('填入演示账号', 'smallMuted'))
        examples.addStretch()
        for text, admin in [('学生', False), ('管理员', True)]:
            choose = button(text, lambda checked=False, mode=admin: fill(mode))
            choose.setObjectName('textButton')
            examples.addWidget(choose)
        box.addLayout(examples)

    def _switch(self, register):
        self.heading.setText('创建账号' if register else '欢迎回来')
        self.hint.setText('创建你的个人学习空间' if register else '登录循图，继续你的备考计划')
        self.prompt.setText('已有账号？' if register else '还没有账号？')
        self.toggle.setText('返回登录' if register else '立即注册')
        self.feedback.clear()
        self.tabs.updateGeometry()
        (self.reg_username if register else self.username).setFocus()

    def login(self):
        try:
            self.service.login(self.username.text(), self.password.text())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        except sqlite3.Error:
            feedback(self.feedback, "数据库暂时不可用，请稍后重试或联系管理员。", "error")
            return
        self.feedback.clear()
        self.password.clear()
        self.reg_password.clear()
        self.reg_confirmation.clear()
        self.authenticated.emit()

    def register(self):
        try:
            self.service.register(self.reg_username.text(), self.reg_password.text(), self.reg_confirmation.text())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        except sqlite3.Error:
            feedback(self.feedback, "数据库暂时不可用，请稍后重试或联系管理员。", "error")
            return
        self.username.setText(self.reg_username.text().strip())
        self.password.clear()
        self.reg_password.clear()
        self.reg_confirmation.clear()
        self.tabs.setCurrentIndex(0)
        self.password.setFocus()
        feedback(self.feedback, "注册成功，请使用新账号登录。", "success")
