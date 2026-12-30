"""阅读和组卷共用的本次登录授权。授权动作本身不发送课件。"""
from urllib.parse import urlsplit

from PySide6.QtWidgets import QMessageBox


def needs_consent(service):
    ai = service.ai
    return bool(ai and ai.is_cloud and not ai.allow_imported)


def authorize_imports(parent, service):
    ai, owner = service.ai, service.session
    if not needs_consent(service):
        return ai is not None
    choice = QMessageBox.question(
        parent, '授权导入课件',
        f'允许本次登录将导入课件的文字片段发送到 {urlsplit(ai.remote.base).hostname} 吗？\n\n'
        '这项授权适用于所有导入课件。翻译、讲解、问答和出题时会按需发送相关片段，可能产生 API 费用。'
        '请确认你有权发送这些内容。\n\n'
        '可在「用户设置 → 云端 AI」撤销，退出登录后自动失效。拒绝后仍可阅读和使用本地题库。',
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    if choice != QMessageBox.StandardButton.Yes or service.session is not owner or service.ai is not ai:
        return False
    service.configure_ai(ai.remote, allow_imported=True)
    return True
