"""课件高度接近滚动阈值时，阅读器不能在两种宽度之间反复重绘。"""
import pymupdf
from PySide6.QtWidgets import QApplication

from xuntu.pages.pdf_reader import PdfReader


def test_reader_stable_at_scrollbar_threshold():
    app = QApplication.instance() or QApplication([])
    reader = PdfReader()
    reader.scroll.setStyleSheet('QScrollBar:vertical {width: 9px;}')
    with pymupdf.open() as pdf:
        pdf.new_page(width=900, height=677)
        pdf.new_page(width=600, height=900)
        data = pdf.tobytes()

    def settle(height):
        reader.resize(690, height)
        for _ in range(15):
            app.processEvents()
        states = set()
        for _ in range(30):
            app.processEvents()
            states.add((reader.scroll.viewport().width(), reader.canvas.pixmap().cacheKey(),
                        reader.scroll.verticalScrollBar().maximum()))
        assert len(states) == 1
        assert reader.canvas.pixmap().width() <= reader.scroll.viewport().width()

    try:
        reader.show()
        reader.load_pdf(data)
        settle(490)
        assert reader.scroll.verticalScrollBar().maximum() > 0
        for height in (510, 507, 511, 520):
            settle(height)
        reader.next.click()
        settle(510)
        assert reader.scroll.verticalScrollBar().maximum() > 0
        reader.fit.click()
        settle(510)
        assert reader.scroll.verticalScrollBar().maximum() == 0
        reader.previous.click()
        settle(510)
        assert reader.page.value() == 1
        reader.load_text({1: '幻灯片一', 2: '幻灯片二'}, 1, 2, slides=True)
        reader.next.click()
        app.processEvents()
        assert reader.canvas.text() == '幻灯片二'
    finally:
        reader.clear()
        reader.close()
