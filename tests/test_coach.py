from copy import deepcopy
from datetime import date,timedelta
import json
from unittest.mock import patch

import pytest

from xuntu.application_service import ApplicationService
from xuntu.coach import Coach, source_catalog
from xuntu.config import Settings
from tools.coach_check import WRONG,FIX,TRANSFER


@pytest.fixture
def setup(tmp_path):
    s = ApplicationService(tmp_path/'test.db', demo=True, settings=Settings())
    s.login('student', 'Demo12345!')
    j = s.analyze_job('数据分析实习','分析不同渠道的新客转化，熟悉 SQL 和 Pandas，能解释指标波动。私有JD备注甲。')
    c = Coach(s)
    return c, c.view(j['id'])


class Capture:
    label = '测试模型'
    def __init__(self):
        self.inputs = []
    def choose(self, goal, context, observations, options, budget):
        self.inputs.append(json.dumps([goal, context, observations, options], ensure_ascii=False))
        return next(iter(options))


def test_minimal_cloud_disclosure(setup):
    c,v = setup
    model = Capture()
    c.recommend(v,model)
    c.start(v,'conversion')
    res = c.assess(v,WRONG+'私有答句乙。',model)
    assert res['status']=='incorrect' and len(res['mistakes'])==2
    assert res['agent']['action'] == 'ask_0' and '课件' not in res['feedback']
    assert '第 2 页' in res['agent']['details']['course'] and '1/3' in res['agent']['details']['lab']
    assert '私有答句乙' in res['answer']
    c.project(v['job_id'],'我负责私有项目丙。',model)
    c.ask(v['job_id'],'私有提问丁。LEFT JOIN 是什么？',model)
    for sensitive in ['私有',v['job_id'],'student',WRONG]:
        assert sensitive not in str(model.inputs)
    assert any('分母' in s and '去重' in s for s in model.inputs)


def test_today_retry_transfer_spacing(setup):
    c,v=setup
    def answer(text, stage, retry=None):
        c.start(v,'conversion',retry=retry)
        row=c.assess(v,text)
        assert row['stage']==stage
        c.record(v,row)
        return row
    class Clock(date):
        offset=0
        @classmethod
        def today(cls):
            return date.today()+timedelta(days=cls.offset)
    with patch('xuntu.coach.date', Clock):
        wrong=answer(WRONG,'first')
        fix=answer(FIX,'retry',wrong)
        assert fix['streak']==0 and wrong['due']==fix['due']
        Clock.offset=1
        with pytest.raises(ValueError):
            c.start(v,'conversion',retry=fix)
        transfer=answer(TRANSFER,'transfer')
        assert transfer['streak']==1 and transfer['due']==(date.today()+timedelta(days=4)).isoformat()
        practice=answer(FIX,'practice')
        assert practice['due']==transfer['due'] and practice['streak']==1
        Clock.offset=4
        first_review=answer(FIX,'review')
        assert first_review['due']==(date.today()+timedelta(days=11)).isoformat()
        Clock.offset=11
        second_review=answer(FIX,'review')
        assert not second_review['due'] and first_review['question']!=second_review['question']
        assert len([i for i in v['state']['history'] if i['stage']=='transfer'])==1


def test_abandoned_transfer_not_new(setup):
    c,v=setup
    c.start(v,'conversion')
    r=c.assess(v,WRONG)
    r['due']=date.today().isoformat()
    c.record(v,r)
    c.start(v,'conversion')
    assert v['state']['session']['queue'][0]['stage']=='transfer'
    c.end(v)
    assert v['state']['history'][-1]['status']=='uncertain'
    v['state']['history'][-1]['due']=date.today().isoformat()
    c.start(v,'conversion')
    assert v['state']['session']['queue'][0]['stage']=='review'


def test_switch_and_resume_across_jobs(setup):
    c,v=setup
    s=c.service
    stale=deepcopy(v)
    c.start(v,'conversion')
    with pytest.raises(ValueError):
        c.save(stale)
    b=s.analyze_job('机器学习实习','必须掌握 SVM 与过拟合。')
    with pytest.raises(ValueError):
        c.assess(v,FIX)
    s.select_job(v['job_id'])
    s.logout()
    s.login('admin','Admin12345!')
    with pytest.raises(ValueError):
        s.select_job(b['id'])
    s.logout()
    s.login('student','Demo12345!')
    assert c.view(v['job_id'])['state']['session']==v['state']['session']
    assert s.analyze_job('新目标','SQL 查询')['title']=='新目标'


