"""自编 JD 与小题包：分层证据、跨岗诊断、排期和复测边界。"""
from copy import deepcopy
from datetime import date, timedelta
import re

import pytest

from xuntu.engine.planning import compare, eligible, profile, schedule


def card(cid, role, point, *tags):
    return dict(id=cid, role=role, point=point, tags=list(tags), title=cid,
                questions=['主问一', '主问二'], transfer='封存变式，不应泄漏')


BANK = [
    card('visual', 'data', 'data.visualization', '可视化'),
    card('join', 'data', 'sql.join', 'SQL', '多表聚合'),
    card('conversion', 'data', 'sql.join', '支付转化率', '去重', 'LEFT JOIN', '时间窗口', 'SQL'),
    card('python', 'data', 'python.collections', 'Python', '字典'),
    card('clean', 'data', 'data.cleaning', 'Pandas', '数据清洗'),
    card('index', 'backend', 'sql.index', 'SQL', '索引'),
    card('retry', 'backend', 'http.async', 'HTTP', '超时', '重试'),
    card('service', 'backend', 'http.rest', 'REST API', '幂等'),
    card('fit', 'ml', 'ml.overfit', '交叉验证', '数据泄漏'),
    card('eval', 'ml', 'ml.evaluation', '模型评估', '召回率'),
]


def attempt(cid, status='incorrect', stage='first', due=0):
    today = date.today()
    return dict(case_id=cid, status=status, stage=stage, date=(today - timedelta(days=10)).isoformat(),
                due='' if due is None else (today + timedelta(days=due)).isoformat())


def ids(plan):
    return [i['case_id'] for i in plan]


def test_scenario_terms_not_promoted_to_hard_requirements():
    jd = '分析不同渠道的新客转化，熟悉 SQL 和 Pandas，能解释指标波动'
    p = profile(jd)
    assert set(p) == {'role', 'required', 'preferred', 'excluded', 'inferred', 'uncovered', 'evidence'}
    assert p['role'] == 'data'
    assert p['required'] == ['SQL', 'Pandas', '指标波动']
    assert {'转化', '时间窗口', '外连接', '去重'} <= set(p['inferred'])
    assert '分析不同渠道的新客转化' in p['evidence'] and '推断' in p['evidence']
    assert all(quote in jd for quote in re.findall(r'「(.*?)」', p['evidence']))
    first = schedule(p, BANK, [], 3, 30)[0]
    assert first['case_id'] == 'conversion'
    assert '转化' in first['reason'] and '必需：SQL' in first['reason']
    assert '未诊断' in first['reason'] and '0 分' not in first['reason']


def test_headings_lists_mentions_and_quotes():
    jd = ('数据分析实习生\n【岗位职责】负责分析留存。公司使用 Spark。\n任职要求：\n1. 熟悉 SQL、Python；\n'
          '2. 不需要 Java 和 C++。\n加分项\n- 熟练使用 Pandas，了解 Excel。\n限男性，年龄 22 岁以下。')
    p = profile(jd)
    assert p['required'] == ['SQL', 'Python']
    assert p['preferred'] == ['Pandas', 'Excel']
    assert p['excluded'] == ['Java', 'C++']
    assert p['uncovered'] == ['Excel']
    assert '第2行「负责分析留存。」' in p['evidence']
    assert '仅提及' in p['evidence'] and '公司使用 Spark' in p['evidence']
    assert not any(t in p['evidence'] for t in ('男性', '年龄', '22 岁'))
    assert 'Spark' not in p['inferred']


@pytest.mark.parametrize('jd,required,preferred,excluded', [
    ('数据分析岗，SQL、Python 必须，Pandas 加分，Spark 不要求', ['SQL', 'Python'], ['Pandas'], ['Spark']),
    ('数据分析岗，熟悉 SQL 和 Pandas，Python 优先，无需掌握机器学习', ['SQL', 'Pandas'], ['Python'], ['机器学习']),
    ('数据分析岗，要求 SQL（不要求 Python），掌握 Pandas。', ['SQL', 'Pandas'], [], ['Python']),
    ('数据分析实习生（会Python，不要SQL）', ['Python'], [], ['SQL']),
    ('后端开发：必须掌握 HTTP，但不涉及 SQL、重试；熟悉 Flask 优先', ['HTTP'], ['Flask'], ['SQL', '重试']),
    ('后端\n熟悉 Python，FastAPI、Django 优先，Redis 经验加分。', ['Python'], ['FastAPI', 'Django', 'Redis'], []),
    ('机器学习实习，熟悉支持向量机和 SVM，交叉验证是加分项，不要求SQL', ['SVM'], ['交叉验证'], ['SQL']),
    ('Backend intern. Must know Python3, SQL and REST APIs. Java not required. Redis preferred.',
     ['Python', 'SQL', 'REST', 'API'], ['Redis'], ['Java']),
    ('Data Analyst\nRequired skills: SQL, Python.\nPreferred: Pandas. No Java experience required.',
     ['SQL', 'Python'], ['Pandas'], ['Java']),
])
def test_local_scope(jd, required, preferred, excluded):
    p = profile(jd)
    assert (p['required'], p['preferred'], p['excluded']) == (required, preferred, excluded)
    assert not set(p['inferred']) & set(required + preferred + excluded)


