"""工作台快照、会话与岗位隔离、旧版升级和维护回归；仅访问临时库。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from threading import Barrier

import pytest

from maintain import _ExistingDatabase
from xuntu import coach_store
from xuntu.application_service import ApplicationService
from xuntu.auth_service import AuthenticationError, AuthService
from xuntu.config import Settings
from xuntu.integration import BusinessError, mock_bundle
from xuntu.maintenance import backup_database, export_learning, restore_database


def _open(path, demo=False):
    service = ApplicationService(path, demo=demo, modules=mock_bundle(delay=0), settings=Settings())
    service.login('admin', 'Admin12345!')
    return service


@pytest.fixture
def service(tmp_path):
    s = _open(tmp_path / '工作库.sqlite3', demo=True)
    s.analyze_job('数据实习', '使用 Python 和 SQL')
    return s


def _state(marker='甲'):
    return {'role': 'data', 'days': 7, 'minutes': 30, 'ui': {'draft': '不导出草稿', 'tags': [True, None, 1.5]},
            'history': [{'case_id': 'sql-1', 'title': '去重统计', 'question': '如何统计人数？',
                         'answer': marker + '的回答\n```\n![图](https://example.invalid)',
                         'stage': 'retry', 'status': 'partial', 'feedback': marker + '的反馈',
                         'mistakes': ['遗漏空值', '未按用户去重'], 'date': '2026-12-20', 'due': '2026-12-21',
                         'agent': {'mode': '离线策略', 'suggestion': marker + '的建议',
                                   'trace': ['查阅资料', '选取变式'], 'details': '不导出内部信息'}}]}


def test_demo_restart_and_snapshot_replacement(service):
    s, job = service, service.job['id']
    assert isinstance(job, str) and coach_store.load(s, job) == {}
    state = _state()
    assert s.bind_call(lambda: coach_store.save(s, job, state, expected={}))() is None
    state['history'].clear()
    reopened = _open(s.db.path)
    assert reopened.analyze_job('数据实习', '使用 Python 和 SQL')['id'] == job
    assert coach_store.load(reopened, job) == _state()
    coach_store.save(reopened, job, {'minutes': 15}, expected=dict(reversed(_state().items())))
    assert coach_store.load(s, job) == {'minutes': 15}
    coach_store.save(s, job, {'role': 'web'})
    assert coach_store.load(reopened, job) == {'role': 'web'}


def test_expected_conflict_between_writers_and_after_clear(service):
    s, job = service, service.job['id']
    barrier = Barrier(2)

    def write(value):
        barrier.wait(timeout=5)
        try:
            coach_store.save(s, job, {'winner': value}, expected={})
        except ValueError as exc:
            assert '刷新' in str(exc)
            return None
        return value

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ['A', 'B']))
    assert results.count(None) == 1
    saved = coach_store.load(s, job)
    assert saved == {'winner': next(v for v in results if v)}
    with pytest.raises(ValueError, match='刷新'):
        coach_store.save(s, job, _state(), expected={})
    assert coach_store.load(s, job) == saved
    assert coach_store.clear(s, job) is None
    coach_store.clear(s, job)
    with pytest.raises(ValueError, match='刷新'):
        coach_store.save(s, job, _state(), expected=saved)
    assert coach_store.load(s, job) == {}
    with s.db.transaction() as conn:
        assert conn.execute('SELECT count(*) FROM coach_states').fetchone()[0] == 0


def test_session_and_job_guards_apply_to_all_operations(service):
    s, job = service, service.job['id']
    coach_store.save(s, job, _state())
    actions = (coach_store.load, coach_store.clear, lambda svc, jid: coach_store.save(svc, jid, {}))
    for action in actions:
        for bad in (None, '', '  ', 0, 1, 'missing'):
            with pytest.raises(ValueError):
                action(s, bad)
    queued = [s.bind_call(lambda fn=fn: fn(s, job)) for fn in actions]
    s.logout()
    for action in actions:
        with pytest.raises(AuthenticationError):
            action(s, job)
    s.login('admin', 'Admin12345!')
    for call in queued:
        with pytest.raises(BusinessError, match='登录状态'):
            call()
    assert coach_store.load(s, job) == _state()
    queued = [s.bind_call(lambda fn=fn: fn(s, job)) for fn in actions]
    new = s.analyze_job('开发实习', '使用 Python')['id']
    for call in queued:
        with pytest.raises(BusinessError, match='目标岗位'):
            call()
    assert coach_store.load(s, new) == {}
    coach_store.save(s, new, _state('乙'))
    queued_clear = s.bind_call(lambda: coach_store.clear(s, new))
    s.login('student', 'Demo12345!')
    own = s.analyze_job('开发实习', '使用 Python')['id']
    with pytest.raises(BusinessError, match='登录状态'):
        queued_clear()
    for action in actions:
        with pytest.raises(BusinessError):
            action(s, new)
    with pytest.raises(sqlite3.IntegrityError), s.db.transaction(write=True) as conn:
        conn.execute('UPDATE coach_states SET user_id=? WHERE job_id=?', (s.session.user_id, new))
    coach_store.save(s, own, _state('丙'))
    s.login('admin', 'Admin12345!')
    assert coach_store.load(s, new) == _state('乙')
    coach_store.clear(s, new)
    assert s.job['id'] == new
    with s.db.transaction() as conn:
        assert {r[0] for r in conn.execute('SELECT job_id FROM coach_states')} == {job, own}
    s.login('student', 'Demo12345!')
    assert coach_store.load(s, own) == _state('丙')


def test_invalid_payload_never_replaces_progress(service):
    s, job = service, service.job['id']
    coach_store.save(s, job, _state())
    for bad in ([], {'history': {}}, {'history': [1]}, {'history': [{'mistakes': '错误'}]},
                {'history': [{'agent': {'trace': [1]}}]}, {'ui': {'api_key': 'not-a-real-key'}},
                {'extra': float('nan')}, {'extra': object()}):
        with pytest.raises(ValueError):
            coach_store.save(s, job, bad)
    assert coach_store.load(s, job) == _state()


def test_export_all_own_jobs_and_agent_but_not_internal_fields(service, tmp_path):
    s = service
    coach_store.save(s, s.job['id'], _state())
    new = s.analyze_job('新岗位', 'SQL')['id']
    coach_store.save(s, new, {'history': [{'stage': 'transfer', 'status': 'pass', 'answer': '新岗位作答', 'due': ''}]})
    s.login('student', 'Demo12345!')
    other = s.analyze_job('学生岗位', 'SQL')['id']
    coach_store.save(s, other, _state('乙'))
    student = export_learning(s, tmp_path / '学生.md').read_text(encoding='utf-8')
    assert '乙的建议' in student and '甲的建议' not in student and '新岗位作答' not in student
    s.login('admin', 'Admin12345!')
    admin = export_learning(s, tmp_path / '管理员.md').read_text(encoding='utf-8')
    for item in ('Agent 工作台', 'data', '7 天', '30 分钟', '去重统计', 'sql-1', '如何统计人数？', '甲的回答',
                 '提示后修正', '待补充', '甲的反馈', '遗漏空值', '未按用户去重', '2026-12-20', '2026-12-21',
                 '离线策略', '甲的建议', '查阅资料', '选取变式', '换题复测', '通过', '新岗位作答', '````text'):
        assert item in admin
    assert admin.index('查阅资料') < admin.index('选取变式') < admin.index('新岗位作答')
    assert not any(text in admin for text in ('乙的回答', '乙的建议', '不导出', new, other))


def test_upgrade_and_restore_legacy_snapshot_with_reversible_fallback(service, tmp_path):
    s, job = service, service.job
    with s.db.transaction(write=True) as conn:
        conn.execute('DROP TABLE coach_states')
    cli = AuthService(_ExistingDatabase(s.db.path))
    cli.login('admin', 'Admin12345!')
    legacy = backup_database(cli, tmp_path / '上一版.sqlite3')
    original = legacy.read_bytes()
    assert '数据实习' in export_learning(cli, tmp_path / '旧版.md').read_text(encoding='utf-8')
    s = _open(s.db.path)
    assert s.job == job and coach_store.load(s, job['id']) == {}
    coach_store.save(s, job['id'], _state())
    fallback = restore_database(s, legacy)
    assert s.session is None and original == legacy.read_bytes()
    s.login('admin', 'Admin12345!')
    assert s.job == job and coach_store.load(s, job['id']) == {}
    restore_database(s, fallback)
    s.login('admin', 'Admin12345!')
    assert coach_store.load(s, job['id']) == _state()


def test_cli_can_restore_new_snapshot_into_unmigrated_database(service, tmp_path):
    s, job = service, service.job['id']
    coach_store.save(s, job, _state())
    backup = backup_database(s, tmp_path / '完整.sqlite3')
    with s.db.transaction(write=True) as conn:
        conn.execute('DROP TABLE coach_states')
    cli = AuthService(_ExistingDatabase(s.db.path))
    cli.login('admin', 'Admin12345!')
    restore_database(cli, backup)
    with pytest.raises(AuthenticationError):
        coach_store.load(s, job)
    s.login('admin', 'Admin12345!')
    assert coach_store.load(s, job) == _state()


def test_corrupt_snapshot_rejected_before_restore_or_publication(service, tmp_path):
    s, job = service, service.job['id']
    coach_store.save(s, job, _state())
    backup = backup_database(s, tmp_path / '损坏.sqlite3')
    for statement in ("UPDATE coach_states SET state_json='[]'", "UPDATE coach_states SET state_json='not json'",
                      "UPDATE coach_states SET state_json='{}', job_id='missing'",
                      'DROP TABLE coach_states; CREATE TABLE coach_states(state_json TEXT)'):
        with closing(sqlite3.connect(backup)) as conn:
            conn.executescript('PRAGMA foreign_keys=OFF; ' + statement)
        with pytest.raises(ValueError):
            restore_database(s, backup)
        assert coach_store.load(s, job) == _state()
    assert not list(tmp_path.glob('*.before-restore-*'))
    with s.db.transaction(write=True) as conn:
        conn.execute("UPDATE coach_states SET state_json='null'")
    with pytest.raises(ValueError):
        coach_store.load(s, job)
    for action in (export_learning, backup_database):
        with pytest.raises(ValueError):
            action(s, tmp_path / '拒绝导出')
        assert not (tmp_path / '拒绝导出').exists()
