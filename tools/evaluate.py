"""重放真实本机流水线，用冻结的构造题评估检索、分类与面试。无需 GUI 或网络。"""
from datetime import datetime
import json
from pathlib import Path
import platform
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
from xuntu.application_service import ApplicationService
from xuntu.config import Settings
from xuntu.engine.topics import TOPICS
from xuntu.integration import BusinessError
from tools.build_courses import PAGE_MAP

# 各知识点一个自由问题和一个不在 train.json 的改写；不是外部用户测试或随机抽样。
CASES = {
    'python.collections': ('字典和列表怎么选？', '用键值对统计访问次数'),
    'python.exceptions': ('如何捕获 ValueError？', '输入格式不合法时如何捕获运行时错误'),
    'python.functions': ('yield 返回后会怎样？', '按需逐行读取大文件'),
    'sql.ownership': ('参数化查询如何限制记录归属？', '查询当前账号的最近十条记录'),
    'sql.join': ('LEFT JOIN 没有匹配时会怎样？', '按客户分组汇总订单金额'),
    'sql.index': ('为什么索引没有加速慢查询？', '用执行计划排查全表扫描'),
    'sql.transaction': ('事务隔离怎么避免脏读？', '发生转账失败时应全部回滚'),
    'sql.normalization': ('第三范式和传递依赖的关系', '分解关系表来去除传递依赖'),
    'http.rest': ('REST API 接口如何设计？', '为资源请求返回正确的状态码'),
    'http.async': ('请求超时应该怎么重试？', '减少网络等待对主线程的阻塞'),
    'ml.svm': ('SVM 里的支持向量是什么？', '如何构建一个最优超平面'),
    'ml.evaluation': ('精确率和召回率有什么区别？', '比较误报和漏报对业务的影响'),
    'ml.overfit': ('交叉验证能解决过拟合吗？', '提高模型在新样本上的泛化能力'),
    'ml.regression': ('梯度下降如何优化均方误差？', '更新参数以降低预测误差平方和'),
    'data.cleaning': ('如何处理缺失值与重复行？', '识别并清除表格中的重复行'),
    'data.visualization': ('什么时候用折线图展示趋势？', '绘制散点图来表示两个变量的关系'),
}
IRRELEVANT = ['今天中午吃什么？', '明天会下雨吗？', '商务英语口语教学', '办理出差报销', '剪辑短视频和摄影', '音乐节门票']
JDS = [
    'Proficient in Python, SVM and machine learning. Train and evaluate classification models.',
    'Use support vector machines (SVM) to classify data.', '今天中午吃什么？', 'Python experience is a plus.',
    '男性优先，要求熟悉 SQL，掌握 Python。', '负责按客户汇总金额',
]
STRONG = ('从当前登录会话读取用户 ID，以 SELECT * FROM learning WHERE user_id = ? ORDER BY created_at DESC LIMIT 10 '
          '做参数化查询，用该 ID 绑定查询参数，不接受客户端传入其他用户 ID。')


