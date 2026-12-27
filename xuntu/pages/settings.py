from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLineEdit, QSpinBox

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
        self.build_api_settings()
        self.body.addStretch()

    def build_api_settings(self):
        """非敏感接口设置可提前保存；Key 仅交给当前登录的内存服务。"""
        from ..engine.agent import PRESETS
        panel, box = card()
        box.addWidget(label('云端 AI', 'sectionTitle'))
        box.addWidget(label('用于课件讲义与连续问答、岗位解读、面试点评及针对性追问。', 'muted'))
        form = QFormLayout()
        self.api_provider = QComboBox()
        self.api_provider.addItems(['自定义兼容接口', *PRESETS])
        self.api_base = QLineEdit(self.service.settings.cloud_base)
        self.api_base.setPlaceholderText('服务商提供的 HTTPS Base URL，含 /v1 时请保留')
        self.api_model = QLineEdit(self.service.settings.cloud_model)
        self.api_model.setPlaceholderText('粘贴服务商提供的完整模型 ID，支持自定义模型')
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setMaxLength(512)
        self.api_key.setPlaceholderText('在这里粘贴 API Key；留空可先保存接口设置')
        self.api_key.setAccessibleName('云端 API Key')
        self.api_consent = QCheckBox('允许本次登录发送学习与面试内容到所选服务（可能计费）')
        self.api_imported = QCheckBox('另行允许发送管理员导入的资料片段（请先确认获准外发）')
        for caption, field in [('服务商', self.api_provider), ('Base URL', self.api_base),
                               ('模型 ID', self.api_model), ('API Key', self.api_key)]:
            form.addRow(caption, field)
        box.addLayout(form)
        box.addWidget(label('发送范围：岗位分析使用岗位名称与 JD；学习使用当前问题、最近四轮对话和最多三页课件片段；'
                            '面试使用题目、回答与本地量表。导入资料默认不外发，需另行勾选授权。账号和密码不发送。'
                            'Key 不写入配置、数据库或日志，退出登录后清除。', 'muted'))
        box.addWidget(self.api_consent)
        box.addWidget(self.api_imported)
        controls = QHBoxLayout()
        self.api_save = button('保存接口 / 启用 AI', self.save_api, True)
        self.api_test = button('测试连接', self.test_api)
        self.api_disable = button('停用云端 AI', self.disable_api)
        self.api_environment = button('从环境变量载入', self.load_api_environment)
        for widget in (self.api_save, self.api_test, self.api_disable, self.api_environment):
            controls.addWidget(widget)
        box.addLayout(controls)
        self.api_feedback = label(self.service.ai_label, 'feedback')
        box.addWidget(self.api_feedback)
        self.body.addWidget(panel)
        self.api_provider.currentTextChanged.connect(self.select_api_provider)
        self.api_base.textEdited.connect(lambda: self.api_consent.setChecked(False))
        self.api_model.textEdited.connect(lambda: self.api_consent.setChecked(False))
        self.task.settled.connect(self.unlock_api)

    def select_api_provider(self, name):
        from ..engine.agent import PRESETS
        self.api_key.clear()
        self.api_consent.setChecked(False)
        if name in PRESETS:
            base, _ = PRESETS[name]
            self.api_base.setText(base)
            self.api_model.clear()

    def save_api(self):
        from dataclasses import replace
        from ..config import save_config
        from ..engine.agent import Remote
        if self.task.busy:
            return
        try:
            self.service._stamp()
            base, model, key = self.api_base.text().strip(), self.api_model.text().strip(), self.api_key.text().strip()
            # 只校验地址和模型格式；占位值不会发出请求或保存为真实凭据。
            Remote(base, model, key or 'configuration-only')
            if key and not self.api_consent.isChecked():
                raise ValueError('启用前请确认发送范围与可能的费用。')
            settings = replace(self.service.settings, cloud_base=base, cloud_model=model)
            save_config(settings, self.service.config_path)
            self.service.settings = settings
            self.service.configure_ai(Remote(base, model, key) if key else None,
                                      allow_imported=self.api_imported.isChecked())
        except ValueError as exc:
            feedback(self.api_feedback, str(exc), 'error')
            return
        except OSError:
            feedback(self.api_feedback, '接口设置保存失败，请检查配置文件权限。', 'error')
            return
        self.api_key.clear()
        message = (self.service.ai_label + ' 已启用；可点击“测试连接”。' if key else
                   '接口地址与模型已保存。尚未启用 AI；填入 Key 并勾选授权后再次保存即可。')
        feedback(self.api_feedback, message, 'success')
        self.changed.emit()

    def test_api(self):
        if self.task.busy:
            return
        if self.service.ai is None:
            feedback(self.api_feedback, '请先填入 Key、勾选授权并点击“保存接口 / 启用 AI”。', 'error')
            return
        active = self.service.ai.remote
        if self.api_base.text().strip() != active.base or self.api_model.text().strip() != active.model or self.api_key.text():
            feedback(self.api_feedback, '设置已修改，请先保存并启用后再测试。', 'error')
            return
        for widget in (self.api_save, self.api_test, self.api_disable, self.api_environment):
            widget.setEnabled(False)
        self.file_button.setEnabled(False)
        feedback(self.api_feedback, '正在测试接口连接与 JSON 输出…')
        self.task.start(self.service.check_ai,
                        lambda result: feedback(self.api_feedback, result, 'success'),
                        lambda code, message: feedback(self.api_feedback, message, 'error'), self.unlock_api)

    def unlock_api(self):
        for widget in (self.api_save, self.api_test, self.api_disable, self.api_environment):
            widget.setEnabled(True)

    def disable_api(self):
        if self.task.busy:
            return
        self.service.configure_ai()
        self.api_key.clear()
        self.api_consent.setChecked(False)
        self.api_imported.setChecked(False)
        feedback(self.api_feedback, '已停用云端 AI，并清除本次登录的 Key。')
        self.changed.emit()

    def load_api_environment(self):
        import os
        self.api_provider.setCurrentIndex(0)
        self.api_base.setText(os.getenv('COURSEMAP_API_BASE', self.service.settings.cloud_base))
        self.api_model.setText(os.getenv('COURSEMAP_API_MODEL', self.service.settings.cloud_model))
        self.api_key.setText(os.getenv('COURSEMAP_API_KEY', ''))
        self.api_consent.setChecked(False)
        feedback(self.api_feedback, '已载入环境变量。确认地址、模型和发送范围后点击保存。')

    def reset_session(self):
        self.task.invalidate()
        self.file_feedback.clear()
        self.clear_passwords()
        self.account.clear()
        self.nickname.clear()
        self.feedback.clear()
        self.api_key.clear()
        self.api_imported.setChecked(False)
        self.api_consent.setChecked(False)
        self.api_feedback.setText('云端 AI 未启用')

    def refresh(self, payload=None):
        user = self.service.user
        role = "管理员" if user["role"] == "admin" else "普通用户"
        self.account.setText(f"{user['username']} / {role}")
        self.nickname.setText(user["nickname"])
        self.font_size.setValue(user["font_size"])
        self.feedback.clear()
        self.clear_passwords()
        self.api_key.clear()
        self.api_base.setText(self.service.settings.cloud_base)
        self.api_model.setText(self.service.settings.cloud_model)
        self.api_feedback.setText(self.service.ai_label)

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
