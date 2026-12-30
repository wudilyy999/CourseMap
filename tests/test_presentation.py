"""完整演示库的回归用例。只写 pytest 的临时目录。"""
import json
from unittest.mock import patch

import pytest

from tools.restore_demo_database import restore
from xuntu.application_service import ApplicationService
from xuntu.engine.agent import Remote
from xuntu.engine.analysis import JobAnalyzer
from xuntu.engine.knowledge_graph import course_map
from xuntu.engine.topics import TOPICS
from xuntu.example_jds import EXAMPLE_JOBS


@pytest.fixture(scope='module')
def full(tmp_path_factory):
    path = restore(tmp_path_factory.mktemp('presentation') / 'full.sqlite3')
    service = ApplicationService(path, demo=True)
    service.login('student', 'Demo12345!')
    return service


@pytest.mark.parametrize('word,expected', [
    ('LEFT JOIN', 'sql.join'), ('左外连接', 'sql.join'), ('3NF', 'sql.normalization'),
    ('激活函数', 'ml.activation'), ('SQL 聚合函数', 'sql.join'), ('SQL 排序函数', 'sql.window'),
    ('损失函数', 'ml.loss'), ('窗口函数', 'sql.window'), ('Python 函数', 'python.functions'),
])
def test_specific_skills(word, expected):
    job = JobAnalyzer().analyze_jd(title='实习生', description='熟悉' + word, timeout=5)
    ids = {p['id'] for p in job['knowledge_points']}
    assert expected in ids
    if expected != 'python.functions':
        assert 'python.functions' not in ids


def test_job_links_and_interview(full):
    with full.db.transaction() as conn:
        points = full._course_links(conn, {'knowledge_points': [{'id': pid} for pid in TOPICS]})
    direct = {p['id']: p['course_evidence'][0] for p in points['knowledge_points']}
    assert len(direct) == len(TOPICS) and all(e['grade'] == '直接讲解' for e in direct.values())
    assert direct['python.collections']['source_kind'] == 'builtin'
    assert direct['sql.join']['source_kind'] == 'imported'
    for sample in EXAMPLE_JOBS:
        job = full.analyze_job(sample['title'], sample['description'])
        for p in job['knowledge_points']:
            if p['id'] == 'python.functions':
                assert '损失函数' not in p['evidence_quote'] and '窗口函数' not in p['evidence_quote']
    full.analyze_job('实习生', '熟悉 LEFT JOIN')
    attempt = full.start_interview('基础', 1)
    report = full.finish_interview(full.advance_interview(attempt, '还不会'))
    assert report['weak_points'][0]['id'] == 'sql.join'
    assert full.review_target(report['id'], 'sql.join')['course_id'] == 'database'


def test_job_page_independent_of_self_study_and_other_jobs(full):
    job = full.analyze_job('算法实习生', '熟悉 SVM')
    ref = job['knowledge_points'][0]['course_evidence'][0]
    full.open_course('ml', 'ml.svm')
    chapter = full.open_chapter(ref['source_key'], digest=ref['digest'])
    full.save_job_position(job['id'], 'ml.svm', chapter, 23)
    full.save_position(ref['source_key'], 7)
    other = full.analyze_job('研发岗', '熟悉 SVM')
    assert not full.job_position(other, 'ml')
    assert full.open_chapter(ref['source_key'])['page'] == 7
    reopened = ApplicationService(full.db.path)
    reopened.login('student', 'Demo12345!')
    reopened.select_job(job['id'])
    assert reopened.job_position(job, 'ml')['page_number'] == 23


def test_database_exams_and_blank_submission(full):
    chapters = full.exam_chapters('database')
    assert len(chapters) == 8 and all(c['counts']['choice'] >= 3 for c in chapters)
    assert all(node['practice'] for node in course_map(full, 'database')['nodes'])
    cfg = dict(keys=[e['source_key'] for e in chapters], language='中文', difficulty=0,
               counts=dict(choice=27, short=4, sql=3), minutes=60, ai=False)
    paper = full.prepare_exam('database', cfg)
    assert paper['available'] == 34
    attempt = full.start_exam(paper['paper_id'], paper['total'])
    assert all('answer_key' not in item for item in attempt['items'])
    result = full.exam_attempt(attempt['id'], submit=True)
    assert result['state'] == 'graded'
    assert all(g['score'] == 0 for g in result['grades'].values())


