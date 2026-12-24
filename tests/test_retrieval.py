"""验证来源回查、离线排序和业务网关契约。"""
from dataclasses import replace
from pathlib import Path

import pymupdf
from pptx import Presentation
from pptx.util import Inches
import pytest

from xuntu.engine.retrieval import Retriever, load_courses
from xuntu.engine.topics import COURSES, TOPICS
from xuntu.integration import BusinessError, BusinessGateway, mock_bundle


def _pdf(path, *pages):
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            if text:
                page.insert_text((20, 50), text, fontname='china-s')
        doc.save(path)


def _course(key, content, **kwargs):
    return {'id': key, 'title': COURSES.get(key, key), 'content': content, **kwargs}


def _search(catalog, query='', points=(), top_k=5):
    return Retriever().search(query=query, knowledge_point_ids=list(points), top_k=top_k,
                              catalog=catalog, timeout=5)['materials']


@pytest.fixture(scope='module')
def bundled():
    catalog = load_courses(Path(__file__).resolve().parents[1] / 'resources' / 'courses')
    assert [c['id'] for c in catalog] == list(COURSES)
    return catalog


@pytest.mark.parametrize('key', TOPICS)
def test_bundled_top1_by_topic_question_and_each_alias(bundled, key):
    # 期望页号来自课件作者的映射，不从检索结果倒推，不调用生成器重建文件。
    from tools.build_courses import LESSONS, PAGE_MAP

    title, aliases = TOPICS[key]
    path, number = PAGE_MAP[key]
    for query, points in [(title, [key]), ('', [key]), (LESSONS[key].question, [key]),
                          (title, []), *((alias, []) for alias in aliases)]:
        hits = _search(bundled, query, points, 1)
        assert len(hits) == 1, (key, query)
        hit = hits[0]
        assert f"{hit['course_id']}/{hit['file_name']}" == path, (key, query)
        assert hit['page_number'] == number and title in hit['content'], (key, query)


def test_single_course_multiple_files_physical_pages_and_sources(tmp_path):
    assert load_courses(tmp_path) == []
    folder = tmp_path / 'ml'
    folder.mkdir()
    _pdf(folder / 'A.讲义.PDF', '', '核函数与最大间隔', '模型评估与召回率')
    slides = Presentation()
    slides.slides.add_slide(slides.slide_layouts[6])  # 空白页也占用页号
    shapes = slides.slides.add_slide(slides.slide_layouts[6]).shapes
    group = shapes.add_group_shape()
    group.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text = '支持向量机 SVM'
    table = shapes.add_table(1, 2, 0, Inches(1), Inches(5), Inches(1)).table
    table.cell(0, 0).text = 'Margin'
    table.cell(0, 1).text = '最大间隔'
    slides.save(folder / 'B 练习.pptx')
    (folder / '说明.txt').write_text('无关内容', encoding='utf-8')
    (tmp_path / 'other').mkdir()
    (tmp_path / 'other' / 'ignored.pdf').write_bytes(b'not a PDF')

    course, = load_courses(tmp_path)
    assert set(course) == {'id', 'title', 'tag', 'summary', 'content', 'published'}
    assert course['id'] == 'ml' and course['title'] == COURSES['ml']
    assert course['tag'] and course['summary'] and course['published'] is True
    assert course['content'].count('## 来源：') == 3
    assert course['content'].startswith('## 来源：A.讲义.PDF · 第 2 页')
    assert 'Margin | 最大间隔' in course['content']
    assert '无关内容' not in course['content']

    gateway = BusinessGateway(replace(mock_bundle(delay=0), retriever=Retriever()))
    hits = gateway.search('support vector machine', ['ml.svm'], [course])
    assert {m['file_name'] for m in hits} == {'A.讲义.PDF', 'B 练习.pptx'}
    assert len({m['id'] for m in hits}) == len(hits) == 2
    for m in hits:
        assert set(m) == {'id', 'title', 'source', 'content', 'course_id', 'file_name',
                          'page_number', 'similarity'}
        assert m['course_id'] == 'ml' and m['page_number'] == 2
        assert m['file_name'] in m['source'] and '第 2 页' in m['source']
        assert '召回率' not in m['content'] and '来源：' not in m['content']
        assert 0 < m['similarity'] <= 1
    evaluation, = _search([course], 'F1')
    assert evaluation['page_number'] == 3 and '召回率' in evaluation['content']
    assert _search([course], '讲义') == []  # 文件名不是证据


