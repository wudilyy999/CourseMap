"""离线生成两份独立的判题评阅表与一份引文核对表；不替任何人填写。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.engine.retrieval import _read_pages

LABELS = {'pass': '通过', 'partial': '待补充', 'incorrect': '存在错误', 'uncertain': '待确认'}
FACTS = ['引文能定位', '原文支持切题的主要断言', '已答全问题', '本应拒答']


def digest(data):
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def materials():
    def read(name):
        return json.loads((ROOT / name).read_text(encoding='utf-8'))
    bank = {c['id']: c for c in read('resources/cases.json')}
    pack = read('evidence/cases_v2.json')
    for filename, expected in pack['sha256'].items():
        if sha256((ROOT / filename).read_bytes()).hexdigest() != expected:
            raise ValueError('题包已变化，请先重测 cases_eval。')
    grading, answers = {}, {}
    for item in pack['results']:
        if item['group'] == '复测':
            continue  # 不向评阅人发放封存的迁移题。
        case = bank[item['id']]
        criteria = '\n'.join(f"{r['name']}：{r['reason']}" for r in case['rubric'])
        row = [case['questions'][0], item['answer'], criteria]
        code = digest(row)
        grading[code], answers[code] = row, item['actual']
    pages = {}
    for path in sorted((ROOT / 'resources/courses').glob('*/*')):
        if path.suffix in ('.pdf', '.pptx'):
            for i, text in enumerate(_read_pages(path), 1):
                pages[f'{path.name}:{i}'] = text
    audit = read('evidence/rag_v2.json')['current']['answer_audit']
    rows = [r for r in audit['rows'] if r['grounded'] and 'offline' in r['methods']]
    # 固定抽样：优先真实检索遇到的口语与负例，剩余名额按问题摘要补齐。与判断结果无关。
    rows.sort(key=lambda r: (r['group'] not in ('spoken', 'unrelated', 'insufficient'), digest(r['id'])))
    qa = {}
    for item in rows[:30]:
        row = [item['question'], item['answer'], item['top1'] + '\n' + pages[item['top1']]]
        qa[digest(row)] = row
    if len(grading) != 60 or len(qa) != 30:
        raise ValueError('评阅资料数量变化，请重新确认抽样方案。')
    return {'A': grading, 'B': grading, 'C': qa}, answers


def generate(folder):
    sets, _ = materials()
    template = (ROOT / 'tools/peer_review.html').read_text(encoding='utf-8')
    folder.mkdir(parents=True, exist_ok=False)
    for name, items in sets.items():
        info = dict(form=name, version=digest(items), labels=LABELS, facts=FACTS,
                    rows=[[k, *items[k]] for k in sorted(items, key=lambda k: digest(name + k))])
        body = json.dumps(info, ensure_ascii=False).replace('<', r'\u003c')
        filename = '引文核对' if name == 'C' else '判题评阅'
        (folder / f'{name}_{filename}.html').write_text(template.replace('/*DATA*/null', body), encoding='utf-8')


def compare(submitted):
    sets, answers = materials()
    collected = {}
    for item in submitted:
        form = item['form']
        if form not in sets or form in collected or item['version'] != digest(sets[form]):
            raise ValueError('重复提交或表单版本不一致。')
        results = item['results']
        if not isinstance(results, dict) or results.keys() != sets[form].keys():
            raise ValueError('份数或题号不匹配。')
        for values in results.values():
            width = len(FACTS) if form == 'C' else 1
            allowed = ('是', '否') if form == 'C' else LABELS
            if not isinstance(values, list) or len(values) != width or not all(v in allowed for v in values):
                raise ValueError('判断不完整或选项不合法。')
        collected[form] = results
    report = {'说明': '自编样例；工具不验证签名、人数或评阅独立性。分歧需人工复核，不能只报共识子集。'}
    if 'A' in collected or 'B' in collected:
        if not {'A', 'B'} <= collected.keys():
            raise ValueError('判题须由 A、B 分别提交。')
        a, b = ({k: v[0] for k, v in collected[x].items()} for x in 'AB')
        for name, left, right in [('双人', a, b), ('A 与系统', a, answers), ('B 与系统', b, answers)]:
            diff = {k: [left[k], right[k]] for k in left if left[k] != right[k]}
            report[name] = {'分母': len(left), '一致': len(left) - len(diff), '分歧': diff}
        report['待确认份数'] = {k: list(data.values()).count('uncertain') for k, data in [('A', a), ('B', b), ('系统', answers)]}
    if 'C' in collected:
        report['引文核对'] = {'分母': len(collected['C']), **{field: sum(v[i] == '是' for v in collected['C'].values())
                                                    for i, field in enumerate(FACTS)}}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--make', type=Path, help='新建一个目录，生成 A、B、C 三个自包含网页')
    mode.add_argument('--compare', nargs='+', type=Path, help='输入 A+B，或 C，或三份评阅结果 JSON')
    args = parser.parse_args()
    try:
        if args.make:
            generate(args.make)
            print('已生成空白评阅工具，未填写任何选项：', args.make)
        else:
            result = compare([json.loads(p.read_text(encoding='utf-8')) for p in args.compare])
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))
