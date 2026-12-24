from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLineEdit, QSpinBox

from ..tasks import AsyncTask
from ._files import save_file

from ..widgets import Page, button, card, label, feedback


class SettingsPage(Page):
    def __init__(self, service):
        super().__init__(service, "用户设置", "管理个人资料、阅读偏好和账号安全。")
        self.body.setSpacing(12)
        self.task = AsyncTask(self)
        self.task.settled.connect(lambda: self.file_button.setEnabled(True))
        data, box = card()
        row = QHBoxLayout()
        row.addWidget(label("个人学习记录", "sectionTitle"))
        row.addStretch()
        self.export_button = self.file_button = button("导出学习记录", lambda: save_file(self))
        row.addWidget(self.export_button)
        box.addLayout(row)
        box.addWidget(label("将讲义、问答和面试结果导出为 Markdown，不覆盖已有文件。", "muted"))
        self.file_feedback = label("", "feedback")
        self.file_feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.file_feedback)
        forms = QHBoxLayout()
        forms.setSpacing(14)
        profile, box = card()
        box.addWidget(label("基本信息", "sectionTitle"))
        form = QFormLayout()
        self.account = label("")
        self.account.setMinimumHeight(40)
        self.nickname = QLineEdit()
        self.font_size = QSpinBox()
        self.font_size.setRange(13, 22)
        self.font_size.setSuffix(" 像素")
        form.addRow("账号 / 角色", self.account)
        form.addRow("昵称", self.nickname)
        form.addRow("阅读字号", self.font_size)
        box.addLayout(form)
        box.addStretch()
        box.addWidget(button("保存基本信息", self.save_profile, True), 0, Qt.AlignmentFlag.AlignRight)
        forms.addWidget(profile, 1)
        security, box = card()
        box.addWidget(label("修改密码", "sectionTitle"))
        form = QFormLayout()
        self.old_password = QLineEdit()
        self.new_password = QLineEdit()
        self.confirmation = QLineEdit()
        for text, field in (("当前密码", self.old_password), ("新密码", self.new_password), ("确认新密码", self.confirmation)):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(text, field)
        box.addLayout(form)
        box.addStretch()
        box.addWidget(button("修改密码", self.save_password), 0, Qt.AlignmentFlag.AlignRight)
        forms.addWidget(security, 1)
        self.body.addLayout(forms)
        self.feedback = label("", "feedback")
        self.body.addWidget(self.feedback)
        self.body.addWidget(data)
        self.body.addStretch()

    def reset_session(self):
        self.task.invalidate()
        self.file_feedback.clear()
        self.clear_passwords()
        self.account.clear()
        self.nickname.clear()
        self.feedback.clear()

    def refresh(self, payload=None):
        user = self.service.user
        role = "管理员" if user["role"] == "admin" else "普通用户"
        self.account.setText(f"{user['username']} / {role}")
        self.nickname.setText(user["nickname"])
        self.font_size.setValue(user["font_size"])
        self.feedback.clear()
        self.clear_passwords()

    def save_profile(self):
        try:
            self.service.update_profile(self.nickname.text(), self.font_size.value())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        feedback(self.feedback, "基本信息已保存。阅读字号在打开课程时应用。", "success")
        self.changed.emit()

    def clear_passwords(self):
        for field in (self.old_password, self.new_password, self.confirmation):
            field.clear()

    def save_password(self):
        try:
            self.service.change_password(self.old_password.text(), self.new_password.text(), self.confirmation.text())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        self.clear_passwords()
        feedback(self.feedback, "密码已修改，下次登录请使用新密码。", "success")
