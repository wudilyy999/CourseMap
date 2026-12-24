"""独立运行：python examples/async_demo.py。无需 AI 密钥或数据库。"""
from dataclasses import dataclass
import sys
import time

from PySide6.QtCore import QObject, QThread, Signal, Slot, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QMainWindow,
    QPlainTextEdit, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)


@dataclass(frozen=True)
class ModelRequest:
    task: str
    text: str
    simulate_error: bool = False


class TaskCancelled(Exception):
    pass


def mock_model_call(request, report_progress, is_cancelled, duration=4.0):
    """普通 Python 函数，不接收也不操作任何 GUI 控件。"""
    phases = ["准备输入", "模拟连接模型", "模拟生成内容", "整理结果"]
    for phase in phases:
        report_progress(phase)
        deadline = time.monotonic() + duration / len(phases)
        while time.monotonic() < deadline:
            if is_cancelled():
                raise TaskCancelled()
            # sleep 只出现在工作线程中，用于模拟网络等待。
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
    if request.simulate_error:
        raise RuntimeError("模拟请求失败：模型服务暂时不可用，请稍后重试。")
    if request.task == "岗位分析":
        keywords = [word for word in ("Python", "SQL", "HTTP", "沟通", "数据分析")
                    if word.lower() in request.text.lower()]
        content = (
            "# 岗位分析（模拟）\n\n"
            + "识别的关键词：" + ("、".join(keywords) or "未匹配内置关键词")
            + "\n\n建议学习顺序：基础概念 → 项目实践 → 面试练习。\n\n"
            + "> 这是本地示例结果，没有调用真实大语言模型。"
        )
    else:
        content = ("# 学习讲义（模拟）\n\n## 学习目标\n理解主题、完成练习并解释实现思路。"
                   "\n\n## 学习步骤\n1. 阅读基本概念。\n2. 完成一个小示例。\n3. 总结异常与边界情况。"
                   "\n\n> 这是固定模板，没有调用真实大语言模型。")
    return {"content": content}


class ModelWorker(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(str)
    cancelled = Signal()
    finished = Signal()

    def __init__(self, model_call, request):
        super().__init__()  # 不设置父对象，才能 moveToThread。
        self.model_call = model_call
        self.request = request

    @Slot()
    def run(self):
        try:
            thread = QThread.currentThread()
            result = self.model_call(self.request, self.progress.emit, thread.isInterruptionRequested)
            if thread.isInterruptionRequested():
                raise TaskCancelled()
            if not isinstance(result, dict) or not isinstance(result.get("content"), str):
                raise ValueError("模型接口返回格式错误：需要 {'content': 字符串}。")
            self.succeeded.emit(result)
        except TaskCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc) or "任务失败，请重试。")
        finally:
            # 无论成功、失败还是取消，都触发线程退出和清理。
            self.finished.emit()


