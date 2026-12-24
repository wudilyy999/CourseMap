"""场景题包、原句级诊断及预置实算的离线回归。"""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

import pytest

from xuntu.engine.cases import diagnose, experiment, load_cases
from xuntu.engine.retrieval import _materials, load_courses
from xuntu.engine.topics import TOPICS

ROOT = Path(__file__).resolve().parents[1]
WRONG = '用 LEFT JOIN 保留全部用户，在 WHERE 里筛已支付订单，COUNT(订单号) 就是付费人数。'
FIX = ('以所有注册用户为分母，LEFT JOIN 时在 ON 中筛选支付成功，'
       '用 COUNT(DISTINCT o.user_id) 统计去重付费用户数，按注册起7天左闭右开。')
TRANSFER = '分母是全班所有学生，左连接提交表。分子按学生去重，每人只算一次。时间从发布时刻起48小时左闭右开。'


@pytest.fixture(scope='module')
def bank():
    cards = load_cases(ROOT)
    assert cards[0]['id'] == 'conversion'
    assert Counter(c['role'] for c in cards) == {'data': 8, 'backend': 8, 'ml': 8}
    return {c['id']: c for c in cards}


def test_unique_prompts_and_real_course_quotes(bank):
    pages = list(page for course in load_courses(ROOT / 'resources/courses') for page in _materials(course))
    assert len(bank) == len({c['title'] for c in bank.values()}) == 24
    prompts = []
    for c in bank.values():
        assert c['point'] in TOPICS and c['origin'] == '自编场景'
        assert c['tags'] and c['lesson'] and c['reference'].startswith('https://')
        assert len(c['questions']) == 3 and len(c['followups']) == 6
        prompts.extend([*c['questions'], *c['followups'], c['transfer']])
        assert any(p['course_id'] == c['point'].split('.')[0] and p['page_number'] == c['page']
                   and c['quote'] in p['content'] for p in pages), c['id']
    assert len(set(prompts)) == 72 + 144 + 24


def test_clues_are_separate_from_answer_sources(bank):
    for cid, clue in [('fanout', 'data-001'), ('missing', 'data-003'), ('metrics', 'data-003')]:
        card = bank[cid]
        assert clue in {c['source'] for c in card['clues']}
        assert 'nowcoder' not in card['reference']
    assert any('交易额' in q and '并列' in q and '五' in q for q in bank['fanout']['followups'])
    assert any('填补' in q and '漏报' in q for q in bank['missing']['followups'])


def test_load_from_requested_directory_and_reload(bank, tmp_path):
    with pytest.raises(FileNotFoundError):
        load_cases(tmp_path)
    path = tmp_path / 'resources' / 'cases.json'
    path.parent.mkdir()
    path.write_text('[', encoding='utf-8')
    with pytest.raises(ValueError):
        load_cases(tmp_path)
    card = deepcopy(bank['conversion'])
    for title in ['甲版', '乙版']:
        card['title'] = title
        path.write_text(json.dumps([card]), encoding='utf-8')
        read = load_cases(tmp_path)
        assert read == [card]
        read[0]['questions'].clear()
        assert load_cases(tmp_path) == [card]


def test_reject_broken_rule_source_and_duplicate(bank, tmp_path):
    path = tmp_path / 'resources' / 'cases.json'
    path.parent.mkdir()
    c = bank['conversion']
    for cards in ([], [c, c], [c, dict(bank['stock'], transfer=c['questions'][1])],
                  [dict(c, page=0)], [dict(c, reference='file:///tmp/a')], [dict(c, point='sql.unknown')],
                  [dict(c, transfer_rubric=[{}, {}, {'good': '['}])], [dict(c, transfer_followups=[])],
                  [dict(c, rubric=[dict(r, bad='.*') for r in c['rubric']])]):
        path.write_text(json.dumps(cards), encoding='utf-8')
        with pytest.raises(ValueError, match='cases.json'):
            load_cases(tmp_path)


def test_no_assessment_from_silence_or_parroting(bank):
    for c in bank.values():
        for answer in ['', '我不知道。', *c['questions'], *c['followups']]:
            d = diagnose(c, answer)
            assert d['status'] == 'uncertain', (c['id'], answer)
            assert not d['mistakes'] and all(not x['evidence'] for x in d['details'])
        retest = diagnose(c, c['transfer'], transfer=True)
        assert retest['status'] == 'uncertain'
        assert retest['followups'] == c['transfer_followups']
        assert not set(retest['followups']).intersection(c['followups'])


