"""用网关传递真实的 Turn 格式，并验证评价能在应用服务中保存和回跳。"""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xuntu.application_service import ApplicationService
from xuntu.engine.interview import InterviewEngine
from xuntu.engine.topics import TOPICS
from xuntu.integration import BusinessError, BusinessGateway, mock_bundle


SQL = 'sql.ownership'
GOOD_SQL = ('从当前登录会话读取用户 ID，以 SELECT * FROM learning WHERE user_id = ? '
            'ORDER BY created_at DESC LIMIT 10 做参数化查询，用该 ID 绑定查询参数，不接受客户端传入其他用户 ID。')

# 每例给出题干应涉及的场景，以及一种可行的解法。
CASES = {
    'python.collections': ('访问', '用字典按插入顺序保留 ID，counts[cid] = counts.get(cid, 0) + 1。'),
    'python.exceptions': ('整数', 'try: n = int(text)\nexcept ValueError: 提示重新输入。'),
    'python.functions': ('大文件', '用 yield 按需返回每一行，下次 next(it) 从上次位置继续。'),
    SQL: ('learning', GOOD_SQL),
    'sql.join': ('users', 'SELECT u.id, COUNT(l.id) FROM users u LEFT JOIN learning l ON u.id=l.user_id GROUP BY u.id'),
    'sql.index': ('索引', '建立联合索引 (user_id, created_at DESC)，用 EXPLAIN 查看计划，代价是写入开销。'),
    'sql.transaction': ('转账', '开启事务后对账户加行锁，两步都成功再提交，失败回滚。'),
    'sql.normalization': ('选课', '违反 2NF，拆成课程表(课号,课程名)和选课表，选课表的课号作外键。'),
    'http.rest': ('HTTP', 'POST /learning，成功返回 201，字段错误 422，未登录 401。'),
    'http.async': ('界面', '在 QThread 中请求，设置连接超时，只对暂时性错误做有限的指数退避重试。'),
    'ml.svm': ('SVM', '最大化间隔，边界由支持向量决定，非线性问题用 RBF 核函数。'),
    'ml.evaluation': ('正例', '类别不平衡，全判负也有 99%，看召回率 TP/(TP+FN) 和精确率 TP/(TP+FP)。'),
    'ml.overfit': ('验证集', '过拟合。每一折只在训练集拟合标准化器，尝试正则化。'),
    'ml.regression': ('梯度下降', '最小化 MSE，沿负梯度方向更新，步长过大可能振荡发散。'),
    'data.cleaning': ('Pandas', 'pd.to_datetime(s, errors="coerce") 后 dropna，然后按时间升序，按用户去重保留最后一行。'),
    'data.visualization': ('趋势', '用折线图展示变化，用条形图做排名，数值轴从零开始。'),
}


def points(*ids):
    return [{'id': pid, 'title': TOPICS[pid][0], 'course_ids': [pid.split('.')[0]]} for pid in ids]


def turn(question, answer):
    return {'question_id': question['id'], 'question': question['text'],
            'knowledge_point_id': question['knowledge_point_id'], 'answer': answer}


