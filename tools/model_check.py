"""选做：在本机服务启动后用临时库测生成，分别记录引句通过、退回摘录和无据拒答。"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from xuntu.application_service import ApplicationService
from xuntu.config import Settings


def measure(provider, model):
    settings = Settings(provider=provider, model=model)
    rows = []
    with TemporaryDirectory() as temp:
        s = ApplicationService(Path(temp) / 'probe.sqlite3', demo=True, settings=settings)
        s.login('student', 'Demo12345!')
        s.analyze_job('技术实习', '熟悉 SVM、SQL 多表关联查询、Python 数据结构。')
        for topic, query in [('ml.svm', None), ('ml.svm', '什么是支持向量？'),
                             ('sql.join', 'LEFT JOIN 没有匹配时会怎样？'),
                             ('python.collections', '字典和列表怎么选？'),
                             ('ml.svm', '今天中午吃什么？')]:
            cid = topic.split('.')[0]
            start = perf_counter()
            text = s.ask_question(cid, topic, query) if query else s.generate_lecture(cid, topic)
            status = ('supplement' if '### 本机模型补充' in text else
                      'fallback' if '已保留离线结果' in text else 'no_supplement')
            rows.append(dict(topic=topic, input=query or '生成讲义', status=status,
                             seconds=round(perf_counter()-start, 3), output=text))
        assert rows[-1]['status'] == 'no_supplement' and '没有足够依据' in rows[-1]['output']
        assert all('来源' in r['output'] for r in rows[:-1])
        return dict(at=datetime.now().astimezone().isoformat(timespec='seconds'), provider=s.mode,
                    model=model, temperature=settings.temperature, timeout=settings.timeout,
                    scope='本机实际服务，构造题。补充仅表示格式、引句、词项重合及非原句重复检查通过，不代表解释正确。',
                    supplements=sum(r['status'] == 'supplement' for r in rows),
                    fallbacks=sum(r['status'] == 'fallback' for r in rows), cases=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', default='local-api', choices=('local-api', 'ollama'))
    parser.add_argument('--model', default='qwen2.5:0.5b')
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/local-model.json')
    args = parser.parse_args()
    try:
        data = measure(args.provider, args.model)
    except ValueError as exc:
        parser.exit(1, f'模型实测失败：{exc}\n')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('实测：', data['provider'], data['model'], '引文通过', data['supplements'], '回退', data['fallbacks'])
