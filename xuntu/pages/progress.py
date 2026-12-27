"""真实学习事件驱动的知识路线、图表与核验工作台，全程 Python/Qt。"""
import json
from math import ceil

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLineEdit, QPlainTextEdit,
                               QTabWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..widgets import Page, button, card, label, table, feedback
from ._reading import Reader

COLORS = {'未诊断': '#84939f', '学习中': '#3e7fcb', '薄弱': '#d36543', '待复测': '#b78222', '已巩固': '#11876b'}


class KnowledgeMap(QWidget):
    selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.points, self.targets = [], []
        self.setMinimumHeight(170)

    def set_points(self, points):
        self.points = points
        height = max(104, ceil(len(points) / 3) * 82 + 20)
        self.setMinimumHeight(height)
        self.setMaximumHeight(height)
        self.update()

    def paintEvent(self, event):
        self.targets = []
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            width = max(120, (self.width() - 44) / 3)
            for i, point in enumerate(self.points):
                rect = QRectF(8 + (i % 3) * (width + 14), 10 + (i // 3) * 82, width, 66)
                self.targets.append((rect, point['id']))
                color = QColor(COLORS[point['state']])
                p.setPen(QPen(color, 1.3))
                pale = QColor(color)
                pale.setAlpha(18)
                p.setBrush(pale)
                p.drawRoundedRect(rect, 12, 12)
                p.setPen(QColor('#173e43'))
                font = p.font()
                font.setBold(True)
                font.setPixelSize(13)
                p.setFont(font)
                title = p.fontMetrics().elidedText(point['title'], Qt.TextElideMode.ElideRight, int(width - 28))
                p.drawText(rect.adjusted(14, 9, -12, -32), Qt.AlignmentFlag.AlignVCenter, title)
                font.setBold(False)
                font.setPixelSize(12)
                p.setFont(font)
                p.setPen(color)
                p.drawText(rect.adjusted(14, 34, -12, -8), Qt.AlignmentFlag.AlignVCenter,
                           f"{point['state']} · {point['attempts']} 次练习")
            if not self.points:
                p.setPen(QColor('#687c82'))
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '先分析一个目标岗位，建立知识路线。')

    def mousePressEvent(self, event):
        for rect, key in self.targets:
            if rect.contains(event.position()):
                self.selected.emit(key)
                break


class LearningChart(QWidget):
    def __init__(self, mode):
        super().__init__()
        self.mode, self.data = mode, []
        self.setMinimumHeight(190)

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillRect(self.rect(), QColor('#f5faf9'))
            if not self.data:
                p.setPen(QColor('#687c82'))
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '暂无练习数据，完成一轮后显示真实记录。')
                return
            if self.mode == 'score':
                p.setPen(QPen(QColor('#b8cdca'), 1))
                p.drawLine(42, 16, 42, self.height() - 28)
                p.drawLine(42, self.height() - 28, self.width() - 18, self.height() - 28)
                p.drawText(9, 23, '100')
                p.drawText(21, self.height() - 28, '0')
                previous = None
                for i, trial in enumerate(self.data[-20:]):
                    x = 58 + i * (self.width() - 90) / max(1, min(20, len(self.data)) - 1)
                    y = 20 + (100 - trial['score']) * (self.height() - 56) / 100
                    p.setPen(QPen(QColor('#087f91'), 2.4))
                    if previous:
                        p.drawLine(previous[0], previous[1], int(x), int(y))
                    p.setBrush(QColor('#f4b15b'))
                    p.drawEllipse(QRectF(x - 4, y - 4, 8, 8))
                    p.drawText(int(x - 8), int(y - 9), str(round(trial['score'])))
                    previous = (int(x), int(y))
                p.drawText(52, self.height() - 8, '按实际交卷顺序 · 点击下方记录可回看答卷')
            else:
                top = self.data[:5]
                peak = max(value for _, value in top)
                for i, (name, value) in enumerate(top):
                    y = 10 + i * 35
                    p.setPen(QColor('#455d63'))
                    text = p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 180)
                    p.drawText(12, y + 15, text)
                    width = (self.width() - 225) * value / peak
                    p.fillRect(QRectF(195, y + 3, max(3, width), 15), QColor('#d68b56'))
                    p.drawText(int(202 + width), y + 15, str(value))