class DemoWindow(QMainWindow):
    def __init__(self, model_call=mock_model_call):
        super().__init__()
        self.model_call = model_call
        self.thread = None
        self.worker = None
        self.close_pending = False
        self.started_at = 0.0
        self.setWindowTitle("循图 · QThread 异步任务示例")
        self.resize(860, 760)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(QLabel("岗位分析与讲义生成 · 异步演示"))
        row = QHBoxLayout()
        self.task = QComboBox()
        self.task.addItems(["岗位分析", "学习讲义"])
        self.fail_checkbox = QCheckBox("模拟接口失败")
        row.addWidget(self.task)
        row.addWidget(self.fail_checkbox)
        row.addStretch()
        layout.addLayout(row)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("输入岗位描述，或希望学习的主题……")
        self.input.setPlainText("Python 开发工程师：掌握 Python、SQL 与 HTTP 接口开发。")
        self.input.setMaximumHeight(160)
        layout.addWidget(self.input)
        self.start_button = QPushButton("开始分析")
        self.start_button.clicked.connect(self.start_task)
        layout.addWidget(self.start_button)
        self.status = QLabel("就绪")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.busy = QProgressBar()
        self.busy.hide()
        layout.addWidget(self.busy)
        self.elapsed = QLabel("等待开始")
        layout.addWidget(self.elapsed)
        self.result = QTextBrowser()
        layout.addWidget(self.result, 1)
        self.setStyleSheet("""
            QWidget { font-size: 15px; color: #24344b; }
            QMainWindow, QWidget { background: #f3f6fb; }
            QPlainTextEdit, QTextBrowser, QComboBox {
                background: white; border: 1px solid #d5dfeb; border-radius: 7px; padding: 10px;
            }
            QPushButton { background: #276bc1; color: white; border: none; border-radius: 7px; padding: 12px; }
            QPushButton:disabled { background: #a8bbd2; }
            QProgressBar { border: none; background: #e1eaf6; min-height: 15px; border-radius: 5px; }
            QProgressBar::chunk { background: #75a4dd; }
        """)
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(100)
        self.heartbeat.timeout.connect(self.update_elapsed)
        self.task.currentTextChanged.connect(self.update_button_text)

    @Slot()
    def update_button_text(self):
        self.start_button.setText("开始分析" if self.task.currentText() == "岗位分析" else "生成讲义")

    @Slot()
    def start_task(self):
        # 除了禁用按钮，再用状态判断阻止程序化重复调用。
        if self.thread is not None:
            return
        text = self.input.toPlainText().strip()
        if not text:
            self.status.setText("请先输入岗位描述或学习主题。")
            return
        # 在主线程读取控件，构造任务快照；工作线程不访问控件。
        request = ModelRequest(self.task.currentText(), text, self.fail_checkbox.isChecked())
        self.result.clear()
        self.set_busy(True)
        self.status.setText("正在处理，请稍候……")
        self.started_at = time.monotonic()
        self.heartbeat.start()

        # 保留引用，防止局部变量回收后线程对象被提前销毁。
        self.thread = QThread(self)
        self.worker = ModelWorker(self.model_call, request)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.on_progress)
        self.worker.succeeded.connect(self.on_success)
        self.worker.failed.connect(self.on_error)
        self.worker.cancelled.connect(self.on_cancelled)
        # quit 是线程安全方法，直接请求退出，避免依赖 GUI 事件循环转发退出请求。
        self.worker.finished.connect(self.thread.quit, Qt.ConnectionType.DirectConnection)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.on_thread_finished)
        self.thread.start()

    def set_busy(self, busy):
        self.start_button.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.task.setEnabled(not busy)
        self.fail_checkbox.setEnabled(not busy)
        self.busy.setVisible(busy)
        # 不知道真实完成比例时使用不定进度，避免虚构百分比。
        self.busy.setRange(0, 0 if busy else 100)

    @Slot(str)
    def on_progress(self, text):
        if not self.close_pending:
            self.status.setText(f"正在处理：{text}……")

    @Slot(object)
    def on_success(self, result):
        self.result.setMarkdown(result["content"])
        self.status.setText("处理成功。")

    @Slot(str)
    def on_error(self, message):
        self.status.setText(f"处理失败：{message}")

    @Slot()
    def on_cancelled(self):
        self.status.setText("任务已取消。")

    @Slot()
    def update_elapsed(self):
        elapsed = time.monotonic() - self.started_at
        self.elapsed.setText(f"已等待 {elapsed:.1f} 秒 · 此计时由主线程更新，界面仍可响应")

    @Slot()
    def on_thread_finished(self):
        # finished 发出后，原生线程还可能在执行清理；零超时检查不会阻塞 GUI。
        if not self.thread.wait(0):
            QTimer.singleShot(10, self.on_thread_finished)
            return
        # 按线程真正结束的时机统一恢复，失败路径也不会漏掉按钮状态。
        self.heartbeat.stop()
        self.thread.deleteLater()
        self.worker = None
        self.thread = None
        self.set_busy(False)
        if self.close_pending:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.thread is not None:
            # 不强杀线程，也不在主线程 wait() 阻塞界面。
            self.close_pending = True
            self.thread.requestInterruption()
            self.status.setText("正在等待后台任务退出，随后关闭窗口……")
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = DemoWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
