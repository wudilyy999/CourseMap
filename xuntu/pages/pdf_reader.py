"""逐页渲染数据库中的 PDF 原件，不依赖外部阅读器。"""
import pymupdf
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QSpinBox

from ..widgets import button


class PdfReader(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.document = None
        self.image = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.previous = button('上一页', lambda: self.page.setValue(self.page.value() - 1))
        self.next = button('下一页', lambda: self.page.setValue(self.page.value() + 1))
        self.page = QSpinBox()
        self.page.setAccessibleName('PDF 页码')
        self.page.setPrefix('第 ')
        self.page.setSuffix(' 页')
        self.total = QLabel('/ 0 页')
        row.addWidget(self.previous)
        row.addWidget(self.page)
        row.addWidget(self.total)
        row.addWidget(self.next)
        row.addStretch()
        layout.addLayout(row)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.canvas = QLabel('请选择 PDF 课件')
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.scroll.setWidget(self.canvas)
        layout.addWidget(self.scroll, 1)
        self.page.valueChanged.connect(self.render_page)
        self.clear()

    def clear(self):
        if self.document is not None:
            self.document.close()
        self.document = self.image = None
        self.canvas.clear()
        self.canvas.setText('请选择 PDF 课件')
        self.page.setEnabled(False)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.total.setText('/ 0 页')

    def load_pdf(self, data, page=1):
        self.clear()
        document = pymupdf.open(stream=data, filetype='pdf')
        if document.needs_pass or not document.page_count:
            document.close()
            raise ValueError('PDF 已加密或没有可阅读页面。')
        self.document = document
        self.page.blockSignals(True)
        self.page.setRange(1, document.page_count)
        self.page.setValue(max(1, min(page, document.page_count)))
        self.page.blockSignals(False)
        self.page.setEnabled(True)
        self.total.setText(f'/ {document.page_count} 页')
        self.render_page()

    def render_page(self):
        if self.document is None:
            return
        try:
            page = self.document[self.page.value() - 1]
            zoom = 1800 / max(page.rect.width, page.rect.height)
            pixels = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
            self.image = QImage(pixels.samples, pixels.width, pixels.height, pixels.stride,
                                QImage.Format.Format_RGB888).copy()
            self.fit_page()
            self.scroll.verticalScrollBar().setValue(0)
        except (RuntimeError, ValueError, IndexError):
            self.image = None
            self.canvas.clear()
            self.canvas.setText('该页无法渲染，请尝试其他页。')
        self.previous.setEnabled(self.page.value() > 1)
        self.next.setEnabled(self.page.value() < self.document.page_count)

    def fit_page(self):
        if self.image is not None:
            width = max(100, self.scroll.viewport().width() - 18)
            self.canvas.setPixmap(QPixmap.fromImage(self.image).scaledToWidth(
                width, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self.fit_page)
