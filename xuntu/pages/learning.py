from PySide6.QtCore import Qt, QSignalBlocker, QSize
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
    QProgressBar, QSplitter, QTabWidget, QVBoxLayout, QWidget, QStyle, QStyledItemDelegate,
)

from ..icons import glyph
from ..tasks import AsyncTask
from ..widgets import Page, button, card, label, feedback, EmptyState
from ._reading import Reader, text_html
from .pdf_reader import PdfReader


class CourseRow(QStyledItemDelegate):
    """保留原始课程文本供搜索，按目录实际宽度分别排版标题和学习状态。"""
    def sizeHint(self, option, index):
        return QSize(0, 68)

    def paint(self, painter, option, index):
        painter.save()
        rect = option.rect.adjusted(0, 2, -2, -2)
        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e3f3ee" if selected else "#f5f8f7"))
            painter.drawRoundedRect(rect, 9, 9)
        title, _, meta = index.data().partition("\n")
        font = option.font
        for line, text in enumerate((title, meta)):
            font.setPixelSize(12 if line else 14)
            font.setBold(not line)
            painter.setFont(font)
            painter.setPen(QColor("#087963" if selected else "#647873" if line else "#162e2c"))
            bounds = rect.adjusted(11, 9 + 23 * line, -9, 0)
            bounds.setHeight(22)
            painter.drawText(bounds, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, bounds.width()))
        painter.restore()


