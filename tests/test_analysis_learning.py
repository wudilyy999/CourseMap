"""岗位证据、课件抽取与对话边界的回归测试。"""
from dataclasses import replace
from unittest.mock import Mock

import pytest

from xuntu.config import ROOT
from xuntu.engine.analysis import JobAnalyzer
from xuntu.engine.learning import LearningGenerator
from xuntu.engine.retrieval import Retriever, load_courses
from xuntu.engine.topics import TOPICS
from xuntu.integration import BusinessError, BusinessGateway, mock_bundle


def analyze(text, title='实习生', classifier=None):
    return JobAnalyzer(classifier).analyze_jd(title=title, description=text, timeout=5)


def levels(analysis):
    return {p['id']: p['requirement_level'] for p in analysis['knowledge_points']}


def test_english_aliases_plural_boundaries_and_priority():
    jd = ('Proficient in support-vector machines (SVMs), classifiers and REST APIs. '
          'Python experience is a plus. Familiarity with SVC is preferred.')
    result = analyze(jd)
    assert levels(result) == {'ml.svm': 'required', 'ml.evaluation': 'required',
                              'http.rest': 'required', 'python.collections': 'preferred'}
    assert result['skills'].count('SVM') == 1
    for p in result['knowledge_points']:
        assert p['title'] == TOPICS[p['id']][0]
        assert p['course_ids'] == [p['id'].split('.')[0]]
        assert p['evidence_quote'] and p['evidence_quote'] in jd
    assert levels(analyze('熟悉核函数与最大间隔，掌握支持向量机。')) == {'ml.svm': 'required'}


@pytest.mark.parametrize('text', ['今天中午吃什么？', 'Join our team and try marketing!',
                                  'Capital, prediction and logistics.', '   '])
def test_title_alone_cannot_supply_evidence(text):
    with pytest.raises(BusinessError):
        analyze(text, title='Python 开发')


def test_duties_are_contiguous_and_do_not_leak_sensitive_conditions():
    jd = '岗位职责：负责 SQL 开发，Python 经验加分。\n参与接口设计，限男性，年龄 30 岁以内。\n任职要求：熟悉 SVM。'
    result = analyze(jd, title='Pandas 实习生')
    assert result['duties'] == ['负责 SQL 开发', '参与接口设计']
    assert all(item in jd for item in result['duties'])
    assert not any(word in str(result) for word in ('男性', '年龄', '30 岁'))
    assert levels(result) == {'sql.ownership': 'mentioned', 'http.rest': 'mentioned',
                              'python.collections': 'preferred', 'ml.svm': 'required', 'data.cleaning': 'mentioned'}


def test_classifier_fallback_is_labelled_and_never_overrides_dictionary():
    classifier = Mock()
    classifier.predict.return_value = 'sql.join'
    assert levels(analyze('要求 SQL', classifier=classifier)) == {'sql.ownership': 'required'}
    with pytest.raises(BusinessError):
        analyze('Python is not required.', title='Python 开发', classifier=classifier)
    classifier.predict.assert_not_called()
    description = '按客户汇总金额'
    result = analyze(description, classifier=classifier)
    classifier.predict.assert_called_once_with(description)
    assert levels(result) == {'sql.join': 'inferred'}
    assert not result['knowledge_points'][0]['evidence_quote'] and not result['skills']
    assert '模型推测' in result['summary'] and '非明确要求' in result['summary']
    for prediction in (None, 'unknown'):
        classifier.predict.return_value = prediction
        with pytest.raises(BusinessError) as error:
            analyze(description, classifier=classifier)
        assert error.value.code == 'NO_KNOWLEDGE_POINTS'


POINT = {'id': 'ml.svm', 'title': TOPICS['ml.svm'][0]}
PAGE = {'title': '分类', 'source': '实验.pdf · 第 2 页',
        'content': '支持向量是贴着间隔边界的样本。核函数计算特征空间中的内积。例如，图中白圈是支持向量。'}


def ask(question, pages=(PAGE,), history=(), point=POINT):
    return LearningGenerator().answer(job={}, knowledge_point=point, materials=list(pages),
                                      question=question, history=list(history), timeout=5)


