"""不注入 mock：真实课件、分类器、账号与 SQLite。
用临时账号和自编 JD，避免读取个人库。
"""
from pathlib import Path
import shutil

import pytest

from xuntu.application_service import ApplicationService
from xuntu.auth_service import PermissionDenied
from xuntu.config import ROOT, Settings
from xuntu.integration import BusinessError
from xuntu.maintenance import backup_database, restore_database, export_learning
from xuntu.sqlite_service import SQLiteService
from tools.evaluate import JDS, STRONG


@pytest.fixture
def service(tmp_path):
    s = ApplicationService(tmp_path / 'fresh.sqlite3', demo=True, settings=Settings())
    s.login('student', 'Demo12345!')
    assert s.mode == 'real' and len(s.list_courses()) == 5
    return s


def test_real_jd_with_regression_inputs_and_model(service):
    s = service
    result = s.analyze_job('Machine Learning Intern', JDS[0])
    assert {'ml.svm', 'ml.evaluation'} <= {p['id'] for p in result['knowledge_points']}
    result = s.analyze_job('Machine Learning Intern', JDS[1])
    assert result['knowledge_points'][0]['id'] == 'ml.svm'
    for bad in ('', JDS[2], '  '):
        with pytest.raises(ValueError):
            s.analyze_job('Machine Learning Intern', bad)
        assert s.job['id'] == result['id']
    assert s.analyze_job('软件开发', JDS[3])['knowledge_points'][0]['requirement_level'] == 'preferred'
    assert '男性' not in s.analyze_job('软件开发', JDS[4])['summary']
    point = s.analyze_job('零售运营', JDS[5])['knowledge_points'][0]
    assert point['id'] == 'sql.join' and point['requirement_level'] == 'inferred'


def test_independent_topics_chat_restart_export_ownership(service, tmp_path):
    s = service
    s.analyze_job('算法实习', '掌握 SVM、模型评估，能处理过拟合')
    answers = {}
    for pid, question in [('ml.svm', '什么是支持向量？'), ('ml.overfit', '如何避免过拟合？')]:
        source = s.search_materials(pid)['materials'][0]
        assert source['file_name'] == 'ml.pdf' and source['page_number'] == (1 if pid=='ml.svm' else 3)
        assert not s.open_course('ml', pid)['lecture'] and not s.qa_history('ml', pid)
        lecture = s.generate_lecture('ml', pid)
        answer = s.ask_question('ml', pid, question)
        assert 'ml.pdf' in lecture and 'ml.pdf' in answer
        answers[pid] = (lecture, [{'question':question, 'answer':answer}])
    s = ApplicationService(s.db.path, settings=Settings())
    s.login('student', 'Demo12345!')
    for pid, (lecture, turns) in answers.items():
        assert s.open_course('ml', pid)['lecture'] == lecture
        assert s.qa_history('ml', pid) == turns
    with pytest.raises(ValueError):
        s.ask_question('ml', 'sql.join', '任意问题')
    with pytest.raises(ValueError):
        s.ask_question('ml', 'ml.svm', ' ')
    with pytest.raises(PermissionDenied):
        backup_database(s, tmp_path / 'bad.sqlite3')
    export = export_learning(s, tmp_path / 'current.md').read_text(encoding='utf-8')
    assert all(lecture in export for lecture, _ in answers.values())
    saved = s.bind_call(lambda: s.ask_question('ml', 'ml.svm', '什么是支持向量？'))
    s.login('admin', 'Admin12345!')
    s.analyze_job('算法实习', '掌握 SVM、模型评估，能处理过拟合')
    with pytest.raises(BusinessError, match='登录状态'):
        saved()
    assert s.qa_history('ml', 'ml.svm') == []
    assert 'ml.pdf' not in export_learning(s, tmp_path / 'other.md').read_text(encoding='utf-8')
    backup = backup_database(s, tmp_path / 'snapshot.sqlite3')
    s.analyze_job('切换', '熟悉 Python')
    fallback = restore_database(s, backup)
    assert fallback.exists() and s.session is None
    s.login('student', 'Demo12345!')
    assert s.qa_history('ml', 'ml.svm') == answers['ml.svm'][1]