def test_withdrawn_and_changed_pack(setup):
    c,v=setup
    c.start(v,'conversion')
    c.bank['conversion']['version']='changed'
    with pytest.raises(ValueError,match='更新'):
        c.assess(v,FIX)
    c.end(v)
    c.start(v,'conversion')
    with patch.object(c.service,'list_courses',return_value=[]):
        result=c.assess(v,WRONG)
    assert '第 2 页' not in str(result) and '撤回' in result['agent']['details']['course']


def test_retrieval_declines_before_api_and_grounds(setup):
    c,v=setup
    api=Capture()
    assert '没有找到' in c.ask(v['job_id'],'我的猫几点吃饭？',api) and not api.inputs
    assert 'sql.pdf · 第 2 页' in c.ask(v['job_id'],'LEFT JOIN 是什么？',api)
    assert api.inputs


def test_personal_review_propagates(setup):
    c,v=setup
    s=c.service
    p=next(p for p in s.job['knowledge_points'] if p['id'].startswith('sql.'))
    s.review_analysis(v['job_id'],p['id'],'preferred','本周优先复习数据清洗。')
    assert c.view(v['job_id'])['profile']['reviews'][p['id']]=='加分'


def test_unknown_and_exclusions(setup):
    c,_=setup
    j=c.service.analyze_job('数据分析实习','熟悉 Pandas，不要求 SQL。')
    v=c.view(j['id'])
    assert 'SQL' in v['profile']['excluded']
    assert 'conversion' not in v['available'] and v['available']
    with pytest.raises(ValueError):
        c.start(v,'conversion')


def test_bad_source_directory(tmp_path):
    with pytest.raises(ValueError):
        source_catalog(tmp_path)
    (tmp_path/'resources').mkdir()
    (tmp_path/'resources/jobs.json').write_text('[{}]')
    with pytest.raises(ValueError):
        source_catalog(tmp_path)


def test_today_spent_and_deferral_are_not_new_assessments(setup):
    c, old = setup
    v = c.view(old['job_id'], days=3, minutes=10)
    cid = v['plan'][0]['case_id']
    later = c.defer(v, cid)
    assert not later['state']['history'] and later['plan'][0]['case_id'] != cid
    assert all(r['day'] > 1 for r in later['plan'] if r['case_id'] == cid)
    v = c.defer(later, cid)
    assert v['plan'][0]['case_id'] == cid
    c.start(v, cid)
    c.record(v, c.assess(v, WRONG))
    refreshed = c.view(v['job_id'])
    assert refreshed['profile']['spent'] == 10
    assert all(r['day'] > 1 for r in refreshed['plan'])


def test_one_transfer_per_account_when_changing_jobs(setup):
    c, a = setup
    def make_due(view):
        c.start(view, 'conversion')
        row = c.assess(view, WRONG)
        row['due'] = date.today().isoformat()
        c.record(view, row)
    make_due(a)
    c.start(a, 'conversion')
    assert a['state']['session']['queue'][0]['stage'] == 'transfer'
    job = c.service.analyze_job('数据分析岗乙', '分析用户转化，必须掌握 SQL 和 Pandas。')
    b = c.view(job['id'])
    assert b['state']['history'] == []
    make_due(b)
    b = c.view(job['id'])
    assert any('不重复计迁移' in r['reason'] for r in b['plan'])
    c.start(b, 'conversion')
    assert b['state']['session']['queue'][0]['stage'] == 'review'
    c.service.select_job(a['job_id'])
    c.end(a)
    c.service.select_job(job['id'])
    assert 'conversion' in c.view(job['id'])['profile']['reserved_transfers']


def test_qa_never_sends_rendered_answer_or_filename(setup):
    c, view = setup
    api = Capture()
    fake = {'grounded': True, 'markdown': '不应发送的内容'}
    with patch('xuntu.coach.LearningGenerator.answer', return_value=fake):
        assert '不应发送的内容' in c.ask(view['job_id'], 'LEFT JOIN 是什么？', api)
    assert api.inputs and all('不应发送的内容' not in i and 'sql.pdf' not in i for i in api.inputs)