def test_conversion_evidence_conflicts_and_order(bank):
    c = bank['conversion']
    result = diagnose(c, WRONG)
    assert result['status'] == 'incorrect'
    assert result['mistakes'] == ['口径：分母', '口径：去重']
    denominator, buyers, window = result['details']
    assert denominator['conflict'] and '在 WHERE 里筛已支付订单' in denominator['evidence']
    assert buyers['evidence'] == ['COUNT(订单号) 就是付费人数']
    assert window['status'] == 'missing' and not window['evidence']
    assert '没下过单' in result['followups'][0] and '一人付两次' in result['followups'][1]
    for text in ['错句', '依据', 'NULL', '在 WHERE 里筛已支付订单', buyers['evidence'][0],
                 '配套课件：', '第 2 页', c['quote'], c['reference']]:
        assert text in result['feedback']
    assert not any(word in str(result) for word in ('班级', '作业', '48 小时'))
    after = diagnose(c, '没下单的也要算在分母里，支付条件放在 ON。')
    assert after['status'] == 'partial' and after['followups'] == c['followups'][1:3]
    done = diagnose(c, FIX)
    assert done['status'] == 'pass' and done['followups'] == c['followups'][3:]
    assert not done['mistakes'] and all(d['evidence'] for d in done['details'])


@pytest.mark.parametrize('answer', [
    '没付钱的也得算，付了好几笔也只记一个人，满一周不算。',
    '先筛出已支付的订单，左连接到注册用户表，分子按人去重，时间左闭右开。',
    '从每个注册用户出发，用 EXISTS 判断有无支付，区间取 [注册, 注册+7天)。',
    'WHERE中筛选支付成功，会丢掉没下单的人。支付条件放在 ON，付费用户去重，左闭右开。',
    '不能在 WHERE 里筛已支付订单，应该在 ON 中筛支付条件。按人去重，注册时间<=支付时间<注册时间+7天。',
    '不是 COUNT(订单号)，而是 COUNT(DISTINCT o.user_id)，全部注册用户做分母，左闭右开。',
    '支付放在 WHERE。不对，改成支付放在 ON。分子按人去重，时间左闭右开。',
    '分子按订单数。更正，按用户去重。注册用户都保留，满七天不算。',
    "SELECT u.channel, 1.0 * COUNT(DISTINCT o.user_id) / COUNT(DISTINCT u.id) FROM users u "
    "LEFT JOIN orders o ON u.id=o.user_id AND o.status='paid' AND o.paid_at>=u.registered "
    "AND o.paid_at<date(u.registered,'+7 days') GROUP BY u.channel",
])
def test_equivalent_solutions_and_revisions(bank, answer):
    d = diagnose(bank['conversion'], answer)
    assert d['status'] == 'pass', d['feedback']
    assert all(q in answer for item in d['details'] for q in item['evidence'])


@pytest.mark.parametrize('answer,point', [
    ('分母只统计已支付用户', '分母'), ('没有下单的人不应该在分母里', '分母'),
    ('支付条件写到 WHERE', '分母'), ('只保留有订单的人', '分母'), ('分母不该是所有注册用户', '分母'),
    ('按订单号去重', '去重'), ('一人付两次算两人', '去重'), ('不用按用户去重', '去重'),
    ('分子用 COUNT(DISTINCT u.id)', '去重'), ('COUNT(o.id) 就是付费人数', '去重'),
    ('满七天也算', '时间窗'), ('起点不算', '时间窗'), ('注册前的支付也计入', '时间窗'),
    ('[注册, 注册+7天]', '时间窗'), ('(注册,注册+7天)', '时间窗'), ('支付时间 <= 注册时间+7天', '时间窗'),
])
def test_opposite_conclusion_never_hidden_by_keywords(bank, answer, point):
    d = diagnose(bank['conversion'], FIX + answer + '。')
    assert d['status'] == 'incorrect', d['feedback']
    assert [x['name'] for x in d['details'] if x['status'] == 'incorrect'] == [point]
    assert answer in d['feedback'] and point in d['mistakes'][0]


@pytest.mark.parametrize('answer,status', [
    ('分母是本渠道全部注册用户', 'partial'), ('保留零支付渠道', 'partial'),
    ('同一个人付了很多笔也只算一个。', 'partial'), ('不包含第7天的边界', 'partial'),
    ('LEFT JOIN、WHERE、GROUP BY、COUNT DISTINCT、分母、去重、时间窗', 'uncertain'),
    ('难道 WHERE 里筛已支付订单不会丢掉人吗？', 'uncertain'), ('全部注册用户？按用户去重?', 'uncertain'),
    ('分子不能用订单数', 'uncertain'), ('我不确定能不能用 COUNT(订单号)。', 'uncertain'),
])
def test_short_answers_and_no_unfounded_credit(bank, answer, status):
    result = diagnose(bank['conversion'], answer)
    assert result['status'] == status and not result['mistakes']