def test_job_skills_without_fabricated_links(full):
    result = full.analyze_job('平台工程师', '熟悉 Linux、Docker、Redis、Kubernetes')
    points = {p['id']: p for p in result['knowledge_points']}
    assert {'os.linux', 'cloud.docker', 'cloud.redis', 'cloud.kubernetes'} == set(points)
    for p in points.values():
        assert set(p['course_ids']) == {x['course_id'] for x in p['course_evidence'] if x['grade'] == '直接讲解'}


def test_index_reuses_verified_page(full):
    result = full.analyze_job('后端工程师', '熟悉数据库索引与查询优化')
    point = next(p for p in result['knowledge_points'] if p['id'] == 'sql.index')
    ref = point['course_evidence'][0]
    page = full.search_materials('sql.index')['materials'][0]
    assert page['imported'] and ref['quote'] in page['content']
    assert (page['digest'], page['page_number']) == (ref['digest'], ref['page_number'])
    assert ref['file_name'] in full.generate_lecture('database', 'sql.index')
    # 该课程只有导入课件，限制为内置来源时不允许跨范围复用上述页。
    with pytest.raises(ValueError, match='课程或章节不可用'):
        full.search_knowledge(point['title'], scope='point', course_id='database',
                              point_id='sql.index', source='builtin')


def test_single_page_fallback_never_sends_other_pages(full):
    e = next(e for e in full.list_chapters('embedded') if 'Block2.1-GPIO' in e['file_name'])
    cfg = dict(keys=[e['source_key']], page=2, minutes=5, difficulty=0, language='中文',
               counts=dict(choice=1, short=0, sql=0), ai=True)
    remote = Remote('https://example.test', 'test', 'dummy')
    try:
        full.configure_ai(remote)
        with patch.object(Remote, 'send') as network:
            assert not full.prepare_exam('embedded', cfg)['available']
            plan = full.prepare_exam('embedded', cfg, chapter_fallback=True)
            assert plan['available'] == 1 and '本章预置题' in plan['message']
            direct = full.prepare_exam('embedded', {**cfg, 'page': 7}, chapter_fallback=True)
            assert direct['available'] == 1 and not direct['message']
            network.assert_not_called()
        full.configure_ai(remote, allow_imported=True)
        with patch.object(Remote, 'send', side_effect=TimeoutError) as network:
            plan = full.prepare_exam('embedded', cfg, chapter_fallback=True)
            assert plan['available'] == 1 and network.call_count == 1
            sent = json.loads(network.call_args.args[0]['messages'][-1]['content'])
            assert list(sent['sources']) == ['S0']
            assert '本章预置题' in plan['message']
    finally:
        full.configure_ai()


def test_consent_is_explicit_and_bound_to_current_login(full):
    from PySide6.QtWidgets import QMessageBox
    from xuntu.pages.course_consent import authorize_imports
    remote = Remote('https://example.test', 'test', 'dummy')
    try:
        full.configure_ai(remote)
        with patch.object(Remote, 'send') as network, patch.object(QMessageBox, 'question') as ask:
            ask.return_value = QMessageBox.StandardButton.No
            assert not authorize_imports(None, full) and not full.ai.allow_imported
            ask.return_value = QMessageBox.StandardButton.Yes
            assert authorize_imports(None, full) and full.ai.allow_imported
            full.configure_ai(remote)
            assert not full.ai.allow_imported

            def switch_model(*args):
                full.configure_ai(remote)
                return QMessageBox.StandardButton.Yes

            ask.side_effect = switch_model
            assert not authorize_imports(None, full) and not full.ai.allow_imported
            network.assert_not_called()
    finally:
        full.configure_ai()
