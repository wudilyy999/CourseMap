"""统一接口、持久化共享与失效请求校验。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xuntu.application_service import ApplicationService
from xuntu.integration import BusinessError, BusinessGateway, mock_bundle


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix='xuntu_integration_')
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.sqlite3'
        self.bundle = mock_bundle(delay=0)
        self.service = ApplicationService(self.path, demo=True, modules=self.bundle)
        self.service.login('student', 'Demo12345!')

    def analyze(self):
        return self.service.analyze_job('Python 开发', 'Python SQL HTTP')

    def test_all_five_modules_full_flow_and_review(self):
        s = self.service
        job = self.analyze()
        self.assertEqual(len(job['knowledge_points']), 3)
        retrieved = s.search_materials('sql.ownership')
        self.assertEqual(retrieved['materials'][0]['id'], 'sql')
        self.assertIn('SQL', s.generate_lecture('sql', 'sql.ownership'))
        session = s.start_interview('基础', 3)
        for index in range(3):
            session = s.advance_interview(session, f'第{index + 1}题的思路与示例。')
        result = s.finish_interview(session)
        self.assertEqual(result['status'], '已完成')
        self.assertTrue(result['weak_points'])
        target = s.review_target(result['id'], result['weak_points'][0]['id'])
        self.assertEqual(target['job_id'], job['id'])
        self.assertEqual(target['course_id'], 'python')
        names = {name for name, _ in self.bundle.analyzer.calls}
        self.assertEqual(names, {'analyze_jd', 'search', 'generate', 'next_turn', 'evaluate'})
        self.assertEqual(s.finish_interview(session)['id'], result['id'])
        reopened = ApplicationService(self.path, modules=mock_bundle(delay=0))
        reopened.login('student', 'Demo12345!')
        self.assertEqual(reopened.job['knowledge_points'], job['knowledge_points'])
        self.assertEqual(reopened.get_interview_record(result['id'])['weak_points'], result['weak_points'])

    def test_gateway_empty_invalid_failed_timeout_for_every_module(self):
        for module in ('analyze_jd','search','generate','next_turn','evaluate'):
            for fault, code in (('empty','EMPTY_RESPONSE'),('invalid','INVALID_RESPONSE'),('failure','REQUEST_FAILED'),('timeout','TIMEOUT')):
                bundle = mock_bundle({module: fault}, delay=0)
                gateway = BusinessGateway(bundle)
                job = {'id': 'job1','title':'Python'}
                point = {'id':'python.exceptions','title':'异常处理','course_ids':['python']}
                functions = {
                    'analyze_jd': lambda: gateway.analyze('Python','Python'),
                    'search': lambda: gateway.search('Python',[point['id']],[]),
                    'generate': lambda: gateway.generate(job,point,[]),
                    'next_turn': lambda: gateway.next_turn(job,[point],[],0,1,'基础'),
                    'evaluate': lambda: gateway.evaluate(job,[point],[]),
                }
                with self.subTest(module=module, fault=fault):
                    if module == 'search' and fault == 'empty':
                        self.assertEqual(functions[module](), [])
                    else:
                        with self.assertRaises(BusinessError) as ctx:
                            functions[module]()
                        self.assertEqual(ctx.exception.code, code)

    def test_analysis_error_preserves_previous_shared_job(self):
        old = self.analyze()
        self.bundle.analyzer.faults['analyze_jd'] = 'invalid'
        with self.assertRaises(BusinessError):
            self.service.analyze_job('Changed', 'SQL')
        self.assertEqual(self.service.job['id'], old['id'])

    def test_search_empty_prevents_generator_and_preserves_lecture(self):
        self.analyze()
        lecture = self.service.generate_lecture('python')
        record = self.service.own_learning()[0]
        self.bundle.analyzer.faults['search'] = 'empty'
        before = sum(name == 'generate' for name, _ in self.bundle.analyzer.calls)
        with self.assertRaises(BusinessError) as error:
            self.service.generate_lecture('python')
        self.assertEqual(error.exception.code, 'NO_MATERIALS')
        self.assertEqual(self.service.get_learning_record(record['id'])['lecture'], lecture)
        self.assertEqual(sum(name == 'generate' for name, _ in self.bundle.analyzer.calls), before)

    def test_turn_failure_can_retry_without_duplicate_answer(self):
        self.analyze()
        session = self.service.start_interview('基础', 2)
        self.bundle.analyzer.faults['next_turn'] = 'failure'
        with self.assertRaises(BusinessError):
            self.service.advance_interview(session,'我的回答')
        self.assertEqual(self.service.get_interview_record(session['id'])['answers'], [])
        self.bundle.analyzer.faults.clear()
        session = self.service.advance_interview(session,'我的回答')
        self.assertEqual(session['answers'], ['我的回答'])
        self.assertEqual(len(session['questions']), 2)

    def test_evaluation_failure_retains_transcript_and_retry(self):
        self.analyze()
        session = self.service.start_interview('基础',1)
        session = self.service.advance_interview(session,'我的回答')
        self.bundle.analyzer.faults['evaluate'] = 'failure'
        with self.assertRaises(BusinessError):
            self.service.finish_interview(session)
        saved = self.service.get_interview_record(session['id'])
        self.assertEqual(saved['answers'], ['我的回答'])
        self.assertTrue(saved['evaluation_pending'])
        self.bundle.analyzer.faults.clear()
        self.assertTrue(self.service.finish_interview(saved)['weak_points'])

    def test_no_points_and_early_done(self):
        self.bundle.analyzer.faults['analyze_jd'] = 'no_points'
        self.analyze()
        with self.assertRaises(BusinessError):
            self.service.start_interview('基础', 1)
        self.bundle.analyzer.faults.clear()
        self.analyze()
        original = self.bundle.interview.next_turn
        self.bundle.interview.next_turn = lambda **kw: {'done': True, 'question': None}
        with self.assertRaises(BusinessError):
            self.service.start_interview('基础', 1)
        self.bundle.interview.next_turn = original

    def test_user_ownership_in_review(self):
        self.analyze()
        session = self.service.start_interview('基础',1)
        session = self.service.advance_interview(session,'我的回答')
        result = self.service.finish_interview(session)
        self.service.logout()
        self.service.login('admin','Admin12345!')
        with self.assertRaises(ValueError):
            self.service.review_target(result['id'], 'python.exceptions')

    def test_logout_or_relogin_while_request_running_discards_result(self):
        s = self.service
        old = self.analyze()
        original = self.bundle.analyzer.analyze_jd
        def changed_session(**kwargs):
            result = original(**kwargs)
            s.logout()
            s.login('student','Demo12345!')
            return result
        self.bundle.analyzer.analyze_jd = changed_session
        with self.assertRaises(BusinessError) as error:
            s.analyze_job('Different','Python')
        self.assertEqual(error.exception.code, 'STALE_CONTEXT')
        self.assertEqual(s.job['id'], old['id'])

    def test_changed_job_while_lecture_running_is_rejected(self):
        s = self.service
        self.analyze()
        original = self.bundle.generator.generate
        def changed_job(**kwargs):
            result = original(**kwargs)
            s.analyze_job('Other job','SQL')
            return result
        self.bundle.generator.generate = changed_job
        with self.assertRaises(BusinessError) as error:
            s.generate_lecture('python')
        self.assertEqual(error.exception.code, 'STALE_CONTEXT')
        self.assertEqual(s.own_learning(), [])

    def test_queued_request_cannot_adopt_new_login(self):
        s = self.service
        bound = s.bind_call(lambda: s.analyze_job('Python','Python'))
        s.logout()
        s.login('admin', 'Admin12345!')
        with self.assertRaises(BusinessError) as error:
            bound()
        self.assertEqual(error.exception.code, 'STALE_CONTEXT')
        self.assertIsNone(s.job)


if __name__ == '__main__':
    unittest.main()
