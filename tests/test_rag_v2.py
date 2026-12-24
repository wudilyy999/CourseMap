"""自由检索与单页抽取的接口、保守边界和可变课程回归。"""
from collections import Counter

import pytest

from tools.rag_eval import COURSES, cases
from xuntu.application_service import ApplicationService
from xuntu.config import Settings
from xuntu.engine.learning import LearningGenerator
from xuntu.engine.retrieval import Retriever, load_courses


def answer(question, pages):
    return LearningGenerator().answer(job={}, knowledge_point={}, materials=pages,
                                      question=question, history=[], timeout=30)


def test_frozen_inputs_and_v1_free_top1():
    groups = Counter(row[0] for row in cases().values())
    assert (groups['spoken'], groups['unrelated'], groups['insufficient']) == (64, 24, 6)
    catalog = load_courses(COURSES)
    engine = Retriever(encoder=None)
    assert groups['v1_terms'] == 16
    for group, query, _, expected in cases(dev_only=True).values():
        if group == 'v1_terms':
            hit, = engine.search(query=query, knowledge_point_ids=[], top_k=1,
                                 catalog=catalog, timeout=10)['materials']
            assert f"{hit['file_name']}:{hit['page_number']}" == expected


def test_single_page_through_real_gateway_and_course_edits(tmp_path, monkeypatch):
    monkeypatch.delenv('XUNTU_GTE_DIR', raising=False)
    service = ApplicationService(tmp_path / 'rag.sqlite3', settings=Settings(), demo=True)
    service.login('student', 'Demo12345!')

    def search(q):
        return service.gateway.search(q, [], service.list_courses())

    question = 'LEFT JOIN 为什么能保留没有订单的用户？'
    for q, evidence in [(question, '右表的列用 NULL 补齐'),
                        ('LEFT JOIN 怎样保留没选课的学生？', '保留所有左表行'),
                        ('GROUP BY 如何按系别分组统计奖学金？', '按读者编号分组')]:
        pages = search(q)
        results = [answer(q, [m]) for m in pages[:3]]
        page = pages[0]
        assert (page['file_name'], page['page_number']) == ('sql.pdf', 2)
        text = results[0]['markdown']
        assert results[0]['grounded'] and '没有直接说明问题的全部细节' in text
        quote = text.split('> ')[1].split('\n\n来源：')[0]
        assert evidence in quote and quote in page['content'] and text.endswith(page['source'])
    for q in ('LEFT JOIN 的价格是多少？', 'LEFT JOIN 为什么能保留用户，谁发明的？',
              'LEFT JOIN 是哪年提出的？', 'LEFT JOIN 跟天气有什么关联？',
              'LEFT JOIN 与 FULL OUTER JOIN 的区别是什么？', 'LEFT JOIN 的时间复杂度是多少？'):
        assert not answer(q, [page])['grounded'], q

    service.login('admin', 'Admin12345!')
    body = 'LEFT JOIN 保留左表记录。'
    service.save_course('sql', '练习', 'SQL', body, True)
    edited, = search(question)
    assert edited['content'] == body and edited['page_number'] is None
    assert 'NULL' not in answer(question, [edited])['markdown']
    service.save_course('sql', '练习', 'SQL', body, False)
    assert not search(question)


def test_no_borrowing_action_or_comparison_from_nearby_page():
    pages = [{'content': 'LEFT JOIN 是多表关联的一种写法。', 'source': 'a'},
             {'content': '保留没有交易的用户时应核对数据。', 'source': 'b'}]
    assert not answer('LEFT JOIN 为什么能保留没有订单的用户？', pages)['grounded']
    assert not answer('LEFT JOIN 和交易有何区别？', pages)['grounded']


def test_rewriting_needs_body_not_title_or_topic():
    catalog = [dict(id='a', title='迭代器', content='版本说明。'),
               dict(id='b', title='附录', content='迭代器保存进度。')]
    engine = Retriever(encoder=None)
    args = dict(query='能不能一条条读取文件？', knowledge_point_ids=[], top_k=3, catalog=catalog, timeout=2)
    hit, = engine.search(**args)['materials']
    assert hit['course_id'] == 'b'
    catalog[1]['content'] = '完整读入整个列表。'
    assert not engine.search(**args)['materials']


def test_dense_uses_current_text_and_cannot_override_hard_filter():
    class RecordingEncoder:
        def __init__(self):
            self.batches = []

        def similarities(self, query, documents, check_time):
            self.batches.append(documents)
            return [.75 if '折线图' in text else .15 for text in documents]

    encoder = RecordingEncoder()
    engine = Retriever(encoder=encoder)
    course = dict(id='a', title='附录', content='请参考折线图。')
    args = dict(query='如何表现季节演变？', knowledge_point_ids=[], top_k=3, catalog=[course], timeout=2)
    assert engine.search(**args)['materials'][0]['content'] == course['content']
    assert not engine.search(**{**args, 'knowledge_point_ids': ['sql.join']})['materials']
    course['content'] = '支持向量机分类。'
    assert not engine.search(**args)['materials']
    course['published'] = False
    assert not engine.search(**args)['materials']
    assert encoder.batches == [['请参考折线图。'], ['支持向量机分类。']]
    with pytest.raises(TimeoutError):
        engine.search(**{**args, 'timeout': 0})


def test_missing_optional_model_falls_back(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv('XUNTU_GTE_DIR', str(tmp_path))
    assert Retriever().encoder is None
    assert '本地句向量不可用' in caplog.text


def test_audit_uses_actual_top1_and_invalidates_review_on_changed_answer():
    from tools.rag_eval import audit_answers, locate

    query = 'LEFT JOIN 为什么能保留没有订单的用户？'
    engine = Retriever(encoder=None)
    page = engine.search(query=query, catalog=load_courses(COURSES), top_k=1,
                         knowledge_point_ids=[], timeout=10)['materials'][0]
    audit = audit_answers({}, {'offline': {'ui-01': page}}, {})
    row, = audit['rows']
    assert row['citation']['located'] and row['citation']['spans'][0][0] >= 0
    assert not locate({**page, 'page_number': 1}, row['answer'])['located']
    row['review'] = {'supported': True, 'complete': False, 'must_refuse': False}
    assert audit_answers({}, {'offline': {'ui-01': page}}, audit)['counts']['offline']['all']['reviewed'] == 1
    edited = {**page, 'content': 'LEFT JOIN 保留左表记录。'}
    changed = audit_answers({}, {'offline': {'ui-01': edited}}, audit)['rows'][0]
    assert not changed['citation']['located'] and changed['review'] is None