@pytest.mark.parametrize('title,role,expected', [('数据分析岗', 'data', {'clean'}),
                                                 ('后端开发实习生', 'backend', {'service'}),
                                                 ('机器学习工程师', 'ml', {'fit', 'eval'})])
def test_same_generic_term_points_to_distinct_diagnostics(title, role, expected):
    p = profile(title + '：会 Python')
    assert (p['role'], p['required']) == (role, ['Python'])
    assert p['inferred'] and '数据结构' not in p['inferred']
    planned = schedule(p, BANK, [], 1, 15)
    assert len(planned) == 1 and planned[0]['case_id'] in expected
    assert '诊断' in planned[0]['reason'] and '推断' in planned[0]['reason']


@pytest.mark.parametrize('jd', ['', '会 Python', '不要求机器学习、SQL 和接口开发', '熟悉 Pythonista 和 NoSQLAlchemy',
                                '设计实习生：要求 Figma 和 Photoshop', 'Join our team and try marketing!',
                                '前端开发岗，熟悉 REST API', '人事行政实习，处理各种日常事务。'])
def test_unknown_not_forced_into_offered_roles(jd):
    p = profile(jd)
    assert p['role'] == 'unknown'
    assert schedule(p, BANK, [attempt('join')], 7, 60) == []
    assert '数据结构' not in p['required'] + p['inferred']


def test_uncovered_and_mentions_do_not_fill_budget():
    p = profile('数据分析实习生，熟练 Excel 和 VBA，团队使用 Python。')
    assert p['required'] == p['uncovered'] == ['Excel', 'VBA']
    assert '暂未覆盖' in p['evidence'] and not p['inferred']
    assert schedule(p, BANK, [], 7, 60) == []
    assert schedule(profile('后端开发岗，要求精通 Flask'), BANK, [], 7, 60) == []
    assert schedule(profile('数据分析岗，熟悉 SQL'), [], [], 1, 30) == []


def test_no_false_positive_from_same_point_or_negative_clause():
    p = profile('后端开发实习生；精通 Django，Flask 不需要。')
    django = card('app', 'backend', 'http.rest', 'Django')
    flask = card('web', 'backend', 'http.rest', 'Flask')
    assert ids(schedule(p, [*BANK, django, flask], [attempt('web')], 1, 60)) == ['app']
    p = profile('数据分析岗，熟悉 SQL。无需 SQL。熟悉 Pandas。')
    assert '冲突' in p['evidence'] and 'SQL' in p['excluded'] and 'SQL' not in p['required']
    assert ids(schedule(p, BANK, [attempt('join')], 1, 60)) == ['clean']


def test_exclusions_override_history_cross_role_and_mixed_questions():
    mixed = card('mixed', 'data', 'data.cleaning', 'Pandas')
    mixed['questions'] = ['请解释这个 SQL 查询']
    p = profile('数据分析岗，要求 Python，排除 SQL、可视化。')
    history = [attempt(t) for t in ('join', 'mixed', 'visual', 'service', 'deleted')]
    plan = schedule(p, [*BANK, mixed, dict(BANK[3], id='old', withdrawn=True)], history, 7, 60)
    assert set(ids(plan)) == {'clean', 'python'}
    assert '封存变式' not in str(plan)


def test_compare_preserves_levels_and_does_not_compare_inferences_as_demands():
    a = profile('数据分析岗，熟悉 SQL、Python，Pandas、Excel 加分。无需 HTTP。')
    b = profile('后端开发岗，熟悉 HTTP、Python，SQL 加分。')
    diff = compare(a, b)
    for text in ('A · 数据分析', 'B · 后端开发', '共同必需：Python', 'SQL（A 必需 / B 加分）',
                 'Pandas（加分）', 'B 明确要求：HTTP（必需）', 'A 排除：HTTP', '暂未覆盖：Excel', '推断'):
        assert text in diff
    assert '共同必需：无' in compare(a, profile('会 Rust'))