class LearningPage(Page):
    def __init__(self, service):
        super().__init__(service, "课程学习", "")
        self.body.setSpacing(10)
        self.target = self.body.itemAt(1).widget()
        self.task = AsyncTask(self)
        self.task.settled.connect(self.update_controls)
        self.context = self.selected = self.review_context = None
        self.points = {}
        self.completed = False
        self.turns = None

        review = QHBoxLayout()
        self.review_banner = label("", "feedback")
        self.back_button = button("返回记录", self.go_back)
        self.back_button.setObjectName("textButton")
        self.back_button.hide()
        review.addWidget(self.review_banner, 1)
        review.addWidget(self.back_button)
        self.body.addLayout(review)
        self.point_bar = QWidget()
        point_row = QHBoxLayout(self.point_bar)
        point_row.setContentsMargins(0, 0, 0, 0)
        self.point_selector = QComboBox()
        self.point_selector.setAccessibleName("岗位知识点")
        self.point_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.point_selector.setMinimumWidth(160)
        self.point_selector.setMaximumWidth(220)
        self.keywords = QLineEdit()
        self.keywords.setPlaceholderText('输入关键词，回车检索课件')
        self.keywords.setMaxLength(1000)
        self.keywords.setClearButtonEnabled(True)
        self.keywords.setAccessibleName('课件检索关键词')
        self.keywords.returnPressed.connect(self.retrieve_materials)
        self.keywords.textChanged.connect(self.update_controls)
        self.retrieve = button("检索资料", self.retrieve_materials)
        self.retrieve.setIcon(glyph("search"))
        point_row.addWidget(self.keywords, 1)
        point_row.addWidget(self.point_selector)
        self.scope = QComboBox()
        for title, key in (('当前知识点', 'point'), ('当前课程', 'course'), ('全部课程', 'all')):
            self.scope.addItem(title, key)
        self.scope.setCurrentIndex(2)
        self.scope.setToolTip('检索与问答使用所选范围；无结果时可以手动扩大范围。')
        point_row.addWidget(self.scope)
        point_row.addWidget(self.retrieve)

        self.split = QSplitter()
        self.split.setHandleWidth(16)
        left, box = card()
        box.setContentsMargins(14, 16, 14, 14)
        box.setSpacing(9)
        left.setMinimumWidth(220)
        left.setMaximumWidth(328)
        heading = QHBoxLayout()
        heading.addWidget(label("课程目录", "sectionTitle"), 1)
        self.course_count = label("", "smallMuted", False)
        heading.addWidget(self.course_count)
        box.addLayout(heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索课程或标签")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(glyph("search", "#647873"), QLineEdit.ActionPosition.LeadingPosition)
        box.addWidget(self.search)
        self.courses = QListWidget()
        self.courses.setMinimumWidth(166)
        self.courses.setItemDelegate(CourseRow(self.courses))
        self.courses.setMouseTracking(True)
        self.courses.setUniformItemSizes(True)
        self.courses.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.courses, 1)
        self.course_empty = label("没有匹配的课程，请换个关键词。", "muted")
        self.course_empty.hide()
        box.addWidget(self.course_empty)
        self.view_job = button("查看岗位分析", lambda: self.go("job"))
        self.view_job.setObjectName("textButton")
        box.addWidget(self.view_job)

        right, box = card()
        box.setContentsMargins(16, 16, 16, 14)
        box.setSpacing(9)
        right.setMinimumWidth(402)
        box.addWidget(self.point_bar)
        self.course_title = label("选择一门课程", "sectionTitle")
        box.addWidget(self.course_title)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("readingTabs")
        self.tabs.setMinimumHeight(186)
        self.content = PdfReader()
        pdf_tab = QWidget()
        pdf_layout = QVBoxLayout(pdf_tab)
        pdf_layout.setContentsMargins(0, 0, 0, 0)
        self.document_selector = QComboBox()
        self.document_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.document_selector.setMinimumContentsLength(10)
        self.document_selector.setAccessibleName('PDF 课件选择')
        self.document_selector.currentIndexChanged.connect(self.open_pdf)
        pdf_layout.addWidget(self.document_selector)
        pdf_layout.addWidget(self.content, 1)
        self.lecture, self.materials_browser = Reader(), Reader()
        self.originals = {}
        self.materials_browser.anchorClicked.connect(self.preview_original)
        self.tabs.addTab(pdf_tab, "PDF 原页")
        self.tabs.addTab(self.lecture, "学习讲义")
        self.tabs.addTab(self.materials_browser, "检索资料")
        qa = QWidget()
        chat = QVBoxLayout(qa)
        chat.setContentsMargins(0, 0, 0, 0)
        self.qa_browser = Reader()
        chat.addWidget(self.qa_browser, 1)
        composer = QHBoxLayout()
        self.question = QPlainTextEdit()
        self.question.setPlaceholderText("针对当前知识点提问，或继续追问…")
        self.question.setFixedHeight(68)
        self.question.setTabChangesFocus(True)
        self.ask_button = button("发送提问", self.ask_question, True)
        self.send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.question)
        self.send_shortcut.activated.connect(self.ask_question)
        self.ask_button.setToolTip(self.send_shortcut.key().toString(QKeySequence.SequenceFormat.NativeText) + " 发送")
        composer.addWidget(self.question, 1)
        composer.addWidget(self.ask_button)
        chat.addLayout(composer)
        self.qa_index = self.tabs.addTab(qa, "课件问答")
        box.addWidget(self.tabs, 1)
        self.empty_state = EmptyState("选择一门课程", "从左侧目录开始阅读，或按知识点查找课程。")
        self.no_job = EmptyState("先确定目标岗位", "分析岗位后，即可学习课程并保存进度。",
                                 "去分析岗位", lambda: self.go("job"))
        box.addWidget(self.no_job, 1)
        box.addWidget(self.empty_state, 1)
        self.loading = QProgressBar()
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.hide()
        box.addWidget(self.loading)
        self.feedback = label("", "feedback")
        box.addWidget(self.feedback)
        self.actions = QHBoxLayout()
        self.generate = button("生成讲义", self.generate_lecture)
        self.complete = button("标记已完成", self.complete_course, True)
        self.practice = button("面试练习", lambda: self.go("interview", {"new": True}))
        self.practice.setObjectName("textButton")
        self.actions.addWidget(self.practice)
        self.actions.addWidget(button('核验与成长', lambda: self.go('progress', {'audit': True})))
        self.actions.addStretch()
        self.actions.addWidget(self.generate)
        self.actions.addWidget(self.complete)
        box.addLayout(self.actions)
        self.split.addWidget(left)
        self.split.addWidget(right)
        self.split.setChildrenCollapsible(False)
        self.split.setSizes([268, 706])
        self.body.addWidget(self.split, 1)
        self.search.textChanged.connect(self.filter_courses)
        self.courses.currentItemChanged.connect(self.select_course)
        self.point_selector.currentIndexChanged.connect(self.point_changed)
        self.tabs.currentChanged.connect(self.load_questions)
        self.tabs.currentChanged.connect(self.update_controls)

    def reset_session(self):
        self.originals.clear()
        self.task.invalidate()
        self.loading.hide()
        self.context = None
        self.points.clear()
        self.search.clear()
        self.keywords.clear()
        with QSignalBlocker(self.courses), QSignalBlocker(self.point_selector):
            self.courses.clear()
            self.point_selector.clear()
        self.clear_reader()
        self.target.clear()
        self.feedback.clear()
        self.course_count.clear()

    def clear_reader(self):
        self.selected = self.review_context = self.turns = None
        self.completed = False
        self.review_banner.clear()
        self.feedback.clear()
        self.back_button.hide()
        self.question.clear()
        self.content.clear()
        with QSignalBlocker(self.document_selector):
            self.document_selector.clear()
        for browser in (self.lecture, self.materials_browser, self.qa_browser):
            browser.clear()
        self.tabs.setCurrentIndex(0)
        self.tabs.hide()
        self.course_title.hide()
        has_job = bool(self.context and self.context[1])
        self.no_job.setVisible(not has_job)
        self.empty_state.setVisible(has_job)
        self.point_bar.show()
        self.view_job.setVisible(has_job)
        self.course_title.setText("选择一门课程")
        self.update_controls()

    def refresh(self, payload=None):
        target = payload if isinstance(payload, dict) else {}
        job = self.service.job or {}
        context = (self.service.current_user, job.get("id"))
        same = context == self.context
        if self.task.busy and same and not target:
            return  # 从其他页面返回时，不丢弃仍在执行的问答。
        previous = self.selected if same else None
        selected = target.get("course_id", previous)
        point_id = target.get("knowledge_point_id") or target.get("point_id")
        if not point_id and same and selected == previous:
            point_id = self.point_selector.currentData()
        tab = self.tabs.currentIndex() if same and not target else 0
        draft = self.question.toPlainText() if same and not target else ""
        if not same or target:
            self.search.clear()
        self.task.invalidate()
        self.loading.hide()
        self.context = context
        self.points = {p["id"]: p for p in job.get("knowledge_points", [])}
        self.target.setText(f"目标岗位 · {job['title']}" if job else "浏览课程目录，按目标岗位匹配学习内容。")
        with QSignalBlocker(self.point_selector):
            self.point_selector.clear()
            self.point_selector.setPlaceholderText("可选：岗位知识点" if self.points else "暂无岗位知识点")
            for p in self.points.values():
                self.point_selector.addItem(p["title"], p["id"])
            self.point_selector.setCurrentIndex(self.point_selector.findData(point_id) if point_id else -1)
        self.clear_reader()
        documents = self.service.imported_documents()
        counts = {}
        for document in documents:
            cid = document['course_id']
            counts[cid] = counts.get(cid, 0) + 1
        available = [{**c, 'source_count': counts[c['id']]} for c in self.service.list_courses() if c['id'] in counts]
        records = {r["course_id"]: r for r in self.service.own_learning() if r["job_id"] == context[1]}
        recommended = set(job.get("course_ids", []))
        self.course_count.setText(f"{len(available)} 门")
        # 建目录不触发阅读，只有明确选择的课程才写入学习记录。
        with QSignalBlocker(self.courses):
            self.courses.clear()
            for course in available:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, course)
                item.setToolTip(course["title"] + "\n" + course.get("summary", ""))
                status = records.get(course["id"], {}).get("status", "未开始")
                self.set_item_text(item, status, course["id"] in recommended)
                self.courses.addItem(item)
        self.filter_courses()
        if target.get("job_id") and target["job_id"] != context[1]:
            feedback(self.review_banner, "记录与当前岗位不同。请返回历史记录查看原始内容。", "error")
            return
        if point_id and point_id not in self.points:
            feedback(self.review_banner, "岗位知识点已更新，请重新选择。", "error")
            return
        if point_id and not target.get("course_id") and (target or not selected):
            selected = self.match_course(point_id)
        if selected:
            item = self.find_course(selected)
            if item is None:
                feedback(self.feedback, "课程已下架，请在历史记录中查看学习时的内容。", "error")
                return
            if point_id and selected not in self.points[point_id]["course_ids"]:
                feedback(self.feedback, "该课程已不属于指定知识点，请重新选择。", "error")
                return
            self.open_item(item, point_id, self.qa_index if target.get("tab") == "qa" else tab)
            if self.selected and draft:
                self.question.setPlainText(draft)
        elif point_id:
            feedback(self.feedback, "该知识点没有已发布的课程，可以先检索资料。")
        elif not available:
            feedback(self.feedback, "暂无已导入的 PDF 课件，请联系管理员导入真实资料。")
        if target.get("interview_id") or target.get("from_history") or target.get("review_title"):
            self.review_context = target
            source = "历史记录" if target.get("from_history") else "面试复习"
            title = target.get("review_title") or self.point_selector.currentText() or self.course_title.text()
            feedback(self.review_banner, f"{source}：{title}")
            self.back_button.setText("返回历史记录" if target.get("from_history") else "返回面试评价")
            self.back_button.show()

    def go_back(self):
        target = self.review_context or {}
        if target.get("from_history"):
            self.go("history", {"tab": target["from_history"]})
        else:
            self.go("interview", {"report_id": target.get("interview_id")})

    def find_course(self, course_id):
        for row in range(self.courses.count()):
            item = self.courses.item(row)
            if item.data(Qt.ItemDataRole.UserRole)["id"] == course_id:
                return item
        return None

    def match_course(self, point_id):
        candidates = self.points[point_id]["course_ids"]
        if self.selected in candidates:
            return self.selected
        return next((cid for cid in candidates if self.find_course(cid)), None)

    def point_changed(self):
        point_id = self.point_selector.currentData()
        if point_id not in self.points:
            return
        self.search.clear()
        item = self.find_course(self.match_course(point_id))
        if item is None:
            with QSignalBlocker(self.courses):
                self.courses.setCurrentRow(-1)
            self.clear_reader()
            feedback(self.feedback, "该知识点没有已发布的课程，可以先检索资料。")
            return
        # 多个知识点可能指向同一行。不能依赖 currentItemChanged 重新加载上下文。
        self.open_item(item, point_id, self.tabs.currentIndex() if self.selected else 0)

    def filter_courses(self):
        query = self.search.text().strip().casefold()
        visible = 0
        for index in range(self.courses.count()):
            item = self.courses.item(index)
            item.setHidden(query not in item.text().casefold())
            visible += not item.isHidden()
        self.course_empty.setVisible(visible == 0)
        self.course_count.setText(f"{visible} 门")

    def select_course(self, item, previous=None):
        if item is None:
            return
        course_id = item.data(Qt.ItemDataRole.UserRole)["id"]
        matches = [pid for pid, p in self.points.items() if course_id in p["course_ids"]]
        point_id = self.point_selector.currentData()
        if point_id not in matches:
            point_id = matches[0] if matches else None
        self.open_item(item, point_id)

    @staticmethod
    def set_item_text(item, status, recommended):
        course = item.data(Qt.ItemDataRole.UserRole)
        suffix = " · 推荐" if recommended else ""
        provenance = f" · PDF {course.get('source_count', 0)} 份"
        item.setText(f"{course['title']}\n{status}{suffix}{provenance}")

    def open_item(self, item, point_id, tab=0):
        self.clear_reader()
        course = item.data(Qt.ItemDataRole.UserRole)
        with QSignalBlocker(self.courses), QSignalBlocker(self.point_selector):
            self.courses.setCurrentItem(item)
            self.point_selector.setCurrentIndex(self.point_selector.findData(point_id) if point_id else -1)
        self.courses.scrollToItem(item)
        try:
            job = self.service.job
            if not job or job["id"] != self.context[1]:
                raise ValueError("请返回岗位分析，确认当前目标岗位。")
            record = self.service.open_course(course["id"], point_id)
            size = self.service.user["font_size"]
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            self.update_controls()
            return
        self.selected = course["id"]
        self.completed = record["status"] == "已完成"
        self.set_item_text(item, record["status"], self.selected in job["course_ids"])
        self.course_title.setText(course["title"])
        self.empty_state.hide()
        self.tabs.show()
        for browser in (self.lecture, self.materials_browser, self.qa_browser):
            browser.set_size(size)
        self.course_title.show()
        evidence = next((e for e in self.points.get(point_id, {}).get('course_evidence', [])
                         if e['course_id'] == self.selected), None)
        with QSignalBlocker(self.document_selector):
            for document in self.service.imported_documents(self.selected):
                self.document_selector.addItem(document['file_name'], document['id'])
            if evidence:
                self.document_selector.setCurrentIndex(self.document_selector.findText(evidence['file_name']))
        self.open_pdf()
        if evidence and self.content.document is not None:
            self.content.page.setValue(evidence['page_number'])
        self.lecture.show_markdown(record["lecture"] or "点击下方的“生成讲义”，根据当前知识点整理课件。")
        self.materials_browser.setPlainText("点击上方的“检索资料”，查看课件原文和出处。")
        if not point_id:
            feedback(self.feedback, "可逐页阅读 PDF，或输入关键词检索真实课件。")
        self.update_controls()
        self.tabs.setCurrentIndex(tab if point_id else 0)
        self.changed.emit()

    def open_pdf(self, index=None):
        document_id = self.document_selector.currentData()
        if not document_id:
            self.content.clear()
            return
        try:
            self.content.load_pdf(self.service.imported_pdf(document_id))
        except (OSError, RuntimeError, ValueError) as exc:
            self.content.clear()
            feedback(self.feedback, f'无法打开 PDF：{exc}', 'error')

    def update_controls(self):
        ready = not self.task.busy
        point = self.point_selector.currentData()
        matched = self.selected is not None and point in self.points
        self.courses.setEnabled(ready and bool(self.context and self.context[1]))
        self.generate.setVisible(matched and self.tabs.currentIndex() != self.qa_index)
        self.practice.setVisible(bool(self.selected and self.points and self.completed))
        self.complete.setVisible(bool(self.selected) and self.tabs.currentIndex() != self.qa_index)
        self.search.setEnabled(ready)
        self.point_selector.setEnabled(ready and bool(self.points))
        self.keywords.setEnabled(ready)
        self.retrieve.setEnabled(ready and bool(self.keywords.text().strip() or point))
        self.generate.setEnabled(ready and matched)
        self.complete.setEnabled(ready and bool(self.selected) and not self.completed)
        self.complete.setText("已完成" if self.completed else "标记已完成")
        self.question.setReadOnly(not ready or not matched)
        self.ask_button.setEnabled(ready and matched)
        for index in (1, 2, self.qa_index):
            self.tabs.setTabVisible(index, matched or index == 2)
        self.tabs.setTabEnabled(self.qa_index, matched)
        self.tabs.setTabEnabled(0, bool(self.selected))
        self.tabs.setTabEnabled(1, bool(self.selected))

    def start_request(self, function, success, message):
        if self.task.busy:
            return
        self.task.start(function, success,
                        lambda code, text: feedback(self.feedback, f"{text} [{code}]", "error"), self.loading.hide)
        self.loading.show()
        self.update_controls()
        feedback(self.feedback, message)

    def retrieve_materials(self):
        if self.task.busy:
            return
        point_id = self.point_selector.currentData()
        query = self.keywords.text().strip() or (self.point_selector.currentText() if point_id else '')
        if not query:
            feedback(self.feedback, '请输入搜索关键词。', 'error')
            return
        scope, course_id = self.scope.currentData(), self.selected
        if scope == 'point' and not point_id:
            feedback(self.feedback, '请先选择知识点，或将检索范围切换为全部课程。', 'error')
            return
        self.start_request(lambda: self.service.search_knowledge(query, scope=scope, course_id=course_id,
                           point_id=point_id, imported_only=True), self.materials_ready,
                           '正在检索真实课件原页…')

    def materials_ready(self, result):
        self.empty_state.hide()
        self.tabs.show()
        self.tabs.setCurrentIndex(2)
        if not self.selected:
            self.course_title.setText(result.get('query', '课件检索'))
            self.course_title.show()
        self.originals.clear()
        materials = result["materials"]
        if not materials:
            self.materials_browser.setPlainText("暂无相关资料。请尝试其他知识点，或联系管理员补充课件。")
            feedback(self.feedback, "检索已完成，但没有匹配资料。")
            return
        sections = [f"<p class='source'>检索范围：{text_html(result.get('scope', 'point'))} · 来源编号和页码由本地管理</p>"]
        for i, material in enumerate(materials, 1):
            score = material.get("similarity")
            match = f"　匹配度：{score:.3f}" if isinstance(score, (int, float)) else ""
            link = ''
            if material.get('file_name', '').lower().endswith('.pdf'):
                uri = f'coursemap:page-{i}'
                self.originals[uri] = material
                link = f'　<a href="{uri}">查看 PDF 第 {material["page_number"]} 页</a>'
            sections.append(f"<h2>{i}. {text_html(material['title'])}</h2>"
                            f"<p class='source'>来源：{text_html(material['source'])}{match}{link}</p>"
                            f"<p>{text_html(material['content'])}</p>")
            for chunk in material.get('chunks', []):
                sections.append(f"<p class='source'>片段 {text_html(chunk['id'])} · 原文偏移 {chunk['start']}–{chunk['end']}"
                                f" · SHA-256 {chunk['sha256'][:12]}</p><blockquote>{text_html(chunk['content'])}</blockquote>")
        self.materials_browser.setHtml("<hr>".join(sections))
        feedback(self.feedback, f"已找到 {len(materials)} 份资料。", "success")

    def preview_original(self, url):
        material = self.originals.get(url.toString())
        if not material:
            feedback(self.feedback, '请重新检索后打开原页。', 'error')
            return
        documents = self.service.imported_documents(material['course_id'])
        document = next((d for d in documents if d['file_name'] == material['file_name']), None)
        item = self.find_course(material['course_id'])
        if not document or item is None:
            feedback(self.feedback, '课件已下架，请重新检索。', 'error')
            return
        if self.selected != material['course_id']:
            self.open_item(item, None)
        if self.selected != material['course_id']:
            return
        index = self.document_selector.findData(document['id'])
        self.document_selector.setCurrentIndex(index)
        self.tabs.setCurrentIndex(0)
        self.content.page.setValue(material['page_number'])

    def generate_lecture(self):
        course_id, point_id = self.selected, self.point_selector.currentData()
        if course_id and point_id:
            self.start_request(lambda: self.service.generate_lecture(course_id, point_id), self.lecture_ready,
                               "正在检索资料并生成学习讲义…")

    def lecture_ready(self, markdown):
        self.lecture.show_markdown(markdown)
        self.tabs.setCurrentIndex(1)
        self.feedback.clear()

    def load_questions(self, index):
        if index != self.qa_index or not self.selected or self.turns is not None:
            return
        course_id, point_id = self.selected, self.point_selector.currentData()
        if point_id:
            self.start_request(lambda: self.service.qa_history(course_id, point_id), self.questions_ready, "正在读取问答记录…")

    def questions_ready(self, turns):
        self.turns = turns
        self.qa_browser.show_turns(turns)
        self.qa_browser.moveCursor(QTextCursor.MoveOperation.End)
        self.feedback.clear()

    def ask_question(self):
        course_id, point_id = self.selected, self.point_selector.currentData()
        if self.task.busy or not course_id or not point_id:
            return
        question = self.question.toPlainText().strip()
        if not question:
            feedback(self.feedback, "请先输入要问的内容。", "error")
            self.question.setFocus()
            return

        def ask():
            answer = self.service.ask_question(course_id, point_id, question, scope=scope)
            return answer

        def answered(answer):
            self.question.clear()
            self.turns = [*(self.turns or []), {"question": question, "answer": answer}]
            self.tabs.setCurrentIndex(self.qa_index)
            self.qa_browser.show_turns(self.turns)
            self.qa_browser.moveCursor(QTextCursor.MoveOperation.End)
            self.feedback.clear()
            self.question.setFocus()

        scope = self.scope.currentData()
        self.start_request(ask, answered, f'正在根据课件查找答案 · 范围：{self.scope.currentText()}…')

    def complete_course(self):
        if not self.selected or self.task.busy:
            return
        try:
            job = self.service.job
            if not job or job["id"] != self.context[1]:
                raise ValueError("目标岗位已变更，请重新打开课程。")
            self.service.complete_course(self.selected)
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        self.completed = True
        self.set_item_text(self.courses.currentItem(), "已完成", self.selected in job["course_ids"])
        self.update_controls()
        feedback(self.feedback, "课程已标记完成，学习进度已更新。", "success")
        self.changed.emit()