class InterviewTests(unittest.TestCase):
    def setUp(self):
        engine = InterviewEngine()
        self.modules = replace(mock_bundle(delay=0), interview=engine, evaluator=engine)
        self.gateway = BusinessGateway(self.modules)
        self.sql = points(SQL)

    def ask(self, selected, history, limit=3):
        result = self.gateway.next_turn({}, selected, history, len(history), limit, '基础')
        self.assertFalse(result['done'])
        return result['question']

    def test_all_topics_have_distinct_cases_probes_and_answer_based_rubrics(self):
        self.assertEqual(set(CASES), set(TOPICS))
        prompts = set()
        for pid, (scene, answer) in CASES.items():
            with self.subTest(pid=pid):
                selected = points(pid)
                question = self.ask(selected, [])
                self.assertEqual(question['knowledge_point_id'], pid)
                self.assertIn(scene, question['text'])
                weak = [turn(question, '不会')]
                strong = [turn(question, answer)]
                probe = self.ask(selected, weak)
                extension = self.ask(selected, strong)
                self.assertIn('追问', probe['text'])
                self.assertEqual(probe['knowledge_point_id'], pid)
                for q in (question, probe, extension):
                    self.assertNotIn(q['text'], prompts)
                    prompts.add(q['text'])
                low = self.gateway.evaluate({}, selected, weak)
                high = self.gateway.evaluate({}, selected, strong)
                self.assertEqual(low['score'], 0)
                self.assertEqual(low['weak_point_ids'], [pid])
                self.assertEqual(high['score'], 100, high['markdown'])
                self.assertEqual(high['weak_point_ids'], [])

    def test_sql_explains_the_difference_and_adapts_follow_up(self):
        question = self.ask(self.sql, [])
        weak = [turn(question, '不会')]
        partial = [turn(question, '从当前登录会话读取用户 ID。')]
        good = [turn(question, GOOD_SQL)]
        low, mid, high = [self.gateway.evaluate({}, self.sql, t) for t in (weak, partial, good)]
        self.assertLess(low['score'], mid['score'])
        self.assertLess(mid['score'], high['score'])
        self.assertIn('改进建议', low['markdown'])
        self.assertIn('WHERE user_id = ?', low['markdown'])
        self.assertIn('命中 5/5', high['markdown'])
        self.assertNotEqual(low['summary'], high['summary'])
        self.assertIn('来源', self.ask(self.sql, weak)['text'])
        self.assertIn('WHERE', self.ask(self.sql, partial)['text'])
        extra = self.ask(self.sql, good)
        self.assertIn('时间戳', extra['text'])
        missed = self.gateway.evaluate({}, self.sql, good + [turn(extra, '不会')])
        solved = self.gateway.evaluate({}, self.sql, good + [turn(extra, '再按主键降序排列。')])
        self.assertLess(missed['score'], solved['score'])

    def test_sql_missing_critical_evidence_cannot_be_offset_by_sorting(self):
        question = self.ask(self.sql, [])
        for answer in (GOOD_SQL.replace('不接受', '接受'),
                       GOOD_SQL.replace('做参数化查询，用该 ID 绑定查询参数', '不做参数化查询，直接拼接')):
            with self.subTest(answer=answer):
                result = self.gateway.evaluate({}, self.sql, [turn(question, answer)])
                self.assertEqual(result['weak_point_ids'], [SQL])
                self.assertLess(result['score'], 100)
                self.assertIn('关键项', result['markdown'])

    def test_sql_accepts_equivalent_formatting_but_checks_order_and_limit(self):
        question = self.ask(self.sql, [])
        answer = GOOD_SQL.lower().replace('user_id = ?', 'user_id=:uid').replace('order by', 'order\n by')
        high = self.gateway.evaluate({}, self.sql, [turn(question, answer)])
        self.assertEqual(high['score'], 100)
        for wrong in (answer.replace('desc', 'asc'), answer.replace('limit 10', 'limit 100')):
            result = self.gateway.evaluate({}, self.sql, [turn(question, wrong)])
            self.assertLess(result['score'], high['score'])
            self.assertIn('最近', self.ask(self.sql, [turn(question, wrong)])['text'])

    def test_follow_up_can_fill_gaps_without_rewarding_repetition(self):
        q = self.ask(self.sql, [])
        first = turn(q, '从登录会话中取用户 ID。')
        second = self.ask(self.sql, [first])
        repeated = turn(second, first['answer'] * 30)
        report = self.gateway.evaluate({}, self.sql, [first, repeated])
        self.assertEqual(report['score'], self.gateway.evaluate({}, self.sql, [first])['score'])
        self.assertEqual(report['weak_point_ids'], [SQL])
        rest = turn(second, GOOD_SQL.split('，', 1)[1])
        complete = self.gateway.evaluate({}, self.sql, [first, rest])
        self.assertEqual(complete['weak_point_ids'], [])
        self.assertEqual(complete['score'], 100)
        self.assertEqual({r['turn'] for r in complete['details'][0]['rubric']}, {1, 2})

    def test_rounds_are_replayable_and_stop_when_probes_are_exhausted(self):
        history = []
        for i in range(10):
            before = deepcopy(history)
            kwargs = dict(job={}, knowledge_points=self.sql, history=history, turn_index=i,
                          max_turns=10, difficulty='基础', timeout=1)
            result = self.modules.interview.next_turn(**kwargs)
            self.assertEqual(result, InterviewEngine().next_turn(**kwargs))
            self.assertEqual(history, before)
            if result['done']:
                self.assertIsNone(result['question'])
                break
            history.append(turn(result['question'], '不会'))
        self.assertTrue(result['done'])
        self.assertGreaterEqual(len(history), 3)
        self.assertEqual(len(history), len({t['question_id'] for t in history}))
        self.assertEqual(len(history), len({t['question'] for t in history}))
        self.assertEqual(self.gateway.next_turn({}, self.sql, history[:2], 2, 2, '基础'),
                         {'done': True, 'question': None})

    def test_early_finish_unrelated_turns_and_question_echo(self):
        self.assertTrue(self.gateway.next_turn({}, [], [], 0, 3, '基础')['done'])
        other = turn(self.ask(points('sql.join'), []), GOOD_SQL)
        for history in ([], [other]):
            report = self.gateway.evaluate({}, self.sql, history)
            self.assertIsNone(report['score'])
            self.assertEqual(report['weak_point_ids'], [])
        q = self.ask(self.sql, [])
        echo = turn(q, q['text'] + ' 不会')
        self.assertEqual(self.gateway.evaluate({}, self.sql, [echo])['score'], 0)

    def test_timeout_is_translated_by_gateway(self):
        gateway = BusinessGateway(self.modules, timeout=0)
        with self.assertRaises(BusinessError) as ask:
            gateway.next_turn({}, self.sql, [], 0, 1, '基础')
        with self.assertRaises(BusinessError) as evaluate:
            gateway.evaluate({}, self.sql, [])
        self.assertEqual(ask.exception.code, 'TIMEOUT')
        self.assertEqual(evaluate.exception.code, 'TIMEOUT')

    def test_application_service_history_persistence_and_review(self):
        with TemporaryDirectory() as root:
            service = ApplicationService(Path(root) / 'local.sqlite3', demo=True, modules=self.modules)
            service.login('student', 'Demo12345!')
            service.analyze_job('后端开发', 'SQL HTTP')
            session = service.start_interview('基础', 3)
            for answer in ('不会', '只知道要从登录会话获取用户 ID', CASES['http.async'][1]):
                session = service.advance_interview(session, answer)
            self.assertEqual([q['knowledge_point_id'] for q in session['question_meta']], [SQL, SQL, 'http.async'])
            result = service.finish_interview(session)
            saved = service.get_interview_record(result['id'])
            self.assertEqual(saved['report'], result['evaluation']['markdown'])
            self.assertEqual(saved['evaluation']['weak_point_ids'], [SQL])
            self.assertEqual(saved['evaluation']['score'], 60)
            self.assertEqual(service.review_target(result['id'], SQL)['course_id'], 'sql')
