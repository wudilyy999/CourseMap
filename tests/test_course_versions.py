"""管理员课件版本、撤回、页定位与跨版本整库恢复。"""
from contextlib import closing
from functools import lru_cache
import shutil
import sqlite3
from types import SimpleNamespace

import pytest

from maintain import _ExistingDatabase
from xuntu import maintenance as m
from xuntu.application_service import ApplicationService
from xuntu.auth_service import AuthService, PermissionDenied
from xuntu.config import ROOT, Settings
from xuntu.integration import BusinessError


def _open(path, demo=False):
    service = ApplicationService(path, settings=Settings(), demo=demo)
    service.login('admin', 'Admin12345!')
    return service


@pytest.fixture
def service(tmp_path):
    return _open(tmp_path / '工作库.db', demo=True)


def _current(service, cid='ml'):
    return next(row for row in m.course_catalog(service) if row['id'] == cid)


def test_withdraw_restart_and_rollback_preserve_learning_snapshot(service):
    s = service
    s.analyze_job('工程师', '掌握 SVM')
    original = _current(s)
    assert m.course_history(s, 'ml')[0]['action'] == '初始'
    assert s.search_materials('ml.svm')['materials']
    record = s.open_course('ml', 'ml.svm')
    s.generate_lecture('ml', 'ml.svm')
    snapshot = s.get_learning_record(record['id'])
    edited = m.save_course(s, 'ml', '修订课件', '新标签', '修订内容', True, expected_version=1)
    assert edited['version'] == 2
    m.withdraw_course(s, 'ml', expected_version=2)
    s = _open(s.db.path)
    assert 'ml' not in {c['id'] for c in s.list_courses()}
    assert not s.search_materials('ml.svm')['materials']
    with pytest.raises(ValueError, match='下架'):
        s.open_course('ml', 'ml.svm')
    with pytest.raises(BusinessError, match='没有检索到'):
        s.generate_lecture('ml', 'ml.svm')
    assert s.get_learning_record(record['id']) == snapshot
    assert m.rollback_course(s, 'ml', 1, expected_version=3) == dict(original, version=4)
    assert s.search_materials('ml.svm')['materials']
    assert m.rollback_course(s, 'ml', 3, expected_version=4) == dict(edited, version=5, published=0)
    history = m.course_history(s, 'ml')
    assert [r['action'] for r in history] == ['回滚', '回滚', '撤回', '编辑', '初始']
    assert [r['restored_from'] for r in history[:2]] == [3, 1]
    assert all(r['editor'] == 'admin' and r['created_at'] for r in history[:-1])
    assert history[-1]['editor'] is history[-1]['created_at'] is None
    assert s.get_learning_record(record['id']) == snapshot


def test_new_course_noop_and_stale_windows(service):
    s = service
    course = m.save_course(s, None, '新课程', 'SQL', '第一稿', False)
    cid = course['id']
    assert m.save_course(s, cid, '新课程', 'SQL', '第一稿', False, expected_version=1) == course
    assert m.save_course(s, cid, '新课程', 'SQL', '定稿', True, expected_version=1)['version'] == 2
    other = _open(s.db.path)
    with pytest.raises(ValueError, match='刷新'):
        m.save_course(other, cid, '冲突', '', '覆盖', True, expected_version=1)
    with pytest.raises(ValueError, match='刷新'):
        m.withdraw_course(other, cid, expected_version=1)
    with pytest.raises(ValueError, match='刷新'):
        m.rollback_course(other, cid, 1, expected_version=1)
    with pytest.raises(ValueError, match='历史版本'):
        m.rollback_course(other, cid, 8, expected_version=2)
    with pytest.raises(ValueError, match='不存在'):
        m.course_history(s, '不存在')
    assert [r['action'] for r in m.course_history(s, cid)] == ['发布', '新增']
    assert _current(other, cid)['content'] == '定稿'


