"""闭环服务：统一进度、证据核验、限定范围的 RAG 和输入回读。"""
from hashlib import sha256
import json

from .auth_service import Permission
from . import learning_progress, review_service


class LearningLoopMixin:
    def operation_log(self):
        self.require_admin()
        path = self.db.path.parent / 'coursemap.log'
        if not path.is_file():
            return '当前数据库目录尚无运行日志。请从 main.py 启动后执行操作。'
        with path.open('rb') as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 65536))
            content = stream.read().decode('utf-8', errors='replace')
        return '\n'.join(content.splitlines()[-200:])

    def learning_overview(self):
        stamp, job = self._stamp(), self.require_job()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY, job['id'])
            self._sync_attempts(conn, user['id'], job)
            return learning_progress.snapshot(conn, user['id'], job)

    def _sync_attempts(self, conn, uid, job):
        """兼容历史结果并使用稳定事件编号，不重复计数，不重算旧答卷。"""
        allowed = {p['id'] for p in job.get('knowledge_points', [])}
        for entity, payload in conn.execute(
                "SELECT entity_id,payload_json FROM business_artifacts WHERE user_id=? AND kind='interview'", (uid,)):
            native = json.loads(payload)
            if native.get('job_context', {}).get('id') != job['id']:
                continue
            time_row = conn.execute('SELECT created_at FROM interviews WHERE id=? AND user_id=?', (entity, uid)).fetchone()
            for detail in (native.get('evaluation') or {}).get('details', []):
                pid = detail.get('knowledge_point_id')
                if pid not in allowed:
                    continue
                missing = [r['criterion'] for r in detail.get('rubric', []) if r.get('turn') is None]
                learning_progress.record(conn, uid, job['id'], pid, 'attempt', score=detail['score'],
                    event_id=f'interview:{entity}:{pid}', occurred_at=time_row[0] if time_row else None,
                    payload={'source': '普通面试', 'reference': entity,
                    'mistakes': missing, 'critical_missing': any(r.get('critical') and r.get('turn') is None
                                                            for r in detail.get('rubric', []))})
        row = conn.execute('SELECT state_json FROM coach_states WHERE user_id=? AND job_id=?', (uid, job['id'])).fetchone()
        if not row:
            return
        from .engine.cases import load_cases
        from .config import ROOT
        bank = {c['id']: c for c in load_cases(ROOT)}
        for index, item in enumerate(json.loads(row[0]).get('history', [])):
            case = bank.get(item.get('case_id'))
            if not case or not item.get('answer') or case['point'] not in allowed:
                continue
            stage = item.get('stage', '')
            independent = stage == 'transfer' and bool(item.get('variant'))
            score = {'pass': 100, 'partial': 50, 'incorrect': 0, 'uncertain': None}.get(item.get('status'))
            learning_progress.record(conn, uid, job['id'], case['point'], 'retest' if independent else 'attempt', score=score,
                event_id=f"coach:{job['id']}:{index}:{item['case_id']}",
                occurred_at=item.get('date', '') + 'T00:00:00Z' if item.get('date') else None, payload={
                    'source': '情境面试', 'reference': item['case_id'], 'date': item.get('date'),
                    'time_precision': 'day',
                    'mistakes': item.get('mistakes', []), 'due': item.get('due', ''),
                    'independent': independent, 'stage': stage})

    def review_records(self):
        stamp, job = self._stamp(), self.require_job()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY, job['id'])
            return [dict(r) for r in conn.execute(
                'SELECT id,kind,point_id,mode,state,created_at FROM review_records WHERE user_id=? AND job_id=? ORDER BY rowid DESC',
                (user['id'], job['id']))]

    def review_record(self, record_id):
        stamp = self._stamp()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY)
            return review_service.load(conn, user['id'], record_id)

    def review_action(self, record_id, action, text='', note=''):
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.OWN_HISTORY)
            return review_service.revise(conn, user['id'], record_id, action, text, note)

    def search_knowledge(self, query, *, scope='all', course_id=None, point_id=None, imported_only=False):
        """范围必须显式选择，无结果时不静默扩大范围。"""
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
            raise ValueError('请输入 1～1000 字问题。')
        if scope not in ('all', 'course', 'point'):
            raise ValueError('未知检索范围。')
        job, catalog = self.require_job(), self.learning_catalog()
        if scope != 'all':
            if not course_id:
                raise ValueError('请先选择课程。')
            catalog = [c for c in catalog if c['id'] == course_id]
        if scope == 'point':
            self._linked_point(job, course_id, point_id)
        if imported_only:
            from .engine.course_links import imported_catalog
            catalog = imported_catalog(catalog, self.imported_documents())
        pages = self.gateway.search(query.strip(), [point_id] if scope == 'point' else [], catalog)
        from .engine.retrieval import select_chunks
        for page in pages:
            page['chunks'] = select_chunks(page, query.strip())
        return {'query': query.strip(), 'scope': scope, 'materials': pages,
                'status': 'found' if pages else 'no_evidence',
                'message': '仅在所选范围中查找；无结果时可手动切换到全部课程。'}

    def save_interview_draft(self, record_id, text):
        if not isinstance(text, str) or len(text) > 20000:
            raise ValueError('草稿最多 20000 字。')
        stamp = self._stamp()
        with self.db.transaction(write=True) as conn:
            user = self._guard(stamp, conn, Permission.INTERVIEW)
            native = self._interview_row(conn, user['id'], record_id)
            if native['status'] != '进行中':
                return
            key = f'draft:{record_id}'
            payload = {'text': text, 'answer_index': len(native['answers'])}
            learning_progress.record(conn, user['id'], native['job_id'], '', 'draft', event_id=key, payload=payload)
            conn.execute('UPDATE learning_events SET payload_json=? WHERE id=? AND user_id=?',
                (json.dumps(payload, ensure_ascii=False), key, user['id']))

    def interview_draft(self, record_id):
        stamp = self._stamp()
        with self.db.transaction() as conn:
            user = self._guard(stamp, conn, Permission.INTERVIEW)
            native = self._interview_row(conn, user['id'], record_id)
            row = conn.execute('SELECT payload_json FROM learning_events WHERE id=? AND user_id=?',
                               (f'draft:{record_id}', user['id'])).fetchone()
            payload = json.loads(row[0]) if row else {}
            return payload.get('text', '') if payload.get('answer_index') == len(native['answers']) else ''

    @staticmethod
    def input_receipt(text):
        """回读比对凭据；不声称已修复外部输入法或自动输入工具。"""
        return {'characters': len(text), 'sha256': sha256(text.encode()).hexdigest()}