def test_manual_correction_changes_ranking_and_reason_not_old_evidence():
    p = profile('数据分析实习，熟悉 SQL，Pandas 优先。')
    assert schedule(p, BANK, [], 1, 15)[0]['case_id'] == 'join'
    changed = {**p, 'preferred': ['SQL'], 'required': ['Pandas']}
    first = schedule(changed, BANK, [], 1, 15)[0]
    assert first['case_id'] == 'clean' and '必需：Pandas' in first['reason']
    assert 'SQL（A 必需 / B 加分）' in compare(p, changed)
    assert ids(schedule({**profile('会 Python'), 'role': 'backend'}, BANK, [], 1, 15)) == ['service']


def test_due_dates_latest_record_wins_and_review_never_precedes_due():
    p = profile('数据分析实习生，熟悉 Python、SQL，了解可视化。')
    history = [attempt('clean', due=-3), attempt('clean', 'pass', 'retry', 1),
               attempt('join', due=-10), attempt('join', 'pass', 'transfer', None),
               attempt('conversion', 'pass', 'transfer', 2), attempt('python', due=3),
               attempt('visual', 'uncertain', due=0)]
    plan = schedule(p, BANK, history, 3, 60)
    assert [(i['case_id'], i['day']) for i in plan] == [('visual', 1), ('clean', 2), ('conversion', 3)]
    assert '待确认' in plan[0]['reason'] and '答错' not in plan[0]['reason']
    assert '提示后通过' in plan[1]['reason'] and '换题' in plan[1]['reason']
    assert '巩固' in plan[2]['reason'] and '换题' not in plan[2]['reason']
    assert all('到期复测' in row['reason'] for row in plan)


def test_due_queue_spills_and_precedes_new_diagnosis():
    p = profile('数据分析岗，熟悉 SQL，Python 加分。')
    history = [attempt('clean', 'partial', due=-2), attempt('conversion', 'incorrect', due=0)]
    plan = schedule(p, BANK, history, 3, 15)
    assert [(i['day'], i['case_id']) for i in plan] == [(1, 'clean'), (2, 'conversion'), (3, 'join')]
    assert '薄弱' in plan[0]['reason'] and '纠错' in plan[1]['reason'] and '未诊断' in plan[2]['reason']
    assert ids(schedule(p, BANK, [attempt('conversion', 'partial', due=None)], 1, 10)) == ['conversion']


def test_pass_after_hint_does_not_restore_sealed_question():
    history = [attempt('join', 'incorrect', 'transfer', -1), attempt('join', 'pass', 'retry', 0)]
    plan = schedule(profile('数据分析岗，熟悉 SQL'), BANK, history, 1, 10)
    assert '巩固复习' in plan[0]['reason'] and '提示后通过' in plan[0]['reason']


def test_budget_breadth_no_repeats_or_mutation():
    p = profile('数据分析岗，熟悉 SQL、Pandas、Python、可视化。')
    bank = [*BANK, *BANK]
    allowed = {c['id'] for c in bank if c['role'] == 'data'}
    history = [attempt('join', due=1)]
    before = deepcopy((p, bank, history))
    for days in (0, 1, 2, 90):
        for minutes in (0, 4, 5, 9, 10, 15, 19, 30, 60, 180):
            plan = schedule(p, bank, history, days, minutes)
            assert plan == schedule(p, bank, history, days, minutes)
            assert len(set(ids(plan))) == len(plan) <= 5
            assert all(row['case_id'] in allowed and type(row['day']) is int and 1 <= row['day'] <= days
                       and type(row['minutes']) is int and row['minutes'] > 0 and row['reason'] for row in plan)
            for d in range(1, days + 1):
                assert sum(i['minutes'] for i in plan if i['day'] == d) <= minutes
    short, long = (schedule(p, bank, history, 1, t) for t in (15, 60))
    assert len(short) == 1 < len(long) and long[:1] == short
    assert (p, bank, history) == before


def test_eligible_is_a_veto_not_a_relevance_threshold():
    p = profile('数据分析实习，必须掌握 Python，不涉及 SQL。')
    assert eligible(p, BANK[0])  # 可手选，不代表推荐
    assert 'visual' not in ids(schedule(p, BANK, [], 3, 60))
    assert not eligible(p, BANK[1])
    assert not eligible(p, card('untagged', 'data', 'sql.index', '慢查询'))
    assert not eligible(p, dict(BANK[4], questions=['对比 SQL 和 Pandas。']))
    assert not eligible(p, dict(BANK[4], withdrawn=True))
    assert not eligible(p, BANK[7])
    assert not eligible(profile('会 Python'), BANK[4])
    assert eligible(p, BANK[4])