def test_existing_service_and_cli_import_share_history(service, tmp_path):
    s = service
    original = _current(s)
    folder = tmp_path / '本地资料' / 'ml'
    folder.mkdir(parents=True)
    shutil.copyfile(ROOT / 'resources/courses/ml/ml.pdf', folder / '讲义.pdf')
    with pytest.raises(ValueError, match='授权'):
        s.import_courses(folder.parent)
    for _ in range(2):
        assert s.import_courses(folder.parent, authorization='随包测试课件，允许临时库共享') == ['ml']
    imported = _current(s)
    assert '讲义.pdf' in imported['content'] and str(folder) not in imported['content']
    for _ in range(2):
        s.save_course('ml', '新版标题', '新标签', imported['content'], True)
    history = m.course_history(s, 'ml')
    assert [r['version'] for r in history] == [3, 2, 1]
    assert history[1]['content'] == imported['content'] and history[1]['editor'] is None
    assert history[2]['content'] == original['content']
    assert m.rollback_course(s, 'ml', 1, expected_version=3) == dict(original, version=4)


def test_page_locations_original_verification_and_refresh(service, monkeypatch):
    s, original = service, _current(service)
    report = m.inspect_course(s, original)
    assert not report['issues'] and report['pages']
    assert all('已核对随包原件' in text for _, text in report['pages'])
    changed = m.inspect_course(s, dict(original, content=original['content'] + '\n他处增补'))
    assert '原件未核验' in changed['pages'][-1][1]
    text = '开头手记\r\n## 来源：课件.pptx · 第 3 页\r\n补充\r\n## 来源：课件.pptx · 第 9 页\r\n内容'
    assert [line for line, _ in m.inspect_course(s, dict(original, content=text))['pages']] == [1, 2, 4]
    assert '手写正文' in m.inspect_course(s, dict(original, content='普通 **Markdown**'))['pages'][0][1]
    bad = ('开场\n## 来源：../本机.pdf · 第 1 页\n正文\n## 来源：a.pdf · 第 0 页\n正文\n'
           '## 来源：A.pdf · 第 2 页\n重复\n## 来源：a.pdf · 第 2 页\n无效\n## 来源：a.pdf · 第 3 页\n')
    monkeypatch.setattr(s, 'original_source', lambda page: pytest.fail('不应打开未经校验的路径'))
    assert [line for line, _ in m.inspect_course(s, dict(original, content=bad))['issues']] == [2, 4, 8, 10]
    with pytest.raises(ValueError, match='第 2 行'):
        m.save_course(s, 'ml', '机器学习', '标签', bad, True, expected_version=1)
    draft = m.save_course(s, 'ml', '机器学习', '标签', bad, False, expected_version=1)
    assert draft['published'] == 0 and draft['version'] == 2
    encoder = SimpleNamespace(document=lru_cache(maxsize=4)(str))
    monkeypatch.setattr(s.gateway.modules.retriever, 'encoder', encoder)
    encoder.document('已缓存的页')
    assert draft in m.course_catalog(s, refresh=True)
    assert encoder.document.cache_info().currsize == 0


def test_permissions_session_and_personal_export(service, tmp_path):
    s = service
    course = m.save_course(s, 'ml', '仅供内部', '', '未公开的历史版本', False, expected_version=1)
    m.rollback_course(s, 'ml', 1, expected_version=2)
    calls = (lambda: m.course_catalog(s, refresh=True), lambda: m.course_history(s, 'ml'),
             lambda: m.inspect_course(s, course), lambda: m.withdraw_course(s, 'ml', expected_version=3),
             lambda: m.save_course(s, None, '非法', '', '发布', True),
             lambda: m.rollback_course(s, 'ml', 2, expected_version=3))
    pending = [s.bind_call(call) for call in calls]
    s.login('admin', 'Admin12345!')
    for call in pending:
        with pytest.raises(BusinessError, match='登录状态已改变'):
            call()
    assert '未公开的历史版本' not in m.export_learning(s, tmp_path / '管理员.md').read_text(encoding='utf-8')
    s.update_user('student', 'admin', True)
    s.login('student', 'Demo12345!')
    delayed = s.bind_call(calls[1])
    owner = _open(s.db.path)
    owner.update_user('student', 'user', True)
    for call in (*calls, delayed):
        with pytest.raises(PermissionDenied):
            call()
    text = m.export_learning(s, tmp_path / '个人.md').read_text(encoding='utf-8')
    assert '未公开的历史版本' not in text and '仅供内部' not in text
    assert _current(owner)['version'] == 3


