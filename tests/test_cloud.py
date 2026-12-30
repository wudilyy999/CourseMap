"""教学 API 的小型离线 smoke test：模拟响应，不联网、不需要真实 Key。"""
import json
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from xuntu.application_service import ApplicationService
from xuntu.coach import Coach
from xuntu.config import ROOT, Settings
from xuntu.engine.agent import Remote
from xuntu.pages.settings import SettingsPage


def service_at(tmp_path):
    service = ApplicationService(tmp_path / 'smoke.sqlite3', demo=True,
        config_path=tmp_path / 'config.json', settings=Settings(
            course_root=str(ROOT / 'resources/courses'), training_file=str(ROOT / 'resources/train.json')))
    service.login('student', 'Demo12345!')
    return service


def test_api_settings_and_learning_interview_flow(tmp_path):
    """从界面填 Key 到真实业务存档，检查所有新任务接入同一接口。"""
    app = QApplication.instance() or QApplication([])
    service = service_at(tmp_path)
    page = SettingsPage(service)
    page.api_base.setText('https://example.test/v1')
    page.api_model.setText('deepseek-v4.1-fresh')
    # 不填 Key 时允许先保存接口，也不发起请求。
    with patch.object(Remote, 'send') as network:
        page.save_api()
        network.assert_not_called()
    assert service.ai is None
    page.api_key.setText('test-key-not-a-real-secret')
    page.api_consent.setChecked(True)
    page.save_api()
    assert service.ai and not page.api_key.text()
    assert 'test-key-not-a-real-secret' not in service.config_path.read_text(encoding='utf-8')
    tasks, requests = [], []

    def send(body, timeout):
        data = json.loads(body['messages'][1]['content'])
        tasks.append(data['task'])
        requests.append(data)
        assert body['model'] == 'deepseek-v4.1-fresh'
        if data['task'] == 'connection_check':
            result = {'ok': True}
        elif data['task'] == 'job_analysis':
            result = {'explanation': '重点学习 Python 与 SQL，用课程练习连接岗位要求。', 'duties': []}
        elif data['task'] in ('lecture', 'course_qa'):
            sid, source = next(iter(data['sources'].items()))
            result = {'sections': [{'text': '这是基于课件的通俗解释。',
                       'source_id': sid, 'quote': source['content'][:60]}]}
        elif data['task'] == 'interview_followup':
            result = {'question': '请结合刚才的回答，说明怎样验证这一步的结果？'}
        else:
            assert data['task'] == 'interview_review'
            result = {'strengths': ['说明了思路。'], 'gaps': ['尚未解释关键步骤。'],
                      'advice': '补充一个具体例子并逐步核对。', 'followup': '输入为空时会怎样？'}
        return {'choices': [{'message': {'content': json.dumps(result, ensure_ascii=False)}}]}

    with patch.object(Remote, 'send', side_effect=send):
        assert '连接成功' in service.check_ai()
        job = service.analyze_job('后端开发', '掌握 Python 和 SQL，使用 SQL 查询数据。')
        assert job['ai_explanation']
        point = next(p for p in job['knowledge_points'] if p['id'].startswith('sql.'))
        lecture = service.generate_lecture('sql', point['id'])
        assert 'AI 学习讲义' in lecture and 'sql.pdf' in lecture
        for question in ('为什么不能只按 id 更新记录？', '能再解释一下吗？'):
            assert 'AI 课件问答' in service.ask_question('sql', point['id'], question)
        assert len(service.qa_history('sql', point['id'])) == 2
        session = service.start_interview('基础', 2)
        session = service.advance_interview(session, '我会先检查输入，再执行查询。')
        session = service.advance_interview(session, '再用具体例子验证结果。')
        session = service.finish_interview(session)
        assert 'AI 面试点评' in session['report']
        coach = Coach(service)
        view = coach.view(job['id'], role='data')
        coach.start(view, 'conversion')
        result = coach.assess(view, 'LEFT JOIN 后用 WHERE 筛选已支付订单。')
        assert 'AI 面试点评' in result['feedback']
        coach.record(view, result)
        assert 'AI 课件问答' in coach.ask(job['id'], 'LEFT JOIN 为什么保留没有订单的用户？')
    assert {'connection_check', 'job_analysis', 'lecture', 'course_qa',
            'interview_followup', 'interview_review'} <= set(tasks)
    qa = [r for r in requests if r['task'] == 'course_qa']
    assert qa[1]['history'][0]['question'] == '为什么不能只按 id 更新记录？'
    assert 'test-key-not-a-real-secret' not in json.dumps(requests, ensure_ascii=False)
    service.logout()
    assert service.ai is None and service.gateway.modules is service._base_modules
    page.reset_session()
    assert not page.api_key.text()
    page.close()
    app.processEvents()


def test_invalid_citation_and_network_error_keep_local_result(tmp_path):
    service = service_at(tmp_path)
    job = service.analyze_job('后端开发', '掌握 SQL。')
    point = job['knowledge_points'][0]
    service.configure_ai(Remote('https://example.test/v1', 'custom-model', 'test-key'))
    invalid = {'choices': [{'message': {'content': json.dumps({'sections': [
        {'text': '不应采纳这段无依据的内容', 'source_id': 'S1', 'quote': '原文里不存在的引文'}]})}}]}
    with patch.object(Remote, 'send', return_value=invalid):
        answer = service.ask_question('sql', point['id'], 'SQL 是什么？')
        assert '本次保留本地结果' in answer and '不应采纳这段' not in answer
    with patch.object(Remote, 'send', side_effect=TimeoutError):
        lecture = service.generate_lecture('sql', point['id'])
        assert '本次保留本地结果' in lecture
    service.logout()


def test_semantic_matches_need_grounded_quotes_and_keep_local_priorities(tmp_path):
    service = service_at(tmp_path)
    service.configure_ai(Remote('https://example.test', 'test', 'dummy'))
    phrase = '保留左表中没有对应记录的行'
    jd = f'熟悉 Python。负责按订单号对齐两张表，{phrase}。无需掌握 Redis。'

    def analyze(description, matches):
        output = {'explanation': '解读', 'duties': [], 'matches': matches}
        reply = {'choices': [{'message': {'content': json.dumps(output)}}]}
        with patch.object(Remote, 'send', return_value=reply):
            return service.analyze_job('开发实习生', description)

    job = analyze(jd, [{'id': 'db.left_join', 'quote': phrase}, {'id': 'sql.join', 'quote': phrase},
                       {'id': 'data.cleaning', 'quote': phrase}, {'id': 'cloud.redis', 'quote': phrase}])
    points = {p['id']: p for p in job['knowledge_points']}
    assert set(points) == {'sql.join', 'python.collections'}
    assert points['python.collections']['requirement_level'] == 'required'
    extra = points['sql.join']
    assert extra['ai_suggested'] and extra['evidence_quote'] == phrase and extra['requirement_level'] == 'inferred'
    for invalid in [{'id': 'ml.svm', 'quote': '编造的句子'}, {'id': 'fake.topic', 'quote': phrase},
                    {'id': 'cloud.redis', 'quote': '掌握 Redis'}]:
        job = analyze(jd, [invalid])
        assert job['ai_status'] == 'fallback'
        assert [p['id'] for p in job['knowledge_points']] == ['python.collections']
    job = analyze(phrase, [{'id': 'sql.join', 'quote': phrase}])
    assert job['ai_status'] == 'ok' and any(p['id'] == 'sql.join' for p in job['knowledge_points'])
