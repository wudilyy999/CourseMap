"""备考教练：计划、练习、复盘、资料。所有模型提案都在会话与岗位复核后才展示。"""
from copy import deepcopy
from html import escape
from threading import Event
from PySide6.QtCore import QSignalBlocker, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog,
    QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QSizePolicy, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .. import coach_store
from ..coach import Coach, ROLES, STAGES, STATUS, related
from ..engine import planning
from ..engine.agent import DecisionAPI, Remote, PRESETS
from ..tasks import AsyncTask
from ..icons import glyph
from ..widgets import Page, TrailBanner, button, card, feedback, label
from ._reading import Reader, text_html


DIVIDER = '<hr style="background-color:#dfe8e5;">'


def row(layout, *widgets):
    line = QHBoxLayout()
    for item in widgets:
        if item is None:
            line.addStretch()
        else:
            line.addWidget(item)
    layout.addLayout(line)
    return line


def action(text, callback, icon, style=''):
    w = button(text, callback, style == 'primary')
    if style and style != 'primary':
        w.setObjectName(style)
    w.setIcon(glyph(icon, '#ffffff' if style == 'primary' else '#647873' if style == 'quietButton' else '#087963'))
    return w


def panel():
    frame, box = card()
    box.setContentsMargins(18, 16, 18, 16)
    box.setSpacing(10)
    return frame, box


def mark(name):
    icon = label('', wrap=False)
    icon.setPixmap(glyph(name).pixmap(20, 20))
    return icon


def banner(title, text, *actions):
    frame = TrailBanner()
    frame.setMinimumHeight(180)
    frame.setMaximumHeight(230)
    box = QVBoxLayout(frame)
    box.setContentsMargins(26, 20, 26, 20)
    box.setSpacing(10)
    box.addStretch()
    heading = label(title, wrap=False)
    heading.setStyleSheet('color:#162e2c; font-size:23px; font-weight:600;')
    box.addWidget(heading)
    box.addWidget(label(text, 'muted', False))
    box.addSpacing(4)
    row(box, *actions, None)
    box.addStretch()
    return frame


def combo(*options):
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(5)
    box.addItems(options)
    return box


def detail(parent, title, text):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(640, 450)
    layout = QVBoxLayout(dialog)
    output = Reader()
    output.setPlainText(text)
    layout.addWidget(output)
    layout.addWidget(button('关闭', dialog.accept))
    dialog.exec()


class _Cancellable:
    def __init__(self, api, stopped):
        self.api, self.stopped, self.label = api, stopped, api.label

    def choose(self, *args):
        if self.stopped.is_set():
            raise InterruptedError
        return self.api.choose(*args)


