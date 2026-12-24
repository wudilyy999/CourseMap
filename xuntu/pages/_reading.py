"""课件、问答与面试记录共用的只读排版。"""
from html import escape
import re

from PySide6.QtGui import QColor, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat, QTextOption
from PySide6.QtWidgets import QTextBrowser


def text_html(text):
    return escape(text).replace("\n", "<br>")


class Reader(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultStyleSheet("""
            a { color: #087963; }
            h2 { color: #162e2c; font-size: 125%; margin: 16px 0 8px; }
            h3 { color: #087963; font-size: 100%; margin: 18px 0 6px; }
            p { line-height: 145%; margin: 5px 0 10px; }
            .source { color: #647873; font-size: 90%; }
        """)

    def loadResource(self, resource_type, url):
        # 课件、回答中可能有图片链接；只展示文本，不访问本地文件或网络。
        return None

    def set_size(self, pixels):
        self.setStyleSheet(f"QTextBrowser {{ font-size: {pixels}px; }}")
        self.ensurePolished()
        self.document().setDefaultFont(self.font())

    def show_markdown(self, text):
        features = QTextDocument.MarkdownFeature
        self.document().setMarkdown(text, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
        # Qt 的 Markdown 导入器不使用 HTML 样式表。只调整文本块格式，
        # 保留原有的列表、代码、链接和可复制的原文。
        doc = self.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        block = doc.begin()
        while block.isValid():
            fmt = block.blockFormat()
            level = fmt.headingLevel()
            cursor.setPosition(block.position())
            fmt.setTopMargin(13 if level and block.position() else 1)
            fmt.setBottomMargin(5 if level else 2)
            fmt.setLineHeight(122 if level else 121, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            cursor.setBlockFormat(fmt)
            if level:
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                title = QTextCharFormat()
                title.setProperty(QTextFormat.Property.FontSizeAdjustment, 2 if level == 1 else 1)
                title.setForeground(QColor('#162e2c' if level == 1 else '#087963'))
                cursor.mergeCharFormat(title)
            block = block.next()
        cursor.endEditBlock()
        self.moveCursor(QTextCursor.MoveOperation.Start)

    @staticmethod
    def _quoted_answer(text):
        # PDF 图例轴标不应拆成孤立段落。只在阅读视图排版，原始引文和导出不变。
        parts = []
        for block in text.strip().split('\n\n'):
            if block.startswith('> '):
                block = block[2:]
                block = re.sub(r'(?m)^([xy](?: = [0-9]+)?) +\n(?=[xy](?: = [0-9]+)? +\n)', r'\1  ·  ', block)
                parts.append(f"<p>{text_html(block)}</p>")
            elif block.startswith(('来源：', '依据：')):
                parts.append(f"<p class='source'>{text_html(block)}</p>")
            elif block.startswith('### '):
                parts.append(f'<h3>{text_html(block[4:])}</h3>')
            else:
                parts.append(f'<p>{text_html(block)}</p>')
        return ''.join(parts)

    def show_turns(self, turns, *, interview=False):
        if not turns:
            self.setPlainText("本场没有已提交的回答。" if interview else "还没有问答记录。可以针对上方知识点提问，也可以继续追问。")
            return
        parts = []
        for index, turn in enumerate(turns, 1):
            heading = f"第 {index} 题" if interview else f"第 {index} 轮提问"
            answer = f"<p>{text_html(turn['answer'])}</p>" if interview else self._quoted_answer(turn['answer'])
            parts.append(f"<h3>{heading}</h3><p><b>{text_html(turn['question'])}</b></p>{answer}")
        self.setHtml("<hr>".join(parts))

    def show_interview(self, record):
        self.show_turns([{"question": q, "answer": a} for q, a in zip(record["questions"], record["answers"])],
                        interview=True)
