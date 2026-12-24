"""自编开发样例与本地题包回放。python -B tools/planning_eval.py [--write]"""
from collections import Counter
from datetime import date
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.engine import planning


# 自编原句、方向、必需、加分、排除、目录外。只标技能，不把职责或推断计入门槛。
PROBES = [
    ('分析不同渠道的新客转化，熟悉 SQL 和 Pandas，能解释指标波动', 'data', 'SQL Pandas 指标波动', '', '', ''),
    ('数据分析实习生，熟悉 SQL、Python。Excel 优先，无需 Java。', 'data', 'SQL Python', 'Excel', 'Java', 'Excel'),
    ('数据分析岗：熟悉 Python，团队使用 Spark。', 'data', 'Python', '', '', ''),
    ('数据分析岗，SQL、Pandas 为必备条件，了解可视化加分。', 'data', 'SQL Pandas', '可视化', '', ''),
    ('数据分析实习，要求 Excel、VBA，不涉及 SQL。', 'data', 'Excel VBA', '', 'SQL', 'Excel VBA'),
    ('数据分析师，SQL 写得溜，玩过 dbt 最好。', 'data', 'SQL', 'dbt', '', 'dbt'),
    ('后端开发实习生，必须会 Python，掌握 HTTP，了解 Redis 优先。', 'backend', 'Python HTTP', 'Redis', '', 'Redis'),
    ('后端实习\n职责：维护订单接口。\n必备：SQL、事务。\n加分项：熟悉索引。', 'backend', 'SQL 事务', '索引', '', ''),
    ('Backend engineer. Required: Python. SQL preferred. Java not required.', 'backend', 'Python', 'SQL', 'Java', ''),
    ('服务端开发，精通异步和重试，不要求数据库。', 'backend', '异步 重试', '', '数据库', ''),
    ('算法实习生，熟悉 SVM 和机器学习，交叉验证加分。', 'ml', 'SVM 机器学习', '交叉验证', '', ''),
    ('机器学习岗，要求 Python 和模型评估，PyTorch 优先，无需 SQL。', 'ml', 'Python 模型评估', 'PyTorch', 'SQL', 'PyTorch'),
    ('训练分类模型，负责模型评估；了解精确率、召回率、F1。', 'ml', '精确率 召回率 F1', '', '', ''),
    ('机器学习实习生\n任职要求：掌握线性回归，熟悉梯度下降。\n优先条件：了解过拟合。', 'ml', '线性回归 梯度下降', '过拟合', '', ''),
    ('只需会 Python', 'unknown', 'Python', '', '', ''),
    ('平面设计实习，熟练使用 Figma 和 Photoshop。', 'unknown', 'Figma Photoshop', '', '', 'Figma Photoshop'),
    ('Join our team and try marketing!', 'unknown', '', '', '', ''),
    ('不要求机器学习或后端技术，无需 SQL。', 'unknown', '', '', '机器学习 SQL', ''),
]


def evaluate_jd():
    scores = {name: Counter() for name in ('skills', 'required', 'preferred', 'excluded', 'uncovered')}
    confusion = {'required_as_preferred': 0, 'preferred_as_required': 0}
    correct = 0
    failures = []
    for jd, role, *labels in PROBES:
        expected = {k: set(v.split()) for k, v in zip(('required', 'preferred', 'excluded', 'uncovered'), labels)}
        result = planning.profile(jd)
        actual = {k: set(result[k]) for k in expected}
        correct += result['role'] == role
        diff = {k: {'expected': sorted(expected[k]), 'actual': sorted(actual[k])} for k in expected
                if expected[k] != actual[k]}
        if role != result['role']:
            diff['role'] = dict(expected=role, actual=result['role'])
        if diff:
            failures.append(dict(jd=jd, diff=diff))
        for row in expected, actual:
            row['skills'] = row['required'] | row['preferred']
        for k, score in scores.items():
            score.update(tp=len(expected[k] & actual[k]), fp=len(actual[k] - expected[k]), fn=len(expected[k] - actual[k]))
        confusion['required_as_preferred'] += len(expected['required'] & actual['preferred'])
        confusion['preferred_as_required'] += len(expected['preferred'] & actual['required'])
    for score in scores.values():
        twice_tp = 2 * score['tp']
        score['micro_f1'] = round(twice_tp / (twice_tp + score['fp'] + score['fn']), 4)
    return dict(n=len(PROBES), role_correct=correct, exact=len(PROBES) - len(failures),
                scope='每条按规范化关键词集合比较；skills=必需∪加分，排除和目录外另计。',
                counts=scores, confusion=confusion, failures=failures)


class DemoDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 5, 20)


def replay(cases):
    def simulate(jd, days=1, minutes=15, history=(), reviews=None):
        p = planning.profile(jd)
        p['reviews'] = reviews or {}
        plan = planning.schedule(p, cases, list(history), days, minutes)
        ids = [row['case_id'] for row in plan]
        totals = [sum(i['minutes'] for i in plan if i['day'] == d) for d in range(1, days + 1)]
        return dict(jd=jd, reviews=reviews or {}, days=days, budget=minutes, history=history,
                    minutes_used=totals, unique=len(ids) == len(set(ids)), within_budget=max(totals) <= minutes,
                    plan=plan)

    sample = PROBES[0][0]
    history = [dict(case_id='versions', date='2026-05-18', stage='first', status='incorrect', due='2026-05-19'),
               dict(case_id='versions', date='2026-05-19', stage='retry', status='pass', due='2026-05-21'),
               dict(case_id='fanout', date='2026-05-19', stage='first', status='partial', due='2026-05-20'),
               dict(case_id='conversion', date='2026-05-19', stage='review', status='pass', due='')]
    with patch.object(planning, 'date', DemoDate):
        return {**{role: simulate(f'{role}实习生，熟悉 Python。') for role in ('数据分析', '后端开发', '机器学习')},
                'short': simulate(sample), 'long': simulate(sample, minutes=60),
                'correction': simulate(sample, reviews={'sql.join': '了解', 'data.cleaning': '必需'}),
                'queue': simulate(sample, days=3, history=history),
                'exclusion': simulate('数据分析岗，要求 Pandas，无需 SQL。', days=3, history=history,
                                      reviews={'sql.join': '必需'}),
                'outside': simulate(PROBES[4][0], minutes=60)}


def report():
    bank = ROOT / 'resources/cases.json'
    fields = ('id', 'role', 'point', 'title', 'tags', 'questions', 'withdrawn')
    cases = [{k: c[k] for k in fields if k in c} for c in json.loads(bank.read_text(encoding='utf-8'))]
    return {'scope': '自编开发样例、规则预期和自动回放；非真实招聘样本，非独立盲评，不能证明学习效果。',
            'version': {str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in
                        (Path(__file__).resolve(), Path(planning.__file__), ROOT / 'xuntu/engine/analysis.py',
                         ROOT / 'xuntu/engine/topics.py', bank)},
            'jd': evaluate_jd(), 'simulated_day_1': DemoDate.today().isoformat(), 'bank_size': len(cases),
            'schedules': replay(cases)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    payload = json.dumps(report(), ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if parser.parse_args().write:
        (ROOT / 'evidence/planning.json').write_text(payload, encoding='utf-8')
    else:
        print(payload, end='')