class CoachPage(Page):
    def __init__(self, service):
        super().__init__(service, '备考教练', '从一条岗位要求出发，练习、核对依据，再用新题验证。')
        self.body.setSpacing(10)
        self.title = self.body.itemAt(0).widget()
        self.subtitle = self.body.itemAt(1).widget()
        self.task = AsyncTask(self)
        self.stopped = Event()
        self.task.settled.connect(self.unlock)
        self.engine = self.view = self.api = None
        self.draft_timer = QTimer(self, singleShot=True, interval=480)
        self.draft_timer.timeout.connect(self.save_draft)
        self.mode = label('', 'badge', False)
        self.config = action('教练设置', self.configure, 'settings')
        self.config.setToolTip('配置 Agent / API')
        self.cancel = button('取消请求', self.cancel_request)
        self.cancel.hide()
        header = QHBoxLayout()
        header.addWidget(self.title, 1)
        for w in self.mode, self.cancel, self.config:
            header.addWidget(w)
        self.body.insertLayout(0, header)
        self.notice = label('', 'feedback')
        self.body.addWidget(self.notice)
        self.tabs = QTabWidget()
        self.tabs.setObjectName('coachTabs')
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.tabs.setMinimumHeight(360)
        self.body.addWidget(self.tabs, 1)
        self._plan_tab()
        self._practice_tab()
        self._review_tab()
        self._search_tab()
        self._source_tab()
        for reader in self.findChildren(Reader):
            doc = reader.document()
            doc.setDefaultStyleSheet(doc.defaultStyleSheet() + '''
                a {color:#087963; text-decoration:none;}
                h3 {margin:12px 0 5px; color:#087963;}
                .meta {font-size:13px; color:#647873; margin:3px 0 5px; line-height:130%;}
                .entry {color:#162e2c; font-weight:600; margin:3px 0; line-height:125%;}
                .lead {font-size:18px; color:#162e2c; font-weight:600; margin:0 0 9px;}
            ''')
        for reader in (self.plan, self.links):
            doc = reader.document()
            doc.setDefaultStyleSheet(doc.defaultStyleSheet() + 'p {margin:3px 0; line-height:130%;}')
        self.topic.currentIndexChanged.connect(self.on_topic)
        self.reset_session()

    def heightForWidth(self, width):
        # QScrollArea 否则会把所有页签的编辑器按首选高度相加，令提交按钮落到屏外。
        wrapped = (self.subtitle, self.notice)
        extra = sum(max(0, w.heightForWidth(max(100, width-52))-w.minimumSizeHint().height())
                    for w in wrapped if not w.isHidden())
        return self.minimumSizeHint().height() + extra

    def on_topic(self):
        self.topic.setToolTip(self.topic.currentText())
        if self.filter.currentIndex() == 4:
            self.sources()

    def tab(self, name):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 12, 0, 0)
        box.setSpacing(10)
        self.tabs.addTab(page, name)
        return box

    def _plan_tab(self):
        box = self.tab('今日计划')
        self.sample = button('试用数据分析样例', self.sample_job)
        self.welcome = banner('你想准备什么岗位？', '贴入招聘要求，按你的时间安排第一场练习。',
                              action('添加目标岗位', lambda: self.go('job'), 'job', 'primary'), self.sample)
        box.addWidget(self.welcome, 3)
        self.guide, guide = panel()
        steps = QHBoxLayout()
        guide.addStretch()
        guide.addLayout(steps)
        guide.addStretch()
        for icon, title, text in [('calendar', '安排今日练习', '从岗位原文提取考点，标明推断内容。'),
                                  ('interview', '独立回答', '先说出你的判断，再对照原句和数据反例。'),
                                  ('history', '换题复测', '到期后换道题，看看能否独立解决。')]:
            step = QVBoxLayout()
            step.setContentsMargins(8, 0, 8, 0)
            step.setSpacing(12)
            row(step, mark(icon), label(title, 'sectionTitle', False), None)
            step.addWidget(label(text, 'muted'))
            steps.addLayout(step, 1)
        box.addWidget(self.guide, 2)

        self.agenda, main = panel()
        self.budget, side = panel()
        self.budget.setFixedWidth(222)
        row(box, self.agenda, self.budget).setStretch(0, 1)
        self.summary = label('', 'sectionTitle', False)
        self.duration = label('', 'muted', False)
        row(main, mark('calendar'), self.summary, None, mark('time'), self.duration)
        self.plan = Reader()
        self.plan.anchorClicked.connect(self.pick)
        main.addWidget(self.plan, 1)
        self.recommend = action('教练选题', self.suggest, 'spark', 'textButton')
        self.begin = action('开始今日练习', self.begin_today, 'play', 'primary')
        row(main, self.recommend, None, self.begin)

        self.compare = button('对比岗位', self.compare_jobs)
        self.switch = button('切换岗位', self.switch_job)
        more = action('岗位管理', None, 'job', 'quietButton')
        more.setStyleSheet('QPushButton::menu-indicator {image:none; width:0px;}')
        menu = QMenu(more)
        menu.addAction('编辑岗位', lambda: self.go('job'))
        for w in (self.switch, self.compare):
            w.setParent(self.budget)
            w.hide()
            menu.addAction(w.text(), w.click)
        more.setMenu(menu)
        row(side, label('计划设置', 'sectionTitle', False), None, more)
        side.addSpacing(6)
        self.role = combo()
        for key, name in ROLES.items():
            self.role.addItem(name, key)
        side.addWidget(label('练习方向', 'smallMuted'))
        side.addWidget(self.role)
        self.days, self.minutes = QSpinBox(), QSpinBox()
        for spin, name, suffix, limit, start in [(self.days, '剩余', ' 天', 90, 1), (self.minutes, '每天', ' 分钟', 180, 5)]:
            spin.setRange(start, limit)
            spin.setSuffix(suffix)
            spin.setMinimumWidth(118)
            row(side, label(name, 'muted', False), None, spin)
        side.addSpacing(4)
        self.replan = button('更新计划', self.apply)
        side.addWidget(self.replan)
        side.addStretch()
        self.plan_index = QWidget()
        index = QVBoxLayout(self.plan_index)
        index.setContentsMargins(0, 0, 0, 0)
        index.setSpacing(3)
        index.addWidget(label('快速查看', 'smallMuted', False))
        for title, icon, target in [('岗位依据', 'search', 'evidence'), ('能力记录', 'history', 'record')]:
            jump = action(title, lambda checked=False, key=target: self.plan.scrollToAnchor(key), icon, 'textButton')
            jump.setStyleSheet('text-align:left;')
            index.addWidget(jump)
        side.addWidget(self.plan_index)
        self.budget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is getattr(self, 'budget', None) and event.type() == event.Type.Resize:
            self.plan_index.setVisible(obj.height() >= 430)
        return super().eventFilter(obj, event)

    def _practice_tab(self):
        box = self.tab('情境面试')
        self.setup, form = panel()
        form.setContentsMargins(26, 22, 26, 22)
        self.topic, self.level, self.count = combo(), combo('基础', '进阶', '综合'), combo()
        self.start_button = action('出题', self.start, 'play', 'primary')
        self.setup_title = label('准备一场情境面试', 'sectionTitle', False)
        row(form, mark('interview'), self.setup_title, None)
        self.setup_hint = label('', 'muted')
        form.addWidget(self.setup_hint)
        form.addStretch()
        self.choices = QWidget()
        fields = QVBoxLayout(self.choices)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(12)
        fields.addWidget(label('起始考点', 'smallMuted'))
        fields.addWidget(self.topic)
        for line in (row(fields, label('难度', 'smallMuted'), label('题量', 'smallMuted')),
                     row(fields, self.level, self.count)):
            line.setStretch(0, 1)
            line.setStretch(1, 1)
        form.addWidget(self.choices)
        form.addStretch()
        self.back_plan = button('设置练习方向', lambda: self.tabs.setCurrentIndex(0), True)
        self.rules = label('自编情境题，到期优先复测。', 'smallMuted', False)
        row(form, self.rules, None, self.back_plan, self.start_button)
        box.addWidget(self.setup, 1)

        self.exam, exam = panel()
        self.progress = label('', 'accent', False)
        self.finish = button('结束本场', self.end)
        self.finish.setObjectName('quietButton')
        row(exam, mark('interview'), self.progress, None, self.finish)
        self.prompt = Reader()
        self.prompt.setMinimumHeight(92)
        exam.addWidget(self.prompt, 5)
        self.answer = QPlainTextEdit()
        self.answer.setPlaceholderText('先说明你的判断，再说理由与边界。')
        self.answer.setMinimumHeight(88)
        self.answer.textChanged.connect(self.queue_draft)
        exam.addWidget(self.answer, 5)
        self.submit = action('提交回答', self.send_answer, 'check', 'primary')
        self.draft_note = label('', 'smallMuted', False)
        row(exam, self.draft_note, None, self.submit)
        box.addWidget(self.exam, 1)

    def _review_tab(self):
        box = self.tab('复盘与复测')
        self.no_review = banner('从第一道题开始复盘', '提交后，对照原答、错因和反例，再试一道追问。',
                                action('去练习', lambda: self.tabs.setCurrentIndex(1), 'play', 'primary'))
        box.addWidget(self.no_review)
        self.review_card, body = panel()
        self.history = combo()
        self.history.currentIndexChanged.connect(self.review)
        self.retry = action('回答追问', self.revise, 'interview', 'primary')
        self.review_due = action('到期复测', self.retest, 'history', 'primary')
        row(body, self.history, self.review_due, self.retry).setStretch(0, 1)
        self.report = Reader()
        self.report.anchorClicked.connect(self.open_source)
        body.addWidget(self.report, 1)
        self.dispute = action('记录复核意见', self.appeal, 'edit', 'quietButton')
        self.open_course = action('回到关联课程', self.course, 'learning', 'quietButton')
        self.clear_progress = action('清除练习', self.delete_progress, 'trash', 'quietButton')
        jump = action('复盘目录', None, 'book', 'textButton')
        self.contents = QMenu(jump)
        jump.setMenu(self.contents)
        row(body, jump, self.open_course, self.dispute, None, self.clear_progress)
        box.addWidget(self.review_card, 1)
        box.setAlignment(Qt.AlignmentFlag.AlignTop)

    def _search_tab(self):
        box = self.tab('查课件 / 项目')
        entry, form = panel()
        self.purpose = combo('跨课程提问', '项目深挖')
        self.purpose.setMinimumWidth(155)
        row(form, self.purpose, None, label('原文仅在本机处理，请去除个人与团队机密。', 'smallMuted', False))
        self.question = QPlainTextEdit()
        self.question.setPlaceholderText('例如：LEFT JOIN 为什么能保留没有订单的用户？')
        self.purpose.currentIndexChanged.connect(lambda index: self.question.setPlaceholderText(
            '写下你真实完成的工作，例如负责的模块、做过的取舍和验证方式。' if index else '例如：LEFT JOIN 为什么能保留没有订单的用户？'))
        self.question.setFixedHeight(84)
        form.addWidget(self.question)
        row(form, label(self.service.retrieval_label, 'smallMuted'), None, action('询问教练', self.ask, 'spark', 'primary'))
        box.addWidget(entry)
        result, output = panel()
        row(output, mark('book'), label('教练回复', 'sectionTitle', False), None)
        self.reply = Reader()
        self.reply.setPlaceholderText('有依据才引用；项目追问不会替你编造指标。')
        output.addWidget(self.reply, 1)
        box.addWidget(result, 1)

    def _source_tab(self):
        box = self.tab('来源库')
        library, body = panel()
        self.filter = combo('全部来源', '面试经历', '招聘岗位', '技术文档', '当前题线索')
        self.filter.setMinimumWidth(150)
        self.keyword = QLineEdit()
        self.keyword.addAction(glyph('search', '#647873'), QLineEdit.ActionPosition.LeadingPosition)
        self.keyword.setClearButtonEnabled(True)
        self.keyword.setPlaceholderText('搜平台、技能、标题或来源编号')
        self.filter.currentIndexChanged.connect(self.sources)
        self.keyword.textChanged.connect(self.sources)
        self.total = label('', 'badge', False)
        row(body, self.keyword, self.filter, self.total).setStretch(0, 1)
        self.links = Reader()
        self.links.anchorClicked.connect(self.open_source)
        body.addWidget(self.links, 1)
        body.addWidget(label('面经是个人回忆，并非企业题库。点击标题在浏览器打开公开原页。', 'smallMuted'))
        box.addWidget(library, 1)

    def reset_session(self):
        self.stopped.set()
        self.task.invalidate()
        self.draft_timer.stop()
        self.view = None
        self.api = None
        if getattr(self.service, 'mode', '') in ('local-api', 'ollama'):
            self.api = DecisionAPI(self.service.settings)
        self.mode.setText(self.api.label if self.api else '离线策略')
        self.mode.setMaximumWidth(240)
        for field in (self.history, self.topic, self.question, self.reply, self.answer, self.prompt, self.plan,
                      self.notice, self.report, self.keyword, self.subtitle, self.progress, self.draft_note):
            field.clear()
        self.tabs.tabBar().show()
        self.tabs.setCurrentIndex(0)
        self.filter.setCurrentIndex(0)
        self.purpose.setCurrentIndex(0)
        self.level.setCurrentIndex(0)
        self.links.clear()
        self.total.clear()
        self.cancel.hide()

    def configure(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('选择备考教练的决策方式')
        form = QFormLayout(dialog)
        provider = combo('离线策略')
        if self.service.mode in ('local-api', 'ollama'):
            provider.addItem('本机 API')
        provider.addItems([*PRESETS, '环境变量'])
        provider.setMinimumWidth(270)
        model, key = QLineEdit(), QLineEdit()
        key.setEchoMode(QLineEdit.EchoMode.Password)
        key.setMaxLength(512)
        endpoint = label('', 'muted')
        consent = QCheckBox('允许本次登录使用所选云端服务（可能计费）')
        warning = label('', 'feedback')
        def change(name):
            key.clear()
            cloud = name in PRESETS or name == '环境变量'
            consent.setChecked(False)
            consent.setEnabled(cloud)
            key.setEnabled(name in PRESETS)
            model.setEnabled(name in PRESETS)
            model.setText(PRESETS[name][1] if name in PRESETS else '')
            if name == '环境变量':
                try:
                    config = Remote.environment()
                    endpoint.setText(config.base)
                    model.setText(config.model)
                except ValueError:
                    endpoint.setText('需设置 COURSEMAP_API_BASE / MODEL / KEY。')
            else:
                endpoint.setText(PRESETS[name][0] if cloud else '数据仅在本机处理。')
            warning.clear()
        provider.currentTextChanged.connect(change)
        change(provider.currentText())
        for text, field in [('决策方式', provider), ('请求地址', endpoint), ('模型 ID', model), ('API Key', key)]:
            form.addRow(text, field)
        info = label('云端只接收题包标签和问法、任务预算、状态统计、公开来源摘要和随包引文。不会发送账号、JD 原文、个人回答、问题、项目原文或导入的课件。每个动作最多 3 次请求。密钥不写入配置或进度。', 'muted')
        info.setMaximumWidth(450)
        form.addRow(info)
        form.addRow(consent)
        form.addRow(warning)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        def accept():
            name = provider.currentText()
            try:
                if consent.isEnabled() and not consent.isChecked():
                    raise ValueError('请确认发送范围及计费，或选择离线策略。')
                remote = (Remote.environment() if name == '环境变量' else
                          Remote(PRESETS[name][0], model.text().strip(), key.text().strip()) if name in PRESETS else None)
                self.api = DecisionAPI(self.service.settings, remote) if name != '离线策略' else None
            except ValueError as exc:
                feedback(warning, str(exc), 'error')
                return
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            self.mode.setText(self.api.label if self.api else '离线策略')
            feedback(self.notice, '已切换决策方式。选题或提交回答时才会发起请求；结果中可查看实际调用路径。')
        key.clear()
        dialog.deleteLater()

    def refresh(self, payload=None):
        job = self.service.job
        if self.task.busy and job and self.view and self.view['job_id'] == job['id']:
            return
        if not self.engine:
            self.engine = Coach(self.service)
        previous = self.view
        if not job or not previous or previous['job_id'] != job['id']:
            self.stopped.set()
            self.task.invalidate()
            self.draft_timer.stop()
            self.question.clear()
            self.reply.clear()
            self.keyword.clear()
            self.tabs.setCurrentIndex(0)
        elif previous:
            self.save_draft()
        self.view = self.engine.view(job['id']) if job else None
        self.subtitle.setText(('目标岗位  /  ' + job['title']) if job else '先添加目标岗位，或通过公开资料了解不同方向。')
        self.notice.clear()
        for reader in self.findChildren(Reader):
            reader.set_size(self.service.user['font_size'])
        self.paint_state()
        if self.view and self.view['state'].get('session'):
            self.tabs.setCurrentIndex(1)
        elif payload and payload.get('plan'):
            self.tabs.setCurrentIndex(0)
        elif payload and payload.get('practice') and self.view:
            self.tabs.setCurrentIndex(1)

    def paint_state(self):
        v = self.view
        state = v['state'] if v else {}
        session = state.get('session')
        ids = v['available'] if v else []
        for i in range(self.tabs.count()):
            self.tabs.setTabEnabled(i, i == 1 if session else (i in (0, 4) or bool(v)))
        for field in (self.role, self.days, self.minutes, self.replan, self.compare):
            field.setEnabled(bool(v))
        self.welcome.setVisible(not v)
        self.guide.setVisible(not v)
        self.agenda.setVisible(bool(v))
        self.budget.setVisible(bool(v))
        self.switch.setEnabled(bool(v))
        self.sample.setVisible(not v)
        self.begin.setVisible(bool(ids))
        self.begin.setEnabled(bool(ids))
        today = bool(v and v['plan'] and v['plan'][0]['day'] == 1)
        self.recommend.setEnabled(today)
        self.recommend.setVisible(today)
        schedule = [i for i in v['plan'] if i['day'] == 1] if v else []
        self.summary.setText(f'今日任务  {len(schedule)} 项' if schedule else '今日任务')
        self.duration.setText(f'约 {sum(i["minutes"] for i in schedule)} 分钟' if schedule else '暂无安排')
        self.begin.setText('开始今日练习' if today else '手动选题')
        self.days.setValue(state.get('days', 7))
        self.minutes.setValue(state.get('minutes', 30))
        self.role.setCurrentIndex(self.role.findData(state.get('role', 'unknown')))
        self.plan.setHtml(self.plan_html())
        order = list(dict.fromkeys([p['case_id'] for p in v['plan']] + ids)) if v else []
        self.topic.clear()
        for cid in order:
            self.topic.addItem(self.engine.bank[cid]['title'], cid)
        self.count.clear()
        for n in range(1, len(order) + 1):
            self.count.addItem('单题练习' if n == 1 else f'模拟 · {n} 题', n)
        self.practice()
        with QSignalBlocker(self.history):
            self.history.clear()
            for i, record in reversed(list(enumerate(state.get('history', [])))):
                self.history.addItem(f"{record['date']} · {STAGES[record['stage']]} · {STATUS[record['status']]} · {record['title']}", i)
        self.review()
        self.sources()

    def plan_html(self):
        v = self.view
        if not v:
            return ('<h2>你想准备什么岗位？</h2><p>粘贴招聘要求，或先试一个数据分析案例。</p>'
                    '<h3>01　安排当天练习</h3><p>根据方向和时间排出顺序，不把推断当成岗位要求。</p>'
                    '<h3>02　说出思路，核对错句</h3><p>独立回答后再看数据反例、课件与追问。</p>'
                    '<h3>03　隔天换一道题</h3><p>区分首次独答、提示后修正和独立迁移。</p>')
        state = v['state']
        plan = v['plan']
        today = [i for i in plan if i['day'] == 1]
        last = {i['case_id']: i for i in state['history']}
        parts = []
        spent = v['profile']['spent']
        if spent:
            parts.append(f'<p>今日已练约 {spent} 分钟（按每题预算估算，追问不重复计时）。</p>')
        for cid in state['deferred']:
            if cid in v['available']:
                parts.append(f'<p>今日已跳过：{escape(self.engine.bank[cid]["title"])}　<a href="defer:{cid}">重新安排</a></p>')
        if not today:
            if not v['available']:
                parts.append('<h3>先选一个练习方向</h3><p>在右侧选择方向并更新计划，即可查看相关考点。</p>')
            elif not state['history'] and not state['deferred']:
                parts.append('<p>未找到足够明确且有对应题卡的需求。可手动选题做方向诊断，不计作招聘方硬要求。</p>')
            else:
                parts.append('<p>没有待安排的今日任务。请核对方向、预算与到期时间，或手动选题。</p>')
        for index, item in enumerate(today, 1):
            key = item['case_id']
            record = last.get(key)
            hint = '未诊断' if not record else '到期复测' if self.engine.due(state, key) else STATUS[record['status']]
            case = self.engine.bank[key]
            parts.append(f'<p class="entry"><span style="color:#e56839">{index:02}</span>　'
                         f'<a href="case:{key}">{escape(case["title"])}</a>&nbsp;&nbsp;'
                         f'<span class="meta" style="font-weight:400">{item["minutes"]} 分钟 · {hint}'
                         f'&nbsp;&nbsp;<a href="defer:{key}">跳过</a></span></p>'
                         f'<p>{text_html(item["reason"])}</p>')
            match = next((s for s in related(case, self.engine.sources) if s['kind'] == '亲历'), None)
            if match:
                parts.append(f'<p class="meta">同岗问法　<a href="source:{escape(match["id"])}">'
                             f'{escape(match["platform"])} / {escape(match["title"])}</a>　'
                             f'关联：{escape("、".join(match["matches"]))}（非企业原题）</p>')
            parts.append(DIVIDER)
        parts.append('<h3><a name="evidence"></a>岗位证据 · 原文与推断</h3><p>' + text_html(v['profile']['evidence']) + '</p>')
        if len(plan) > len(today):
            parts.append('<h3>后续安排</h3>')
            for item in plan[len(today):]:
                key = item['case_id']
                parts.append(f'<p>第 {item["day"]} 天　<a href="case:{key}">{escape(self.engine.bank[key]["title"])}</a>　{item["minutes"]} 分钟 · {text_html(item["reason"])}</p>')
        parts.append('<h3><a name="record"></a>能力记录 · 点击考点练习</h3>')
        for stage in ('first', 'retry', 'transfer', 'review'):
            attempts = [i for i in state['history'] if i['stage'] == stage and i['case_id'] in v['available']]
            if attempts:
                passed = sum(i['status'] == 'pass' for i in attempts)
                parts.append(f'<span>{STAGES[stage]}通过 {passed}/{len(attempts)}　</span>')
        for key in v['available']:
            item = last.get(key)
            text = '未诊断'
            if item:
                text = STAGES[item['stage']] + ' · ' + STATUS[item['status']]
                if item['due']:
                    text += '　复测 ' + item['due']
            parts.append(f'<p><a href="case:{key}">{escape(self.engine.bank[key]["title"])}</a>　{text}</p>')
        return ''.join(parts)

    def _safe(self, action):
        try:
            action()
        except ValueError as exc:
            feedback(self.notice, str(exc), 'error')

    def run(self, operation, success, *, new_job=False):
        if self.task.busy:
            return
        snapshot = deepcopy(self.view)
        self.stopped = Event()
        api = _Cancellable(self.api, self.stopped) if self.api else None
        def deliver(result):
            def commit():
                if snapshot and not new_job:
                    self.engine._current(snapshot['job_id'])
                self.notice.clear()
                success(result)
            self._safe(commit)
        def failed(code, message):
            if new_job and code == 'NO_KNOWLEDGE_POINTS':
                message = '暂未覆盖此岗位的具体技能，未更改原计划。可在「岗位分析」粘贴完整的技术要求重新核对。'
            feedback(self.notice, message, 'error')
        self.tabs.setEnabled(False)
        self.config.setEnabled(False)
        self.cancel.setVisible(not new_job)
        feedback(self.notice, '正在核对上下文与可用依据…')
        self.task.start(lambda: operation(snapshot, api), deliver, failed, self.unlock)

    def cancel_request(self):
        self.stopped.set()
        self.task.invalidate()
        self.cancel.hide()
        feedback(self.notice, '已取消接收结果，不写入作答；正在等待已发请求结束。')

    def unlock(self):
        self.tabs.setEnabled(True)
        self.config.setEnabled(True)
        self.cancel.hide()

    def sample_job(self):
        self.run(lambda v, a: self.service.analyze_job('数据分析实习 · 自编示例',
                 '分析不同渠道的新客转化，熟悉 SQL 和 Pandas，能解释指标波动。'),
                 lambda job: self.refresh(), new_job=True)

    def apply(self):
        def update():
            view = self.engine.view(self.view['job_id'], role=self.role.currentData(),
                                    days=self.days.value(), minutes=self.minutes.value())
            self.engine.save(view)
            self.view = view
            self.paint_state()
            feedback(self.notice, '计划已更新。手动选择的方向不改变原岗位分析。', 'success')
        self._safe(update)

    def switch_job(self):
        def switch():
            jobs = self.engine.jobs()
            choices = [f'{i+1}　{j["title"]}' for i, j in enumerate(jobs)]
            current = next(i for i, j in enumerate(jobs) if self.view['job_id'] == j['id'])
            selected, ok = QInputDialog.getItem(self, '切换岗位', '恢复此岗位的计划与练习记录', choices, current, False)
            if ok:
                self.service.select_job(jobs[choices.index(selected)]['id'])
                self.refresh()
        self._safe(switch)

    def compare_jobs(self):
        previous = [p for p in self.engine.jobs() if p['id'] != self.view['job_id']]
        if not previous:
            feedback(self.notice, '请先分析第二个岗位，保留两份 JD 后即可对比。')
            return
        titles = [f'{n + 1}　{p["title"]}' for n, p in enumerate(previous)]
        choice, ok = QInputDialog.getItem(self, '岗位对比', '与当前岗位对比', titles, editable=False)
        if ok:
            job = previous[titles.index(choice)]
            profile = planning.profile(job['title'] + '\n' + job['description'])
            detail(self, 'A · 当前岗位　 B · ' + job['title'], planning.compare(self.view['profile'], profile))

    def suggest(self):
        def ok(result):
            self.pick(QUrl('case:' + result['action']))
            feedback(self.notice, result['mode'] + '　' + ' → '.join(result['trace']) + '　建议：' + result['suggestion'])
        self.run(self.engine.recommend, ok)

    def pick(self, url):
        if url.scheme() == 'defer':
            def change():
                self.view = self.engine.defer(deepcopy(self.view), url.path())
                self.paint_state()
                feedback(self.notice, '已重新排程；不改变作答结果和原复测日期。')
            self._safe(change)
            return
        if url.scheme() == 'source':
            self.filter.setCurrentIndex(0)
            self.keyword.setText(url.path())
            self.tabs.setCurrentIndex(4)
            return
        index = self.topic.findData(url.path())
        if url.scheme() == 'case' and index >= 0:
            self.topic.setCurrentIndex(index)
            self.tabs.setCurrentIndex(1)

    def begin_today(self):
        if self.view['plan'] and self.view['plan'][0]['day'] == 1:
            self.topic.setCurrentIndex(self.topic.findData(self.view['plan'][0]['case_id']))
            self.count.setCurrentIndex(0)
            self.start()
        else:
            self.tabs.setCurrentIndex(1)

    def practice(self):
        session = self.view and self.view['state'].get('session')
        enabled = bool(session)
        for w in self.start_button, self.level, self.topic, self.count:
            w.setEnabled(not enabled and self.topic.count() > 0)
        for w in self.finish, self.answer, self.submit:
            w.setEnabled(enabled)
        self.tabs.tabBar().setVisible(not enabled)
        self.setup.setVisible(not enabled)
        self.exam.setVisible(enabled)
        self.choices.setVisible(bool(self.topic.count()))
        self.start_button.setVisible(bool(self.topic.count()))
        self.back_plan.setVisible(not self.topic.count())
        self.draft_note.setText('草稿自动保存在本机' if enabled else '')
        with QSignalBlocker(self.answer):
            self.answer.setPlainText(session.get('draft', '') if session else '')
        if session:
            n, total = session['index'], len(session['queue'])
            item = session['queue'][n]
            self.topic.setCurrentIndex(self.topic.findData(item['case_id']))
            self.level.setCurrentIndex(item['level'])
            self.count.setCurrentIndex(self.count.findData(total))
            mode = '模拟 · 结束后讲评' if total > 1 else '练习 · 提交后讲评'
            self.progress.setText(f'{mode}　｜　{n+1} / {total}　·　{STAGES[item["stage"]]}')
            title = '换一个场景，独立作答' if item['stage'] == 'transfer' else item['title']
            self.prompt.setHtml('<p class="lead">' + escape(title) + '</p><p>' + text_html(item['question']) + '</p>')
            self.answer.setFocus()
        else:
            self.progress.clear()
            self.prompt.clear()
            self.setup_hint.setText('单题提交后即时讲评，模拟面试在整场结束后统一讲评。' if self.topic.count()
                                    else '请先在今日计划选择方向并更新计划，再回来选择考点。')

    def start(self, checked=False, *, retry=None):
        def begin():
            v = deepcopy(self.view)
            self.engine.start(v, self.topic.currentData(), self.level.currentIndex(), self.count.currentData(), retry=retry)
            self.view = v
            self.notice.clear()
            self.tabs.setCurrentIndex(1)
            self.paint_state()
        self._safe(begin)

    def queue_draft(self):
        if self.view and self.view['state'].get('session'):
            self.draft_timer.start()
            self.draft_note.setText(f'{len(self.answer.toPlainText())} / 4000 字')

    def save_draft(self):
        self.draft_timer.stop()
        if self.view and self.view['state'].get('session'):
            value = self.answer.toPlainText()
            if len(value) > 4000:
                feedback(self.notice, '回答超过 4000 字，未保存新草稿。', 'error')
                return
            if self.view['state']['session'].get('draft') != value:
                def write():
                    v = deepcopy(self.view)
                    v['state']['session']['draft'] = value
                    self.engine.save(v)
                    self.view = v
                    self.draft_note.setText('草稿已保存 · ' + str(len(value)) + ' / 4000 字')
                self._safe(write)

    def end(self):
        if QMessageBox.question(self, '结束本场', '保留已提交的回答，放弃草稿并结束本场？已看的复测题不再计作新题。') != QMessageBox.StandardButton.Yes:
            return
        def finish():
            self.draft_timer.stop()
            self.engine.end(deepcopy(self.view))
            self.view = None
            self.refresh()
            self.tabs.setCurrentIndex(2)
        self._safe(finish)

    def send_answer(self):
        text = self.answer.toPlainText()
        self.save_draft()
        def received(result):
            v = deepcopy(self.view)
            self.engine.record(v, result)
            self.view = self.engine.view(v['job_id'])
            self.paint_state()
            if not self.view['state'].get('session'):
                self.tabs.setCurrentIndex(2)
                if result['agent']['fallback']:
                    feedback(self.notice, 'API 不可用，本次使用离线规则；原答与依据已保存。')
        self.run(lambda v, api: self.engine.assess(v, text, api), received)

    def selected(self):
        idx = self.history.currentData()
        if idx is not None and self.view:
            return self.view['state']['history'][idx]

    def review(self):
        item = self.selected()
        case = self.engine.bank.get(item['case_id']) if item and self.engine else None
        available = bool(case and item['case_id'] in self.view['available'])
        due = available and self.engine.due(self.view['state'], item['case_id'])
        self.review_due.setEnabled(bool(due))
        can_retry = bool(available and not due and item.get('agent') and not any(
            i['case_id'] == item['case_id'] for i in self.view['state']['history'][self.history.currentData()+1:]))
        self.retry.setEnabled(can_retry)
        self.review_card.setVisible(bool(item))
        self.no_review.setVisible(not item)
        self.review_due.setVisible(bool(due))
        self.retry.setVisible(can_retry)
        self.open_course.setVisible(bool(case))
        self.history.setToolTip(self.history.currentText())
        self.dispute.setEnabled(bool(item))
        self.open_course.setEnabled(bool(case))
        if not item:
            self.report.clear()
            return
        agent = item.get('agent', {})
        color = '#087963' if item['status'] == 'pass' else '#c84c23'
        due_text = '下次复测：' + escape(item['due']) if item['due'] else '本轮复习已完成'
        lines = [f'<p class="lead"><span style="color:{color}">{STATUS[item["status"]]}</span>'
                 f'<span class="meta">　{STAGES[item["stage"]]}　　 {due_text}</span></p>']
        if not case or item.get('pack', self.engine.version) != self.engine.version:
            lines.insert(0, '<p><b>历史快照：</b>题卡已撤回或内容包有更新。以下按当时的证据展示，未重新判定。</p>')
        sections = [('下一条追问', agent.get('suggestion')), ('原句与依据', item['feedback']),
                    ('预置反例', agent.get('details', {}).get('lab')), ('纠错卡', item.get('lesson')),
                    ('课件核对', agent.get('details', {}).get('course')), ('题目', item['question']),
                    ('你的回答', item['answer']), ('问法线索 · 不是标准答案', agent.get('details', {}).get('sources')),
                    ('个人复核 · 不更改原判', '\n'.join(item.get('appeals', []))),
                    ('决策路径 · ' + agent.get('mode', '未调用'), ' → '.join(agent.get('trace', [])))]
        self.contents.clear()
        for i, (name, text) in enumerate(sections):
            if text:
                if name in ('原句与依据', '题目', '问法线索 · 不是标准答案', '个人复核 · 不更改原判'):
                    lines.append(DIVIDER)
                anchor = f'section{i}'
                self.contents.addAction(name, lambda checked=False, key=anchor: self.report.scrollToAnchor(key))
                lines.append(f'<h3><a name="{anchor}"></a>{escape(name)}</h3>')
                if name == '原句与依据':
                    lines.extend(f'<p>{escape(part)}</p>' for part in text.splitlines())
                else:
                    lines.append(f'<p>{text_html(text)}</p>')
        if case and item.get('reference') and item['reference'] == case['reference']:
            refs = dict.fromkeys([case['reference'], *case.get('references', [])])
            lines.append('<h3>技术依据 · 当前版本</h3>')
            for url in refs:
                ref = escape(url, quote=True)
                lines.append(f'<p><a href="{ref}">{ref}</a></p>')
        lines.append('<p class="source">题包标识 ' + escape(item.get('pack', '未作答')) + ' · 规则判断仅供复核</p>')
        self.report.setHtml(''.join(lines))

    def appeal(self):
        text, ok = QInputDialog.getMultiLineText(self, '复核本题', '写下不同判断、原句或参考依据（不覆盖原判）：')
        if ok and 1 <= len(text.strip()) <= 500:
            def write():
                v = deepcopy(self.view)
                v['state']['history'][self.history.currentData()].setdefault('appeals', []).append(text.strip())
                self.engine.save(v)
                self.view = v
                self.review()
            self._safe(write)
        elif ok:
            feedback(self.notice, '请输入 1～500 字复核意见。', 'error')

    def revise(self):
        item = self.selected()
        self.topic.setCurrentIndex(self.topic.findData(item['case_id']))
        self.level.setCurrentIndex(item['level'])
        self.count.setCurrentIndex(0)
        self.start(retry=item)

    def retest(self):
        self.topic.setCurrentIndex(self.topic.findData(self.selected()['case_id']))
        self.count.setCurrentIndex(0)
        self.start()

    def course(self):
        point = self.engine.bank[self.selected()['case_id']]['point']
        target = {'job_id': self.view['job_id'], 'course_id': point.split('.')[0]}
        if any(p['id'] == point for p in self.service.require_job()['knowledge_points']):
            target['point_id'] = point
        self.go('learning', target)

    def delete_progress(self):
        if QMessageBox.question(self, '删除本岗位的备考练习', '仅删除当前岗位在备考教练中的计划、作答和复核记录，不可撤销。确定删除？',
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            def remove():
                coach_store.clear(self.service, self.view['job_id'])
                self.view = None
                self.refresh()
            self._safe(remove)

    def ask(self):
        text = self.question.toPlainText()
        fn = self.engine.project if self.purpose.currentIndex() else self.engine.ask
        self.run(lambda v, api: fn(v['job_id'], text, api), self.reply.setPlainText)

    def sources(self):
        if self.engine is None:
            return
        key, mode = self.keyword.text().strip().casefold(), self.filter.currentIndex()
        case = self.engine.bank.get(self.topic.currentData())
        source = self.engine.sources if mode != 4 else (related(case, self.engine.sources) if case else [])
        html = []
        for idx, item in enumerate(source):
            if mode == 1 and item['collection'] != 'interviews' or mode == 2 and item['kind'] != '招聘' or mode == 3 and item['kind'] != '技术文档':
                continue
            if key and key not in str(item).casefold():
                continue
            tags = ' · '.join(item.get('matches', item['topics']))
            title = escape(item['title'])
            link = escape(item['url'], quote=True)
            meta = '　'.join((item['platform'], item['date'] or '日期不详', item['id'], '查阅 ' + item['checked']))
            trial = (f'　<a href="job:{escape(item["id"])}">用摘要试练</a>' if item['kind'] == '招聘' else '')
            html.append(f'<p class="meta"><b style="color:#087963">{escape(item["kind"])}</b>　{escape(meta)}</p>'
                        f'<p class="entry"><a href="{link}" style="color:#162e2c">{title} ↗</a></p>'
                        f'<p>{text_html(item["note"])}</p><p class="meta">{escape(tags)}{trial}</p>')
        self.total.setText(f'{len(html)} 条')
        if not html:
            html.append('<h3>没有匹配到来源</h3><p>清空关键词或切换筛选条件，再试一次。</p>')
        if mode == 4 and case:
            html.insert(0, '<h3>' + escape(case['title']) + '</h3><p>以下仅按同方向、共同标签关联，不代表原帖问过本题。</p>')
        self.links.setHtml(DIVIDER.join(html))

    def open_source(self, url):
        if url.scheme() == 'job':
            item = next((s for s in self.engine.sources if s['id'] == url.path() and s['kind'] == '招聘'), None)
            if item and QMessageBox.question(self, '用公开摘要练习', '将根据已核验的中文摘要创建目标岗位。摘要不是招聘原文，可能遗漏条件。原岗位记录仍可切回，是否继续？') == QMessageBox.StandardButton.Yes:
                title = ROLES[item['role']] + ' · 摘要 ' + item['id'] + ' · ' + item['title']
                self.run(lambda v, a: self.service.analyze_job(title[:120], item['note']),
                         lambda job: self.refresh(), new_job=True)
            return
        if url.scheme() in ('http', 'https') and (any(QUrl(i['url']) == url for i in self.engine.sources)
                or any(QUrl(u) == url for c in self.engine.bank.values() for u in [c['reference'], *c.get('references', [])])):
            QDesktopServices.openUrl(url)
