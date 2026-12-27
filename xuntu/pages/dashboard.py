"""工作台按是否有目标岗位，分别提供样例入口和可继续的学习记录。"""
from datetime import date

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .. import coach_store
from ..icons import glyph
from ..widgets import Page, TrailBanner, button, card, display_time, divider, label


EXAMPLES = (
    ('数据分析实习生', 'SQL、Pandas、业务指标', '跟踪新客转化，分析不同渠道的指标波动。要求熟悉 SQL 查询和 Pandas 数据清洗，能用 Python 进行数据分析。'),
    ('Python 后端工程师', '接口设计、HTTP、数据库', '使用 Python 开发后端服务，设计 HTTP 接口，处理网络异常。要求掌握 Python 数据结构、SQL 查询与数据库事务。'),
    ('机器学习实习生', '模型训练、SVM、交叉验证', '训练分类模型，分析验证集上的误差。要求熟悉支持向量机 SVM 和交叉验证，能使用 Python 和 Pandas 清洗数据。'),
)


class _Ring(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(110, 110)
        self.percent = label('', 'metricNumber', False)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignCenter)
        QVBoxLayout(self).addWidget(self.percent)
        self.set_progress(0, 0)

    def set_progress(self, done, total):
        self.ratio = done / total if total else 0
        self.percent.setText(f'{self.ratio:.0%}' if total else '—')
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)
            p.setPen(QPen(QColor('#e3f1eb'), 10))
            p.drawEllipse(rect)
            if self.ratio:
                pen = QPen(QColor('#109676'), 10)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawArc(rect, 90 * 16, round(-360 * self.ratio * 16))


def _mark(name, color, bg):
    icon = label('', wrap=False)
    icon.setFixedSize(44, 44)
    icon.setPixmap(glyph(name, color).pixmap(22, 22))
    icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    icon.setStyleSheet(f'background: {bg}; border-radius: 13px;')
    return icon


def _entry(icon, title, detail, callback):
    item = button('', callback)
    item.setAccessibleName(title)
    item.setObjectName('entry')
    item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    item.setMinimumHeight(62)
    row = QHBoxLayout(item)
    row.setSpacing(14)
    row.setContentsMargins(4, 4, 8, 4)
    row.addWidget(_mark(*icon))
    text = QVBoxLayout()
    text.setSpacing(5)
    text.addStretch()
    text.addWidget(label(title, 'courseHighlight', False))
    caption = label(detail, 'muted', False)
    text.addWidget(caption)
    text.addStretch()
    row.addLayout(text, 1)
    arrow = label('', wrap=False)
    arrow.setPixmap(glyph('chevron', '#819a92').pixmap(18, 18))
    row.addWidget(arrow)
    return item, caption