_OLD = '''DROP TRIGGER record_course_version;
          DROP TABLE course_versions;
          DROP TABLE active_jobs;
          DROP TABLE coach_states;'''


def test_legacy_restore_fallback_and_active_job_ownership(service, tmp_path):
    s = service
    first = s.analyze_job('旧岗位', '掌握 SVM')['id']
    latest = s.analyze_job('新岗位', '熟练 SQL')['id']
    s.select_job(first)
    with s.db.transaction(write=True) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO active_jobs SELECT id, ? FROM users WHERE username='student'", (first,))
    m.withdraw_course(s, 'ml', expected_version=1)
    legacy = m.backup_database(s, tmp_path / '旧库.db')
    with closing(sqlite3.connect(legacy)) as conn:
        conn.executescript(_OLD)
    unchanged = legacy.read_bytes()
    m.rollback_course(s, 'ml', 1, expected_version=2)
    history = m.course_history(s, 'ml')
    fallback = m.restore_database(s, legacy)
    assert legacy.read_bytes() == unchanged and s.session is None
    s.login('admin', 'Admin12345!')
    assert s.job['id'] == latest
    assert _current(s)['published'] == 0 and _current(s)['version'] == 1
    with s.db.transaction() as conn:
        assert not conn.execute('SELECT * FROM active_jobs').fetchall()
        assert not conn.execute('SELECT * FROM course_versions').fetchall()
    m.restore_database(s, fallback)
    s = _open(s.db.path)
    assert s.job['id'] == first and m.course_history(s, 'ml') == history
    with s.db.transaction(write=True) as conn:
        # 已有核验记录的岗位受保护。清除测试记录后再验证 active_jobs 的级联删除。
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute('DELETE FROM jobs WHERE id=?', (first,))
        conn.execute('DELETE FROM review_records WHERE job_id=?', (first,))
        conn.execute('DELETE FROM jobs WHERE id=?', (first,))
        assert not conn.execute('SELECT * FROM active_jobs').fetchall()


def test_cli_restore_into_unmigrated_db_and_normal_startup(service, tmp_path):
    s = service
    m.withdraw_course(s, 'ml', expected_version=1)
    history = m.course_history(s, 'ml')
    saved = m.backup_database(s, tmp_path / '新版.db')
    with closing(sqlite3.connect(s.db.path)) as conn:
        conn.executescript(_OLD)
    cli = AuthService(_ExistingDatabase(s.db.path))
    cli.login('admin', 'Admin12345!')
    old = m.restore_database(cli, saved)
    s.login('admin', 'Admin12345!')
    assert m.course_history(s, 'ml') == history
    assert m.rollback_course(s, 'ml', 1, expected_version=2)['version'] == 3
    # 旧库正常启动也应补齐表与触发器，不自动重新发布已撤回的课程。
    upgraded = _open(old)
    assert _current(upgraded)['published'] == 0 and _current(upgraded)['version'] == 1
    assert m.save_course(upgraded, 'ml', '补充', '', '授课文本', True, expected_version=1)['version'] == 2


def test_broken_history_rejected_without_changing_live_database(service, tmp_path):
    s = service
    m.withdraw_course(s, 'ml', expected_version=1)
    m.rollback_course(s, 'ml', 1, expected_version=2)
    history = m.course_history(s, 'ml')
    for number, change in enumerate(('DROP TRIGGER record_course_version',
                                     'DELETE FROM course_versions WHERE version=2',
                                     "UPDATE course_versions SET title='不一致' WHERE version=3",
                                     "UPDATE course_versions SET restored_from=2 WHERE version=3")):
        bad = m.backup_database(s, tmp_path / f'损坏{number}.db')
        with closing(sqlite3.connect(bad)) as conn, conn:
            conn.execute(change)
        with pytest.raises(ValueError):
            m.restore_database(s, bad)
        assert m.course_history(s, 'ml') == history
    assert not list(tmp_path.glob('*.before-restore-*'))