@pytest.mark.parametrize('ext', ['pdf', 'pptx'])
def test_broken_import_does_not_publish_partial_course(tmp_path, ext):
    folder = tmp_path / 'sql'
    folder.mkdir()
    _pdf(folder / 'a.pdf', '事务隔离')
    (folder / f'b.{ext}').write_bytes(b'damaged')
    with pytest.raises(ValueError, match=f'b.{ext}'):
        load_courses(tmp_path)


def test_plain_text_and_edits_have_no_invented_page_or_stale_index():
    course = _course('manual', '以支持向量机划分两类样本。')
    engine = Retriever()
    args = dict(query='SvC', knowledge_point_ids=[], top_k=3, catalog=[course], timeout=2)
    hit, = engine.search(**args)['materials']
    assert hit['content'] == course['content'] and 'manual' in hit['source']
    assert not hit['file_name'] and hit['page_number'] is None
    course['content'] = '普通编辑文本：交叉验证用于选择合适的超参数。'
    assert engine.search(**args) == {'materials': []}
    args['query'] = 'Cross-validation'
    assert engine.search(**args)['materials'][0]['content'] == course['content']
    course['published'] = 0
    assert engine.search(**args) == {'materials': []}


def test_id_precedes_question_then_question_ranks_pages_within_topic():
    catalog = [_course('http', '异步请求如何超时重试？'),
               _course('a', '异常处理：捕获解析错误并报告。'),
               _course('b', '异常处理：超时重试，限制次数。')]
    hits = _search(catalog, '异步请求如何超时重试？', ['python.exceptions'])
    assert [h['course_id'] for h in hits] == ['b', 'a']
    assert hits[0]['similarity'] > hits[1]['similarity']
    assert _search(catalog, '解析错误', ['python.exceptions'], 1)[0]['course_id'] == 'a'
    assert _search(catalog, '解析错误', ['python.exceptions'], 0) == []
    assert len(_search(catalog, points=['http.async', 'python.exceptions'])) == 3


def test_alias_centroid_and_free_text_tfidf():
    # query 不在正文里，靠别名的质心区分主题页和偶然提及的页面。
    catalog = [_course('a', '简介：有时也会用到 SVM。'),
               _course('b', '支持向量机通过核函数寻找最大间隔。')]
    assert _search(catalog, 'SVC')[0]['course_id'] == 'b'
    local = [_course('a', '星图相机曝光时间'), _course('b', '星图相机标定棋盘格')]
    assert _search(local, '星图相机标定')[0]['course_id'] == 'b'
    assert _search([_course('c', 'Galactic Nebula')], 'NEBULA')[0]['course_id'] == 'c'
    assert _search([_course('a', 'B+树')], 'query optimization')
    assert not _search([_course('ml', '核函数')], points=['python.functions'])


def test_general_query_needs_direct_text_or_specific_evidence():
    catalog = [_course('custom', 'Python 编程入门')]
    assert _search(catalog, 'PYTHON')
    assert _search([_course('c', 'Database internals')], 'database')
    assert not _search(catalog, 'PYTHON', ['python.collections'])
    assert not _search([_course('c', '关系代数')], '毫无关系')


def test_incidental_topic_in_another_lesson_is_not_a_fallback(bundled):
    sql, = [course for course in bundled if course['id'] == 'sql']
    assert '函数依赖' in sql['content']
    assert not _search([sql], '函数与迭代器', ['python.functions'])


@pytest.mark.parametrize(('query', 'points'), [
    ('', []), ('如何进行量子纠缠实验？', []), ('天气预报', ['missing.topic']),
    ('try', []), ('SVM', []), ('', ['python.collections']), ('', ['sql.index']),
])
def test_no_fabricated_matches(query, points):
    catalog = [_course('python', 'Python retry 与 dictionary'),
               _course('sql', '关系数据库事务，如何进行回滚？'),
               _course('ml', 'XSVM2', summary='SVM')]
    assert _search(catalog, query, points) == []


def test_gateway_timeout():
    gateway = BusinessGateway(replace(mock_bundle(delay=0), retriever=Retriever()), timeout=0)
    with pytest.raises(BusinessError) as error:
        gateway.search('事务', [], [_course('sql', '事务')])
    assert error.value.code == 'TIMEOUT'