def test_interview_reopen_and_review(service):
    s = service
    s.analyze_job('数据库实习生', '使用 SQL 管理用户学习数据。')
    results = []
    for answer in ('不会。', STRONG):
        session = s.start_interview('基础', 1)
        results.append(s.finish_interview(s.advance_interview(session, answer)))
    weak, strong = results
    assert weak['questions'] == strong['questions']
    assert weak['evaluation']['score'] < strong['evaluation']['score']
    assert weak['weak_points'] and not strong['weak_points']
    target = s.review_target(weak['id'], 'sql.ownership')
    assert 'sql.pdf' in s.generate_lecture(target['course_id'], target['knowledge_point_id'])
    session = s.start_interview('基础', 3)
    for answer in ['不会', '使用参数化查询', '从会话获取用户 ID']:
        session = s.advance_interview(session, answer)
    result = s.finish_interview(session)
    assert len(set(result['questions'])) == 3 and '追问' in result['questions'][1]
    s.analyze_job('切换', '熟悉 Python')
    with pytest.raises(BusinessError, match='岗位'):
        s.review_target(weak['id'], 'sql.ownership')
    assert s.get_interview_record(weak['id'])['report'] == weak['report']


def test_import_permissions_unpublish_and_legacy_migration(service, tmp_path):
    s = service
    private = tmp_path / 'import'
    (private / 'ml').mkdir(parents=True)
    shutil.copy(ROOT / 'resources/courses/ml/ml.pdf', private / 'ml/lecture.pdf')
    with pytest.raises(PermissionDenied):
        s.import_courses(private, authorization="测试自编资料，获准在临时库共享")
    s.login('admin', 'Admin12345!')
    s.import_courses(private, authorization="测试自编资料，获准在临时库共享")
    s.import_courses(private, authorization="测试自编资料，获准在临时库共享")
    course = next(c for c in s.list_courses() if c['id'] == 'ml')
    assert course['content'].count('lecture.pdf · 第 1 页') == 1
    s.analyze_job('工程师', '熟悉 SVM')
    s.save_course('ml', '保留修改', '学习', course['content'], False)
    assert not s.search_materials('ml.svm')['materials']
    with pytest.raises(BusinessError):
        s.generate_lecture('ml', 'ml.svm')
    legacy = SQLiteService(tmp_path / 'old.sqlite3', demo=True)
    legacy.login('admin', 'Admin12345!')
    legacy.save_course('sql', '管理员自编', 'SQL', '编辑过的正文', True)
    upgraded = ApplicationService(legacy.db.path, settings=Settings())
    upgraded.login('admin', 'Admin12345!')
    catalog = {c['id']:c for c in upgraded.admin_courses()}
    assert catalog['sql']['content']=='编辑过的正文' and 'python.pdf' in catalog['python']['content']


def test_review_trace_reanalysis_snapshot_and_isolation(service, tmp_path):
    s = service
    jd = '必需熟悉 SVM；加分项：SQL'
    job = s.analyze_job('系统设计', jd)
    before = next(p for p in job['knowledge_points'] if p['id']=='ml.svm')
    session = s.start_interview('基础', 1)
    with pytest.raises(ValueError):
        s.review_analysis(job['id'], 'ml.svm', 'unknown', '理由')
    with pytest.raises(ValueError):
        s.review_analysis(job['id'], 'ml.svm', 'mentioned', ' ')
    changed = s.review_analysis(job['id'], 'ml.svm', 'mentioned', '调整目前的学习目标')
    assert changed['knowledge_points'][-1]['id'] == 'ml.svm'
    assert changed['review_history'][0]['quote'] == before['evidence_quote']
    assert changed['review_history'][0]['before'] == 'required'
    assert changed['review_history'][0]['after'] == 'mentioned'
    assert s.get_interview_record(session['id'])['job_context'] == job
    again = s.analyze_job('系统设计', jd)
    assert again['knowledge_points'] == changed['knowledge_points']
    assert again['review_history'] == changed['review_history']
    assert '调整目前的学习目标' in export_learning(s, tmp_path / 'me.md').read_text(encoding='utf8')
    s.login('admin', 'Admin12345!')
    with pytest.raises(ValueError):
        s.review_analysis(job['id'], 'ml.svm', 'required', '跨账号复核')
    assert '调整目前的学习目标' not in export_learning(s, tmp_path / 'other.md').read_text(encoding='utf8')


def test_verified_originals_and_finished_turn_limit(service):
    s = service
    s.analyze_job('平台开发', '熟悉 Python 和 REST API')
    for key, name in [('python.collections', 'python.pdf'), ('http.rest', 'http.pptx')]:
        material = s.search_materials(key)['materials'][0]
        assert s.original_source(material).name == name
        assert not s.original_source({**material, 'file_name':'../notes.pdf'})
        assert not s.original_source({**material, 'content':'修改'})
    record = s.advance_interview(s.start_interview('基础',1), '不了解')
    with pytest.raises(ValueError, match='全部作答'):
        s.advance_interview(record, '重复')
