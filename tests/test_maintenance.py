"""本机备份、恢复、个人学习导出与维护 CLI。"""
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import maintain
from xuntu import maintenance
from xuntu.application_service import ApplicationService
from xuntu.auth_service import AuthenticationError, AuthService, PermissionDenied
from xuntu.integration import BusinessError, mock_bundle
from xuntu.maintenance import backup_database, export_learning, restore_database
from xuntu.sqlite_service import SQLiteService


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='xuntu_maintenance_')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / '工作库 #1.sqlite3'
        self.backup = self.root / '备份 #2.sqlite3'
        self.md = self.root / '学习.md'
        self.service = SQLiteService(self.db, demo=True)
        self.service.login('admin', 'Admin12345!')

    def seed_learning(self, marker):
        s = self.service
        job = s.analyze_job(marker + '岗位', marker + '旧 JD')
        record = s.open_course('python')
        interview = s.start_interview('基础', 3)
        with s.db.transaction(write=True) as conn:
            conn.execute('UPDATE learning_records SET content_snapshot=?, lecture=? WHERE id=?',
                         ('不导出正文', '冗余缓存', record['id']))
            for n in ('1', '2'):
                conn.execute('INSERT INTO point_lectures VALUES (?,?,?,?)',
                             (record['id'], 'python.' + n, marker + '讲义' + n, n))
                conn.execute('''INSERT INTO qa_messages(user_id,job_id,course_id,point_id,question,answer,created_at)
                                VALUES (?,?,?,?,?,?,?)''', (record['user_id'], job['id'], 'python', 'python.' + n,
                                                           marker + '疑问' + n, marker + '解答' + n, n))
            conn.execute('UPDATE interviews SET status=?,report=?,questions_json=?,answers_json=? WHERE id=?',
                         ('提前结束', marker + '面试反馈', json.dumps([marker + '面试题' + n for n in '123']),
                          json.dumps([marker + '作答' + n for n in '12']), interview['id']))
            conn.execute('INSERT INTO business_artifacts VALUES (?,?,?,?)',
                         (record['user_id'], 'analysis', job['id'],
                          json.dumps({'summary': marker + '分析摘要', 'private': '不导出内部字段'})))
        s.analyze_job(marker + '新岗位', marker + '新 JD')
        legacy = s.open_course('python')
        with s.db.transaction(write=True) as conn:
            conn.execute('UPDATE learning_records SET lecture=? WHERE id=?', (marker + '旧版讲义', legacy['id']))

    def test_export_is_scoped_even_for_admin_and_falls_back_per_record(self):
        s = self.service
        self.seed_learning('甲')
        s.login('student', 'Demo12345!')
        self.seed_learning('乙')
        for username, password, own, other in [('student', 'Demo12345!', '乙', '甲'),
                                               ('admin', 'Admin12345!', '甲', '乙')]:
            s.login(username, password)
            s.update_profile('不导出昵称', 15)
            dest = self.root / (own + '.md')
            self.assertEqual(export_learning(s, dest), dest)
            text = dest.read_text(encoding='utf-8')
            for item in ('旧 JD', '新 JD', '分析摘要', '讲义1', '讲义2', '旧版讲义', '面试反馈',
                         '面试题1', '面试题2', '面试题3', '作答1', '作答2', '疑问1', '解答1', '疑问2', '解答2'):
                self.assertEqual(text.count(own + item), 1)
            ordered = ('面试题1', '作答1', '面试题2', '作答2', '面试题3', '未回答', '面试反馈')
            offsets = [text.index(item) for item in ordered]
            self.assertEqual(offsets, sorted(offsets))
            for private in (other, username, password, 'pbkdf2_sha256', '不导出', '冗余缓存', s.job['id']):
                self.assertNotIn(private, text)
            self.assertLess(text.index('python.1'), text.index('python.2'))
            self.assertIn('## 问答历史', text)
            if os.name == 'posix':
                self.assertEqual(dest.stat().st_mode & 0o077, 0)

    def test_legacy_export_without_v2_tables(self):
        s = self.service
        s.analyze_job('旧岗位', '```\n![图片](https://example.invalid/)')
        s.generate_lecture('python')
        with s.db.transaction(write=True) as conn:
            conn.execute('DROP TABLE point_lectures')
            conn.execute('DROP TABLE qa_messages')
        text = export_learning(s, self.md).read_text(encoding='utf-8')
        self.assertIn('模拟讲义', text)
        self.assertIn('````text\n```\n![图片]', text)

    def test_authentication_permissions_and_stale_tasks(self):
        s = ApplicationService(self.db, modules=mock_bundle(delay=0))
        for operation in (backup_database, export_learning, restore_database):
            with self.assertRaises(AuthenticationError):
                operation(s, self.backup)
        s.login('admin', 'Admin12345!')
        queued = s.bind_call(lambda: export_learning(s, self.md))
        s.login('student', 'Demo12345!')
        with self.assertRaises(BusinessError):
            queued()
        for operation in (backup_database, restore_database):
            with self.assertRaises(PermissionDenied):
                operation(s, self.backup)
        self.service.update_user('student', 'user', False)
        with self.assertRaises(AuthenticationError):
            export_learning(s, self.md)
        self.assertFalse(self.md.exists())
        self.assertFalse(self.backup.exists())

    def test_recheck_at_publication_and_no_clobber_on_race(self):
        s = self.service

        def logout_during_export(conn, uid):
            yield '未完成'
            s.logout()

        with patch.object(maintenance, '_markdown', logout_during_export), self.assertRaises(AuthenticationError):
            export_learning(s, self.md)
        self.assertFalse(self.md.exists())
        s.login('admin', 'Admin12345!')

        def competing_file(conn, uid):
            self.md.write_text('先到的文件', encoding='utf-8')
            yield '后到的内容'

        with patch.object(maintenance, '_markdown', competing_file), self.assertRaises(ValueError):
            export_learning(s, self.md)
        self.assertEqual(self.md.read_text(encoding='utf-8'), '先到的文件')
        self.assertFalse(list(self.root.glob('.xuntu-*')))

    def test_wal_snapshot_restore_reauthentication_and_reversible_fallback(self):
        s = self.service
        other = AuthService(s.db)
        other.login('student', 'Demo12345!')
        with closing(sqlite3.connect(self.db)) as reader:
            self.assertEqual(reader.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            # 真正建立读快照，避免短连接关闭时 SQLite 自动回写并删除 WAL。
            reader.execute('BEGIN')
            reader.execute('SELECT count(*) FROM users').fetchone()
            self.seed_learning('快照')
            self.assertGreater(Path(str(self.db) + '-wal').stat().st_size, 0)
            self.assertEqual(backup_database(s, self.backup), self.backup)
            reader.rollback()
            snapshot = self.backup.read_bytes()
            if os.name == 'posix':
                self.assertEqual(self.backup.stat().st_mode & 0o077, 0)
            s.analyze_job('恢复前岗位', '恢复前 JD')
            s.register('late_user', 'LateUser123!', 'LateUser123!')
            fallback = restore_database(s, self.backup)
            self.assertIsNone(s.session)
            with self.assertRaises(AuthenticationError):
                _ = other.user
            self.assertEqual(self.backup.read_bytes(), snapshot)
            self.assertTrue(fallback.is_file())
            s.login('admin', 'Admin12345!')
            self.assertEqual(s.job['title'], '快照新岗位')
            self.assertNotIn('late_user', {u['username'] for u in s.list_users()})
            text = export_learning(s, self.md).read_text(encoding='utf-8')
            for item in ('快照讲义1', '快照讲义2', '快照疑问1', '快照解答2', '快照面试反馈'):
                self.assertIn(item, text)
            restore_database(s, fallback)
            s.login('admin', 'Admin12345!')
            self.assertEqual(s.job['title'], '恢复前岗位')
            s.login('late_user', 'LateUser123!')

    def test_refuse_overwrite_aliases_and_sqlite_sidecars(self):
        s = self.service
        missing = self.root / 'missing.db'
        link = self.root / 'link'
        link.symlink_to(missing)
        self.md.write_bytes(b'keep')
        original = self.db.read_bytes()
        for path in (self.db, self.md, link, self.root, Path(str(self.db) + '-wal')):
            for operation in (backup_database, export_learning):
                with self.assertRaises(ValueError):
                    operation(s, path)
        hardlink = self.root / 'hardlink'
        os.link(self.db, hardlink)
        for path in (self.db, hardlink, missing, link, self.root):
            with self.assertRaises(ValueError):
                restore_database(s, path)
        self.assertEqual(self.db.read_bytes(), original)
        self.assertEqual(self.md.read_bytes(), b'keep')
        self.assertFalse(missing.exists())

    def test_invalid_inputs_do_not_touch_working_database(self):
        s = self.service
        self.seed_learning('原有')
        backup_database(s, self.backup)
        original = self.db.read_bytes()
        bad = self.root / 'bad.db'
        for data in (b'', b'not a database', self.backup.read_bytes()[:-2048]):
            bad.write_bytes(data)
            with self.assertRaises(ValueError):
                restore_database(s, bad)
            self.assertEqual(self.db.read_bytes(), original)
        for sql in (
            'DROP TABLE point_lectures',
            'DROP TABLE qa_messages; CREATE TABLE qa_messages(id INTEGER PRIMARY KEY)',
            'CREATE TRIGGER extra AFTER INSERT ON jobs BEGIN DELETE FROM users; END',
            "UPDATE point_lectures SET learning_id='missing'",
            'UPDATE qa_messages SET user_id=2',
            'PRAGMA ignore_check_constraints=ON; UPDATE users SET font_size=0',
            "UPDATE users SET is_active=0 WHERE role='admin'",
            "UPDATE users SET password_hash='broken' WHERE role='admin'",
            "UPDATE jobs SET skills_json='broken'",
        ):
            with self.subTest(sql=sql):
                shutil.copyfile(self.backup, bad)
                with closing(sqlite3.connect(bad)) as conn:
                    conn.executescript('PRAGMA foreign_keys=OFF; ' + sql)
                with self.assertRaises(ValueError):
                    restore_database(s, bad)
                self.assertEqual(self.db.read_bytes(), original)
        self.assertFalse(list(self.root.glob('*.before-restore-*')))

    def test_injected_failure_rolls_back_all_rows(self):
        s = self.service
        backup_database(s, self.backup)
        self.seed_learning('当前')
        replace = maintenance._replace_rows

        def fail_after_copy(conn, tables):
            replace(conn, tables)
            self.assertEqual(conn.execute('SELECT count(*) FROM jobs').fetchone()[0], 0)
            raise sqlite3.OperationalError('injected')

        with patch.object(maintenance, '_replace_rows', fail_after_copy), self.assertRaises(ValueError):
            restore_database(s, self.backup)
        self.assertEqual(s.job['title'], '当前新岗位')
        self.assertIn('当前讲义2', export_learning(s, self.md).read_text(encoding='utf-8'))
        self.assertEqual(len(list(self.root.glob('*.before-restore-*'))), 1)

    def test_cli_password_prompt_confirmation_and_no_database_initialization(self):
        args = ['--db', str(self.db)]
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch('maintain.getpass', return_value='Admin12345!') as prompt:
            missing = self.root / 'missing.db'
            with self.assertRaises(SystemExit):
                maintain.main(['--db', str(missing), 'backup', str(self.backup)])
            self.assertFalse(missing.exists())
            with self.assertRaises(SystemExit):
                maintain.main(args + ['restore', str(self.backup)])
            prompt.assert_not_called()
            self.md.write_bytes(b'not sqlite')
            with self.assertRaises(SystemExit):
                maintain.main(['--db', str(self.md), 'backup', str(self.backup)])
            self.assertEqual(self.md.read_bytes(), b'not sqlite')
            self.md.unlink()
            maintain.main(args + ['backup', str(self.backup)])
            maintain.main(args + ['restore', str(self.backup), '--confirm'])
            prompt.return_value = 'Demo12345!'
            maintain.main(['export', str(self.md), '--username', 'student'] + args)
        self.assertTrue(self.md.is_file())
        self.assertIn('重新登录', output.getvalue())
        self.assertNotIn('Admin12345!', output.getvalue())
        self.assertNotIn('Demo12345!', output.getvalue())
