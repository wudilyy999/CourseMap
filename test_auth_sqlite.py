"""运行：python -m unittest -v test_auth_sqlite。使用临时库，不改动实际账号。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from xuntu.auth_service import AuthService, AuthenticationError, Permission, PermissionDenied
from xuntu.database import Database
from xuntu.security import hash_password, verify_password
from xuntu.sqlite_service import SQLiteService


class AuthSQLiteTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix="xuntu_auth_test_")
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "test.sqlite3"
        self.service = SQLiteService(self.path)
        self.service.bootstrap_admin("owner", "OwnerPass123!")
        self.service.register("alice", "AlicePass123!", "AlicePass123!")
        self.service.register("bob", "BobPassword123!", "BobPassword123!")

    def test_password_hash_and_public_user(self):
        first, second = hash_password("SamePassword123!"), hash_password("SamePassword123!")
        self.assertNotEqual(first, second)
        self.assertTrue(verify_password("SamePassword123!", first))
        self.assertFalse(verify_password("WrongPassword123!", first))
        self.assertFalse(verify_password("SamePassword123!", "broken"))
        user = self.service.login("ALICE", "AlicePass123!")
        self.assertEqual(user["role"], "user")
        self.assertNotIn("password_hash", user)
        with self.service.db.transaction() as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
        self.assertNotIn("AlicePass123!", stored)
        self.assertTrue(stored.startswith("pbkdf2_sha256$600000$"))

    def test_duplicate_and_input_validation(self):
        with self.assertRaisesRegex(ValueError, "已存在"):
            self.service.register(" ALICE ", "OtherPassword123!", "OtherPassword123!")
        for username, password, confirmation in (("bad'name", "Password123", "Password123"),
                                                  ("valid", "short", "short"),
                                                  ("valid", "Password123", "different")):
            with self.assertRaises(ValueError):
                self.service.register(username, password, confirmation)
        with self.assertRaises(AuthenticationError):
            self.service.login("' OR 1=1 --", "AlicePass123!")
        with self.assertRaises(AuthenticationError):
            self.service.login("alice", "WrongPassword123!")
        self.assertIsNone(self.service.current_user)

    def test_concurrent_duplicate_registration(self):
        def register():
            auth = AuthService(Database(self.path))
            try:
                auth.register("concurrent", "Password123!", "Password123!")
                return "created"
            except ValueError:
                return "duplicate"
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: register(), range(2)))
        self.assertCountEqual(results, ["created", "duplicate"])

    def test_user_cannot_escalate_or_manage(self):
        user = self.service.login("alice", "AlicePass123!")
        user["role"] = "admin"  # 改 UI 拿到的字典不能提权。
        self.assertFalse(self.service.can(Permission.MANAGE_USERS))
        for action in (self.service.list_users, self.service.admin_courses,
                       lambda: self.service.update_user("bob", "admin", True),
                       lambda: self.service.save_course(None, "x", "x", "# x", True)):
            with self.assertRaises(PermissionDenied):
                action()

    def test_own_records_and_spoofed_interview(self):
        s = self.service
        s.login("alice", "AlicePass123!")
        s.analyze_job("Python", "Python SQL HTTP")
        learning = s.open_course("python")
        s.complete_course("python")
        interview = s.start_interview("基础", 1)
        interview["answers"] = ["使用参数查询，并检查当前用户。"]
        saved = s.finish_interview(interview)
        s.login("bob", "BobPassword123!")
        self.assertEqual(s.own_learning(), [])
        self.assertEqual(s.own_interviews(), [])
        for action in (lambda: s.get_learning_record(learning["id"]),
                       lambda: s.get_interview_record(saved["id"]),
                       lambda: s.finish_interview(dict(saved, user_id=s.user["id"]))):
            with self.assertRaisesRegex(ValueError, "无权"):
                action()
        s.login("owner", "OwnerPass123!")
        self.assertEqual(s.own_learning(), [], "管理员也没有隐式的私人记录读取权限")

    def test_foreign_keys_reject_cross_user_job(self):
        s = self.service
        s.login("alice", "AlicePass123!")
        job = s.analyze_job("Python", "Python")
        s.login("bob", "BobPassword123!")
        with self.assertRaises(sqlite3.IntegrityError):
            with s.db.transaction(write=True) as conn:
                conn.execute("INSERT INTO learning_records(id,user_id,job_id,course_id,title_snapshot,content_snapshot,last_accessed_at) "
                             "VALUES ('invalid', ?, ?, 'python', 'x', 'x', 'now')", (s.user["id"], job["id"]))

    def test_persistence_and_idempotent_finish(self):
        s = self.service
        s.login("alice", "AlicePass123!")
        s.analyze_job("Python", "Python")
        record = s.open_course("python")
        s.generate_lecture("python")
        s.complete_course("python")
        interview = s.start_interview("基础", 1)
        interview["answers"] = ["我的项目示例。"]
        s.finish_interview(interview)
        s.finish_interview(interview)
        reopened = SQLiteService(self.path)
        self.assertIsNone(reopened.current_user)
        reopened.login("alice", "AlicePass123!")
        self.assertEqual(reopened.get_learning_record(record["id"])["status"], "已完成")
        self.assertEqual(len(reopened.own_interviews()), 1)

    def test_role_changes_and_disabled_session(self):
        admin = self.service
        admin.login("owner", "OwnerPass123!")
        admin.update_user("alice", "admin", True)
        alice = AuthService(Database(self.path))
        self.assertEqual(alice.login("alice", "AlicePass123!")["role"], "admin")
        self.assertTrue(alice.can(Permission.MANAGE_USERS))
        admin.update_user("alice", "user", True)
        self.assertFalse(alice.can(Permission.MANAGE_USERS))
        admin.update_user("alice", "user", False)
        admin.update_user("alice", "user", True)
        with self.assertRaises(AuthenticationError):
            _ = alice.user  # 停用后再启用也不能复活旧会话。
        self.assertIsNone(alice.current_user)
        admin.update_user("bob", "user", False)
        with self.assertRaisesRegex(AuthenticationError, "停用"):
            alice.login("bob", "BobPassword123!")

    def test_last_admin_and_bootstrap(self):
        self.service.login("owner", "OwnerPass123!")
        with self.assertRaisesRegex(ValueError, "至少"):
            self.service.update_user("owner", "user", True)
        with self.assertRaisesRegex(ValueError, "初始化"):
            self.service.bootstrap_admin("another", "Password123!")

    def test_change_password_and_logout(self):
        s = self.service
        s.login("alice", "AlicePass123!")
        old_session = AuthService(Database(self.path))
        old_session.login("alice", "AlicePass123!")
        with self.assertRaisesRegex(ValueError, "当前密码"):
            s.change_password("WrongPassword123", "NewPassword123!", "NewPassword123!")
        s.change_password("AlicePass123!", "NewPassword123!", "NewPassword123!")
        self.assertEqual(s.user["username"], "alice")
        with self.assertRaises(AuthenticationError):
            _ = old_session.user
        s.logout()
        with self.assertRaises(AuthenticationError):
            s.own_learning()
        with self.assertRaises(AuthenticationError):
            s.login("alice", "AlicePass123!")
        s.login("alice", "NewPassword123!")


if __name__ == "__main__":
    unittest.main()