def test_transfer_has_its_own_clock_entity_and_probes(bank):
    c = bank['conversion']
    assert diagnose(c, TRANSFER, transfer=True)['status'] == 'pass'
    assert diagnose(c, FIX, transfer=True)['status'] != 'pass'
    assert diagnose(c, TRANSFER)['status'] != 'pass'
    for i, answer in enumerate(['只统计交作业的学生', '分子按提交次数', '满48小时也算']):
        d = diagnose(c, TRANSFER + answer, transfer=True)
        assert d['status'] == 'incorrect' and d['followups'] == [c['transfer_followups'][i]]
        assert '付费' not in d['feedback']
    first = '按商品编码分组，按生效时间和修订号升序排序，取末行。'
    assert diagnose(bank['versions'], first)['status'] == 'pass'
    assert diagnose(bank['versions'], first, transfer=True)['status'] != 'pass'
    assert diagnose(bank['gradient'], '导数为正时偏置增大，步长太大可能振荡，看损失曲线。',
                    transfer=True)['status'] == 'incorrect'


@pytest.mark.parametrize('cid,start,correct,opposite', [
    ('stock', '原子扣减，影响一行才出票，', '写票失败回滚', '失败也提交'),
    ('threshold', '门槛低了漏检可能减少，验证集选阈值，', '误推可能增加', '误推一定减少'),
    ('metrics', '精确率=TP/(TP+FP)，漏报贵就优先召回，', '召回率=TP/(TP+FN)', '召回率=TP/(TP+FP)'),
    ('missing', '坏值转成缺失，报告覆盖率，', '有效个数做分母', '分母用总行数'),
])
def test_different_roles_use_different_criteria(bank, cid, start, correct, opposite):
    yes = diagnose(bank[cid], start + correct)
    no = diagnose(bank[cid], start + opposite)
    assert yes['status'] == 'pass' and not yes['mistakes']
    assert no['status'] == 'incorrect' and opposite in no['feedback']


def test_fixed_calculations_are_repeatable(bank):
    expected = {
        'conversion': ['后 5 行', '剩 3 行', '剩 2 行', '去重仅 1 人', '渠道 A：1/3', '不是 2/3', '渠道 B：0/1'],
        'fanout': ['6 行', '误算 108', '实收 34', 'RANK：6 人', 'ROW_NUMBER：5 人', 'DENSE_RANK：7 人'],
        'missing': ['3/5', '40%', '均值 4', '2.4'], 'weighted': ['74%', '36%', '84%'],
        'idempotency': ['[201, 204]', '[True, False]'], 'retry': ['250 ms', '来不及', '应停止'],
        'stock': ['回滚。余量 1，票数 0', '甲：更新 1 行', '乙：更新 0 行', '余量 0，票数 1'],
        'index': ['SCAN', 'SEARCH', 'ix_owner_ts', '命中 10 行'],
        'threshold': ['漏报 1，误报 0', '漏报 0，误报 2'],
        'metrics': ['TP=2，FP=2，FN=1', '50.0%', '66.7%', '57.1%'],
        'leakage': ['填补值 4', '填补值 22', '训练折仍是 3'],
        'gradient': ['梯度 -16', '损失 0.64', '损失 144'],
    }
    assert Counter(bank[cid]['role'] for cid in expected) == {'data': 4, 'backend': 4, 'ml': 4}
    for cid, c in bank.items():
        text = experiment(c)
        assert text == experiment(c)
        if cid in expected:
            assert all(part in text for part in expected[cid]), text
        else:
            assert text == ''


def test_no_user_or_resource_code_is_executed(bank, tmp_path, monkeypatch):
    target = tmp_path / 'unexpected.db'
    payload = f"ATTACH DATABASE '{target}' AS unexpected;"
    injected = dict(bank['conversion'], sql=payload, experiment=f"open({str(target)!r},'w')")
    original = sqlite3.connect
    queries = []

    def memory_only(path):
        assert path == ':memory:'
        connection = original(path)
        connection.set_trace_callback(queries.append)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', memory_only)
    diagnose(injected, payload)
    assert not queries and experiment(dict(injected, id='arbitrary')) == ''
    assert '1/3' in experiment(injected)
    assert any('COUNT(DISTINCT o.user_id)' in query for query in queries)
    assert not any(str(target) in query for query in queries) and not target.exists()