def test_reviews_adjust_new_tasks_without_overwriting_jd():
    p = profile('数据分析岗，必备 SQL，数据清洗加分。')
    assert ids(schedule(p, BANK, [], 1, 15)) == ['join']
    corrected = {**p, 'reviews': {'sql.join': '了解', 'data.cleaning': '加分', 'data.visualization': '必需'}}
    plan = schedule(corrected, BANK, [], 1, 60)
    assert ids(plan) == ['visual', 'clean', 'join', 'conversion']
    for row, label in zip(plan, ('必需', '加分', '了解', '了解')):
        assert '个人复核' in row['reason'] and label in row['reason'] and '未诊断' in row['reason']
    assert 'JD 必需：SQL' in plan[-1]['reason']
    assert p['required'] == ['SQL'] and p['preferred'] == ['数据清洗']
    assert ids(schedule({**p, 'reviews': {'data.cleaning': '必需'}}, BANK, [], 1, 15)) == ['clean']


def test_reviews_never_override_exclusions_or_due_and_never_resurrect_withdrawn():
    p = profile('数据分析实习，熟悉 SQL、可视化，无需 Python。')
    p['reviews'] = {'data.cleaning': '必需', 'python.collections': '必需', 'sql.join': '了解',
                    'data.visualization': '必需', 'http.rest': '必需'}
    bank = [*BANK, dict(BANK[0], id='retired', withdrawn=True)]
    history = [attempt('conversion', 'partial', 'practice', 0), attempt('clean'), attempt('service'),
               attempt('retired'), attempt('visual', 'pass', 'review', 2)]
    plan = schedule(p, bank, history, 3, 15)
    assert [(i['day'], i['case_id']) for i in plan] == [(1, 'conversion'), (2, 'join'), (3, 'visual')]
    assert '复核' not in plan[0]['reason'] and '复核' not in plan[-1]['reason']
    assert '个人复核' in plan[1]['reason'] and '巩固' in plan[-1]['reason']


@pytest.mark.parametrize('stage', ['review', 'practice', 'transfer', 'first', 'retry'])
def test_cleared_due_supersedes_all_old_attempts_and_manual_priority(stage):
    p = {**profile('数据分析岗，要求可视化'), 'reviews': {'data.visualization': '必需'}}
    history = [attempt('visual', due=-5), attempt('visual', 'pass', stage, None)]
    assert schedule(p, BANK, history, 7, 60) == []


def test_same_day_history_uses_last_event_not_best_score():
    history = [attempt('join', 'pass', 'review', None), attempt('join', 'incorrect', 'practice', 1)]
    plan = schedule(profile('数据分析岗，要求 SQL'), [BANK[1]], history, 3, 15)
    assert len(plan) == 1 and plan[0]['day'] == 2
    assert '纠错' in plan[0]['reason'] and '巩固' in plan[0]['reason']


@pytest.mark.parametrize('negative', ['不要求事务', '事务不做硬性要求', '不考事务', '不需掌握事务'])
def test_negative_standalone_skill_beats_reviews_and_due_queue(negative):
    p = profile(f'后端开发岗，熟悉 SQL，{negative}。')
    p['reviews'] = {'sql.transaction': '必需'}
    stock = card('stock', 'backend', 'sql.transaction', 'SQL', '并发')
    assert p['required'] == ['SQL'] and p['excluded'] == ['事务']
    assert not eligible(p, stock) and eligible(p, BANK[5])
    assert ids(schedule(p, [stock, BANK[5]], [attempt('stock')], 1, 30)) == ['index']


def test_negative_on_secondary_question_uses_same_aliases_as_tags():
    p = profile('数据分析师，熟悉 SQL，不用 join。')
    assert p['excluded'] == ['JOIN']
    assert not eligible(p, dict(BANK[4], questions=['如何用 LEFT JOIN 保留无订单的用户？']))
    assert eligible(p, dict(BANK[4], transfer='封存变式 LEFT JOIN'))


def test_quotes_include_late_skills_without_manufacturing_evidence():
    jd = '数据分析实习生\n要求：熟悉 SQL 和' + '不同业务场景中的' * 20 + 'Pandas。'
    p = profile(jd)
    quotes = re.findall(r'「(.*?)」', p['evidence'])
    assert p['required'] == ['SQL', 'Pandas']
    assert all(q in jd for q in quotes)
    assert all(any(t in q for q in quotes) for t in p['required'])