class DashboardPage(Page):
    def __init__(self, service):
        super().__init__(service, '', '')
        self.body.setSpacing(18)
        self.welcome = self.body.itemAt(0).widget()
        self.body.itemAt(1).widget().hide()
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.welcome, 1)
        calendar = label('', wrap=False)
        calendar.setPixmap(glyph('calendar', '#567970').pixmap(17, 17))
        top.addWidget(calendar)
        self.date = label('', 'muted', False)
        top.addWidget(self.date)
        self.body.addLayout(top)
        self.banner = TrailBanner()
        self.banner.setMinimumHeight(190)
        self.banner.setMaximumHeight(256)
        hero = QVBoxLayout(self.banner)
        hero.setContentsMargins(30, 20, 15, 20)
        hero.setSpacing(8)
        hero.addStretch()
        eyebrow = QHBoxLayout()
        flag = label('', wrap=False)
        flag.setPixmap(glyph('flag').pixmap(16, 16))
        eyebrow.addWidget(flag)
        self.kicker = label('', 'accent', False)
        eyebrow.addWidget(self.kicker)
        eyebrow.addStretch()
        hero.addLayout(eyebrow)
        self.target = label('', 'heroTitle', False)
        self.detail = label('', 'heroDetail', False)
        hero.addWidget(self.target)
        hero.addWidget(self.detail)
        hero.addSpacing(8)
        self.coach = button('', lambda: self.go('coach', {'plan': True}), True)
        self.job = button('', lambda: self.go('job'))
        self.actions = QHBoxLayout()
        self.actions.setSpacing(12)
        hero.addLayout(self.actions)
        hero.addStretch()
        self.body.addWidget(button('查看知识地图、学习路线与核验记录  →', lambda: self.go('progress')))
        self.body.addWidget(self.banner, 2)
        self.first = self._first_steps()
        self.overview = self._overview()
        self.body.addWidget(self.first, 4)
        self.body.addWidget(self.overview, 4)

    @staticmethod
    def _split():
        area = QWidget()
        panels = QHBoxLayout(area)
        panels.setContentsMargins(0, 0, 0, 0)
        panels.setSpacing(18)
        left, main = card()
        right, side = card()
        panels.addWidget(left, 6)
        panels.addWidget(right, 4)
        return area, main, side

    def _first_steps(self):
        area, main, side = self._split()
        main.addWidget(label('用示例岗位试一试', 'sectionTitle', False))
        main.addWidget(label('选一个方向，修改示例后再分析。', 'muted'))
        icons = [('dashboard', '#087963', '#e3f3ee'), ('job', '#4576ba', '#eaf1fc'),
                 ('spark', '#c96630', '#fff0df')]
        for i, ((title, detail, desc), icon) in enumerate(zip(EXAMPLES, icons)):
            if i:
                main.addWidget(divider())
            item, _ = _entry(icon, title, detail, lambda checked=False, t=title, d=desc:
                             self.go('job', {'example': (t + ' · 自编示例', d)}))
            main.addWidget(item, 1)
        side.addWidget(label('备考路线', 'sectionTitle', False))
        for n, (title, detail) in enumerate((('确定目标', '从岗位描述中提取技能要求。'),
                                            ('按计划练习', '按日程安排练习，用课件查漏补缺。'),
                                            ('回看与复测', '分析错因，换一道题验证掌握情况。')), 1):
            step = QHBoxLayout()
            step.setSpacing(14)
            number = label(f'0{n}', 'trailStep', False)
            step.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
            words = QVBoxLayout()
            words.setSpacing(6)
            words.addWidget(label(title, 'courseHighlight', False))
            words.addWidget(label(detail, 'muted'))
            step.addLayout(words, 1)
            side.addStretch()
            side.addLayout(step)
        side.addStretch()
        return area

    def _overview(self):
        area, main, side = self._split()
        main.setSpacing(8)
        main.addWidget(label('继续备考', 'sectionTitle', False))
        for name, icon, callback in (
                ('课程学习', ('book', '#087963', '#e3f3ee'), self.continue_learning),
                ('面试练习', ('interview', '#c96630', '#fff0df'), lambda: self.go('interview', {'new': True}))):
            item, detail = _entry(icon, name, '', callback)
            main.addWidget(item, 2)
            if name == '课程学习':
                self.latest = detail
            else:
                self.interviews = detail
        main.addWidget(divider())
        heading = QHBoxLayout()
        heading.addWidget(label('最近活动', 'sectionTitle', False), 1)
        history = button('全部记录  →', lambda: self.go('history'))
        history.setObjectName('textButton')
        heading.addWidget(history)
        main.addLayout(heading)
        self.recent = []
        for _ in range(2):
            row = QHBoxLayout()
            stamp = label('', 'smallMuted', False)
            text = label('', 'activityText', False)
            self.recent.append((text, stamp))
            row.addWidget(text, 1)
            row.addWidget(stamp)
            main.addLayout(row, 1)
        side.setSpacing(10)
        side.addWidget(label('当前岗位进度', 'sectionTitle', False))
        side.addStretch(1)
        self.progress = _Ring()
        side.addWidget(self.progress, 0, Qt.AlignmentFlag.AlignCenter)
        self.learning_summary = label('', 'muted', False)
        self.learning_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(self.learning_summary)
        side.addStretch(1)
        side.addWidget(divider())
        self.metric_values = []
        for title in ('累计学习记录', '累计完成课程', '累计面试练习'):
            row = QHBoxLayout()
            row.addWidget(label(title, 'muted', False), 1)
            number = label('0', 'courseHighlight', False)
            self.metric_values.append(number)
            row.addWidget(number)
            side.addLayout(row, 1)
        return area

    def _actions(self, job, caption):
        first, second = (self.coach, self.job) if job else (self.job, self.coach)
        self.job.setText('调整岗位' if job else '分析目标岗位')
        self.coach.setText(caption)
        while self.actions.count():
            self.actions.takeAt(0)
        for item in (first, second):
            item.setProperty('primary', item is first)
            item.style().unpolish(item)
            item.style().polish(item)
            item.setIcon(glyph('compass' if item is self.coach else 'job', '#fff' if item is first else '#087963'))
            item.setIconSize(QSize(18, 18))
            self.actions.addWidget(item)
        self.actions.addStretch()

    @staticmethod
    def _short(widget, value, width):
        widget.setToolTip(value)
        widget.setText(widget.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, width))

    def refresh(self, payload=None):
        s = self.service
        job = s.job
        today = date.today()
        self.date.setText(f'{today.month} 月 {today.day} 日  星期{"一二三四五六日"[today.weekday()]}')
        self._short(self.welcome, f"欢迎回来，{s.user['nickname']}", 475)
        self.first.setVisible(not job)
        self.overview.setVisible(bool(job))
        if not job:
            self.kicker.setText('开始备考')
            self._short(self.target, '从目标岗位出发', 320)
            self.detail.setText('粘贴招聘要求，找到需要优先学习的知识点。')
            self._actions(False, '体验备考教练')
            return
        self.kicker.setText('当前目标岗位')
        self._short(self.target, job['title'], 318)
        state = coach_store.load(s, job['id']) if hasattr(s, '_stamp') else {}
        last = {i['case_id']: i for i in state.get('history', [])}
        due = sum(bool(i.get('due')) and i['due'] <= today.isoformat() for i in last.values())
        caption = '继续情境面试' if state.get('session') else '查看今日计划'
        if due and not state.get('session'):
            caption = f'今日复测 · {due} 项'
        self.detail.setText(f"每日 {state.get('minutes', 30)} 分钟　·　已练 {len(last)} 个考点　·　待复测 {due} 项")
        self._actions(True, caption)
        records = s.own_learning()
        available = {c['id'] for c in s.list_courses()} & set(job.get('course_ids', []))
        current = [r for r in records if r['job_id'] == job['id'] and r['course_id'] in available]
        done = len({r['course_id'] for r in current if r['status'] == '已完成'})
        self.progress.set_progress(done, len(available))
        self.learning_summary.setText(f'阅读完成 {done} / {len(available)} 门岗位相关课程' if available else '暂无岗位相关已发布课程')
        interviews = [r for r in s.own_interviews() if r['status'] != '进行中']
        values = (len(records), sum(r['status'] == '已完成' for r in records), len(interviews))
        for widget, value in zip(self.metric_values, values):
            widget.setText(str(value))
        latest = max(current, key=lambda r: r['time'], default=None)
        self._short(self.latest, f"{latest['title']}  ·  {latest['status']}" if latest else '根据岗位知识点选择一门课', 240)
        self.interviews.setText('按岗位要求答题，查看逐题反馈')
        recent = [(r['time'], f"学习  ·  {r['title']}  ·  {r['status']}") for r in records]
        recent += [(r['time'], f"面试  ·  {r['job']}  ·  {r['status']}") for r in interviews]
        recent.sort(reverse=True)
        for i, (text, stamp) in enumerate(self.recent):
            if i < len(recent):
                when, title = recent[i]
                self._short(text, title, 250)
                stamp.setText(display_time(when))
            else:
                self._short(text, '' if i else '学习或面试后，可在这里回看记录。', 250)
                stamp.clear()

    def reset_session(self):
        for widget in (self.welcome, self.kicker, self.target, self.detail, self.latest, self.interviews,
                       self.learning_summary, self.coach, *[w for pair in self.recent for w in pair]):
            widget.setToolTip('')
            widget.setText('')
        self.progress.set_progress(0, 0)
        for value in self.metric_values:
            value.setText('0')

    def continue_learning(self):
        job = self.service.job
        if not job:
            self.go('job')
            return
        available = {c['id'] for c in self.service.list_courses()}
        records = [r for r in self.service.own_learning() if r['job_id'] == job['id'] and r['course_id'] in available]
        latest = max(records, key=lambda r: r['time'], default=None)
        self.go('learning', {'job_id': job['id'], 'course_id': latest['course_id']} if latest else None)