def test_gateway_evidence_practice_and_deadline():
    bundle = replace(mock_bundle(delay=0), analyzer=JobAnalyzer(), generator=LearningGenerator())
    gateway = BusinessGateway(bundle)
    job = {'title': '算法实习生', 'description': '必须熟悉 SVM。'}
    point = gateway.analyze(**job)['knowledge_points'][0]
    lecture = gateway.generate(job, point, [PAGE])
    assert job['description'] in lecture and '学习建议' in lecture and '画出' in lecture
    answer = gateway.answer(job, point, [PAGE], '什么是支持向量？', [])
    for text in (lecture, answer):
        assert PAGE['source'] in text and PAGE['content'].split('。')[0] in text
    with pytest.raises(BusinessError) as error:
        gateway.generate(job, point, [{**PAGE, 'source': ''}])
    assert error.value.code == 'NO_MATERIALS'
    with pytest.raises(BusinessError) as error:
        BusinessGateway(bundle, timeout=0).analyze(**job)
    assert error.value.code == 'TIMEOUT'


def test_same_page_combines_verbatim_sentences_without_using_other_pages():
    page = {'source': 'notes.md', 'content': '# Notes\nPrecision measures positive predictions. '
            'Recall measures covered positives. Unrelated text.'}
    result = ask('What are precision and recall?', [page])
    assert result['grounded'] is True
    assert 'Precision measures positive predictions.' in result['markdown']
    assert 'Recall measures covered positives.' in result['markdown']
    assert 'Unrelated' not in result['markdown']
    assert not ask('What are precision and recall?', [
        {'source': 'a', 'content': 'Precision measures positive predictions.'},
        {'source': 'b', 'content': 'Recall measures covered positives.'}])['grounded']


def test_followup_uses_history_to_locate_page_not_to_invent_evidence():
    question = '什么是支持向量？'
    first = ask(question)
    history = [{'question': question, 'answer': first['markdown']}]
    unrelated = {'source': '其他页', 'content': '例如，字典可以保存借阅次数。'}
    followup = ask('能举个例子吗？', [unrelated, PAGE], history)
    assert followup['grounded'] is True
    assert '例如，图中白圈是支持向量。' in followup['markdown']
    assert '其他页' not in followup['markdown']
    assert not ask('能举个例子吗？', [unrelated], history)['grounded']
    assert not ask('再解释一下', history=[{'question': question, 'answer': '编造的断言'}])['grounded']


@pytest.mark.parametrize('question', ['今天中午吃什么？', '支持向量是谁提出的？', '支持向量是哪年发现的？',
                                      '支持向量和天气有关吗？', '支持向量的价格是多少？', 'Who invented SVM?'])
def test_out_of_scope_even_with_topic_or_history(question):
    result = ask(question, history=[{'question': '什么是支持向量？', 'answer': PAGE['content']}])
    assert result['grounded'] is False and PAGE['source'] not in result['markdown']
    assert not ask('什么是支持向量？', [])['grounded']


def test_bundled_lecture_and_grounded_dialogue():
    catalog = load_courses(ROOT / 'resources/courses')
    for key, question in [('ml.svm', '什么是支持向量？'), ('ml.overfit', '如何避免过拟合？')]:
        point = {'id': key, 'title': TOPICS[key][0]}
        pages = Retriever().search(query=question, knowledge_point_ids=[key], catalog=catalog,
                                   top_k=1, timeout=5)['materials']
        page = pages[0]
        lecture = LearningGenerator().generate(job={'title': '算法实习'}, knowledge_point=point,
                                               materials=pages, timeout=5)['markdown']
        assert page['source'] in lecture and '循图' not in lecture and '思考题' not in lecture
        result = ask(question, pages, point=point)
        assert result['grounded'] and page['source'] in result['markdown']
        if key == 'ml.svm':
            assert 'Support vector machine:' not in lecture
            result = ask('能举个例子吗？', pages, [{'question': question, 'answer': result['markdown']}])
            assert result['grounded'] and '支持向量' in result['markdown']
        else:
            assert '正则化' in result['markdown'] and '验证' in result['markdown']
        quotes = [s[2:] for s in result['markdown'].split('\n\n') if s.startswith('> ')]
        assert quotes and all(q in page['content'] for q in quotes)
