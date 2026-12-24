"""Check the files that ship, independently of the retrieval/ranking engine."""
from io import BytesIO
from itertools import combinations
from pathlib import Path
from zipfile import ZipFile

import pymupdf
from pptx import Presentation
import pytest

from tools.build_courses import LESSONS, PAGE_MAP, render_pdf, render_pptx
from xuntu.engine.topics import COURSES, TOPICS


ROOT = Path(__file__).resolve().parents[1] / 'resources' / 'courses'


def test_course_inventory_and_physical_order():
    files = {p.relative_to(ROOT).as_posix() for cid in COURSES for p in (ROOT / cid).iterdir()
             if p.is_file() and not p.name.startswith(('.', '~$'))}
    assert len(files) == len(COURSES) == 5
    assert files == {name for name, _ in PAGE_MAP.values()}
    assert {Path(name).suffix for name in files} == {'.pptx', '.pdf'}
    assert list(PAGE_MAP) == list(TOPICS)
    assert LESSONS.keys() == TOPICS.keys()
    for cid in COURSES:
        name, = [f for f in files if Path(f).parent.name == cid]
        topics = [key for key in TOPICS if key.startswith(cid + '.')]
        assert [PAGE_MAP[t] for t in topics] == [(name, i) for i in range(1, len(topics) + 1)]


def _check_boxes(bounds, boxes):
    for text, rect in boxes:
        assert not rect.is_empty and bounds.contains(rect), (text, rect)
    for (left, a), (right, b) in combinations(boxes, 2):
        assert not a.intersects(b), (left, right, a & b)


def _pdf_pages(content):
    with pymupdf.open(stream=content, filetype='pdf') as doc:
        assert not doc.needs_pass and not doc.is_repaired
        for page in doc:
            assert all(doc.extract_font(xref)[3] for xref, *_ in page.get_fonts())
            spans = [(span['text'], pymupdf.Rect(span['bbox']))
                     for block in page.get_text('dict')['blocks'] if block['type'] == 0
                     for line in block['lines'] for span in line['spans'] if span['text'].strip()]
            _check_boxes(page.rect, spans)
            # Inspect the rendered page as well as its text layer.
            pixels = page.get_pixmap(matrix=pymupdf.Matrix(.25, .25), colorspace=pymupdf.csGRAY)
            assert min(pixels.samples) < 80 and max(pixels.samples) > 240
            yield page.get_text()


def _slides(content):
    with ZipFile(BytesIO(content)) as package:
        assert package.testzip() is None
        assert all(b'TargetMode="External"' not in package.read(name)
                   for name in package.namelist() if name.endswith('.rels'))
    deck = Presentation(BytesIO(content))
    bounds = pymupdf.Rect(0, 0, deck.slide_width, deck.slide_height)
    for slide in deck.slides:
        boxes = [(s.text, pymupdf.Rect(s.left, s.top, s.left + s.width, s.top + s.height))
                 for s in slide.shapes if s.has_text_frame and s.text.strip()]
        _check_boxes(bounds, boxes)
        yield '\n'.join(text for text, _ in boxes)


@pytest.mark.parametrize('cid', COURSES)
def test_released_text_and_layout(cid):
    topics = [key for key in TOPICS if key.startswith(cid + '.')]
    path = ROOT / PAGE_MAP[topics[0]][0]
    extract, render = (_pdf_pages, render_pdf) if path.suffix == '.pdf' else (_slides, render_pptx)
    pages = list(extract(path.read_bytes()))
    assert len(pages) == len(topics)
    # Rebuild in memory only. PDF object IDs and compression can differ by platform.
    assert pages == list(extract(render(cid)))
    for number, (tid, page) in enumerate(zip(topics, pages, strict=True), 1):
        assert '\ufffd' not in page and '\x00' not in page
        assert [key for key, (title, _) in TOPICS.items() if title in page] == [tid]
        lesson = LESSONS[tid]
        expected = (COURSES[cid], f'{number:02d} / {len(pages):02d}', TOPICS[tid][0], lesson.english,
                    '概念', *lesson.concept, '原理', *lesson.principle, '注意点', *lesson.warning,
                    '例子', lesson.case, *lesson.reading, '思考题', *lesson.question.splitlines())
        remaining = page
        for line in expected:
            _, found, remaining = remaining.partition(line)
            assert found, (tid, line)