def run():
    out = {'at': datetime.now().astimezone().isoformat(timespec='seconds'), 'python': platform.python_version(),
           'os': platform.system() + ' ' + platform.machine(), 'scope': '构造题；实际读取随包课件；无外部模型'}
    with TemporaryDirectory() as folder:
        db = Path(folder) / 'evaluation.sqlite3'
        t0 = perf_counter()
        service = ApplicationService(db, settings=Settings(), demo=True)
        out['setup_ms'] = round((perf_counter() - t0) * 1000, 2)
        service.login('student', 'Demo12345!')
        assert service.mode == 'real' and set(TOPICS) == set(CASES)
        out['mode'] = service.mode
        catalog, gateway = service.list_courses(), service.gateway
        classifier = gateway.modules.analyzer.classifier
        out['training_examples'] = len(classifier.labels)
        out['courses'] = [c['summary'] for c in catalog]
        tests, timings = [], []
        for key, (query, text) in CASES.items():
            target_file, page = PAGE_MAP[key]
            t0 = perf_counter()
            materials = gateway.search(query, [], catalog)
            elapsed_ms = round((perf_counter() - t0) * 1000, 3)
            timings.append(elapsed_ms)
            rank = next((i for i, m in enumerate(materials, 1) if m['file_name'] == Path(target_file).name
                         and m['page_number'] == page), None)
            prediction = classifier.predict(text)
            tests.append(dict(topic=key, query=query, expected=f'{target_file} p.{page}', rank=rank,
                              top=[m['source'] for m in materials], elapsed_ms=elapsed_ms,
                              svm_input=text, svm_pred=prediction, svm_raw=classifier.infer(text)))
        out['retrieval_and_classifier'] = tests
        out['negative'] = [dict(query=q, svm=classifier.predict(q), results=len(gateway.search(q, [], catalog)))
                           for q in IRRELEVANT]
        out['metrics'] = dict(n=len(tests), hit1=sum(t['rank'] == 1 for t in tests),
                              hit3=sum(t['rank'] is not None for t in tests),
                              median_search_ms=round(median(timings), 3), max_search_ms=max(timings),
                              svm_raw_correct=sum(t['topic'] == t['svm_raw'][0] for t in tests),
                              svm_accepted_correct=sum(t['topic'] == t['svm_pred'] for t in tests),
                              svm_reject=sum(t['svm_pred'] is None for t in tests))
        out['jd'] = []
        for i, text in enumerate(JDS):
            try:
                title = 'Machine Learning Intern' if i < 3 else '应用工程师'
                result = service.analyze_job(title, text)
                out['jd'].append({'input':text, 'summary':result['summary'], 'points':result['knowledge_points']})
            except BusinessError as exc:
                out['jd'].append(dict(input=text, rejected=exc.code))
        job = service.analyze_job('模型研发', '熟悉 SVM 和分类模型评估，会处理过拟合。')
        course, point = 'ml', 'ml.svm'
        lecture = service.generate_lecture(course, point)
        for question in ['什么是支持向量？', '能举个例子吗？', '今天中午吃什么？']:
            service.ask_question(course, point, question)
        out['learning'] = {'lecture': lecture, 'dialog': service.qa_history(course, point)}
        service.analyze_job('数据库实习生', '使用 SQL 管理用户学习数据。')
        out['interview'] = []
        for answer in ['不会。', '使用 WHERE user_id = ? 过滤用户，再按时间排序。', STRONG]:
            s = service.start_interview('基础', 1)
            s = service.finish_interview(service.advance_interview(s, answer))
            out['interview'].append({'question':s['questions'][0], 'answer':answer, 'evaluation':s['evaluation']})
        s = service.start_interview('基础', 3)
        for answer in ['不清楚', '从当前会话获取 user_id', '我还没学会']:
            s = service.advance_interview(s, answer)
        s = service.finish_interview(s)
        target = service.review_target(s['id'], s['weak_points'][0]['id'])
        out['review'] = dict(questions=s['questions'], point=target['knowledge_point_id'],
                             source=service.search_materials(target['knowledge_point_id'])['materials'][0]['source'])
        reopened = ApplicationService(db, settings=Settings())
        reopened.login('student', 'Demo12345!')
        out['reopened'] = {'same_report': reopened.get_interview_record(s['id'])['report'] == s['report'],
                           'same_lecture': reopened.own_learning()[0]['lecture'] == lecture,
                           'interviews':len(reopened.own_interviews())}
        assert out['reopened']['same_report'] and out['reopened']['same_lecture']
        assert out['interview'][0]['evaluation']['score'] < out['interview'][-1]['evaluation']['score']
        return out


if __name__ == '__main__':
    data = run()
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'artifacts' / 'evaluation.json'
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(target, data['metrics'], data['reopened'])