class ProgressPage(Page):
    def __init__(self, service):
        super().__init__(service, '成长与核验', '岗位 → 有据学习 → 练习 → 独立复测，每一次变化都能回查。')
        self.overview, self.record = None, None
        self.metrics = label('', 'accent')
        self.body.addWidget(self.metrics)
        panel, box = card()
        box.addWidget(label('岗位知识地图 · 点击节点查看课程', 'sectionTitle'))
        self.map = KnowledgeMap()
        self.map.setMaximumHeight(300)
        self.map.selected.connect(self.open_learning)
        box.addWidget(self.map)
        self.body.addWidget(panel)
        self.tabs = QTabWidget()
        route = QWidget()
        layout = QVBoxLayout(route)
        self.tasks = table(['知识点', '状态', '推荐原因', '下一步'])
        layout.addWidget(self.tasks)
        self.tabs.addTab(route, '学习路线')
        charts = QWidget()
        layout = QVBoxLayout(charts)
        layout.addWidget(label('普通面试要点覆盖变化 · 阅读完成不计为掌握', 'sectionTitle'))
        self.scores = LearningChart('score')
        self.scores.setMaximumHeight(200)
        layout.addWidget(self.scores)
        layout.addWidget(label('错因出现次数 · 来自已保存的练习', 'sectionTitle'))
        self.errors = LearningChart('errors')
        self.errors.setMaximumHeight(200)
        layout.addWidget(self.errors)
        self.attempts = table(['知识点', '来源', '结果', '时间', '回看'])
        layout.addWidget(self.attempts)
        self.tabs.addTab(charts, '学习数据')
        audit = QWidget()
        layout = QVBoxLayout(audit)
        self.records = QComboBox()
        self.records.currentIndexChanged.connect(self.load_record)
        layout.addWidget(self.records)
        self.audit_status = label('', 'feedback')
        layout.addWidget(self.audit_status)
        self.readers = QTabWidget()
        self.original, self.raw, self.evidence, self.difference = Reader(), Reader(), Reader(), Reader()
        for reader, title in ((self.original, '原始建议'), (self.raw, '原始输出'),
                              (self.evidence, '独立核验与证据'), (self.difference, '修正差异与轨迹')):
            self.readers.addTab(reader, title)
        self.readers.setMinimumHeight(220)
        layout.addWidget(self.readers)
        self.revised = QPlainTextEdit()
        self.revised.setPlaceholderText('先对照原文独立核验，再填写人工修正后的内容；原始输出将永久保留。')
        self.revised.setMinimumHeight(100)
        self.revised.setMaximumHeight(140)
        layout.addWidget(self.revised)
        self.note = QLineEdit()
        self.note.setPlaceholderText('填写具体核验依据、修正理由或复核结论，不代填真实人工意见')
        layout.addWidget(self.note)
        row = QHBoxLayout()
        for title, action in (('1 独立核验', '独立核验'), ('2 保存人工修正', '人工修正'), ('3 复核并留差异', '复核')):
            row.addWidget(button(title, lambda checked=False, a=action: self.apply_review(a)))
        layout.addLayout(row)
        self.tabs.addTab(audit, '建议核验工作台')
        self.body.addWidget(self.tabs)
        self.status = label('', 'feedback')
        self.body.addWidget(self.status)

    def refresh(self, payload=None):
        self.reset_session()
        if not self.service.job:
            self.metrics.setText('先在岗位分析中建立目标。')
            return
        self.overview = self.service.learning_overview()
        o = self.overview
        self.metrics.setText(f"{o['title']}  ·  {o['total']} 个知识点  ·  薄弱 {o['counts']['薄弱']}  ·  "
                             f"待复测 {o['counts']['待复测']}  ·  已巩固 {o['mastered']}  |  {self.service.execution_mode}")
        self.map.set_points(o['points'])
        self.tasks.setRowCount(len(o['plan']))
        for i, point in enumerate(o['plan']):
            for j, value in enumerate((point['title'], point['state'], point['reason'])):
                self.tasks.setItem(i, j, QTableWidgetItem(value))
            self.tasks.setCellWidget(i, 3, button(point['action'], lambda checked=False, p=point: self.next_step(p)))
        numeric = [a for a in o['attempts'] if a['source'] == '普通面试' and a['score'] is not None]
        self.scores.set_data(numeric)
        self.errors.set_data(sorted(o['mistakes'].items(), key=lambda v: -v[1]))
        self.attempts.setRowCount(len(o['attempts']))
        for i, trial in enumerate(reversed(o['attempts'])):
            outcome = (str(round(trial['score'])) + '/100' if trial['source'] == '普通面试' and trial['score'] is not None
                       else '达标' if trial['score'] == 100 else '待补充')
            for j, value in enumerate((trial['title'], trial['source'], outcome, trial['time'][:16])):
                self.attempts.setItem(i, j, QTableWidgetItem(value))
            self.attempts.setCellWidget(i, 4, button('查看', lambda checked=False, t=trial: self.open_attempt(t)))
        self.records.blockSignals(True)
        for record in self.service.review_records():
            self.records.addItem(f"{record['kind']} · {record['state']} · {record['mode']} · {record['created_at'][:19]}", record['id'])
        self.records.blockSignals(False)
        if self.records.count():
            self.load_record()
        if isinstance(payload, dict) and payload.get('audit'):
            self.tabs.setCurrentIndex(2)

    def open_learning(self, point_id):
        point = next((p for p in (self.overview or {}).get('points', []) if p['id'] == point_id), None)
        if point and point['course_ids']:
            self.go('learning', {'knowledge_point_id': point_id, 'course_id': point['course_ids'][0]})

    def next_step(self, point):
        if point['state'] in ('薄弱', '学习中'):
            self.open_learning(point['id'])
        elif point['state'] == '待复测':
            self.go('coach', {'practice': True, 'point_id': point['id']})
        else:
            self.go('interview', {'new': True, 'point_id': point['id']})

    def open_attempt(self, trial):
        self.go('interview', {'report_id': trial['reference']}) if trial['source'] == '普通面试' else self.go('coach')

    def load_record(self, *args):
        record_id = self.records.currentData()
        if not record_id:
            return
        self.record = r = self.service.review_record(record_id)
        self.original.show_markdown(r['original_text'])
        self.raw.setPlainText(json.dumps(r['raw'], ensure_ascii=False, indent=2))
        self.evidence.setPlainText(json.dumps({'独立核验': r['verified'], '原始证据': r['evidence']}, ensure_ascii=False, indent=2))
        self.difference.setPlainText(r['diff'] + '\n\n' + json.dumps(r['steps'], ensure_ascii=False, indent=2))
        self.revised.setPlainText(r['revised_text'] or r['original_text'])
        self.audit_status.setText(f"{r['state']} · 原文引用校验：{r['verified']['citation_valid']} · 人工判断需填写依据并确认")

    def apply_review(self, action):
        if not self.record:
            return
        try:
            self.service.review_action(self.record['id'], action, self.revised.toPlainText(), self.note.text())
        except ValueError as exc:
            feedback(self.status, str(exc), 'error')
            return
        self.note.clear()
        self.load_record()
        feedback(self.status, action + '已留档，原始输出未被覆盖。', 'success')
        self.changed.emit()

    def reset_session(self):
        self.overview = self.record = None
        self.map.set_points([])
        self.metrics.clear()
        self.tasks.setRowCount(0)
        self.attempts.setRowCount(0)
        self.scores.set_data([])
        self.errors.set_data([])
        self.records.clear()
        for widget in (self.original, self.raw, self.evidence, self.difference, self.revised, self.note, self.status):
            widget.clear()
