"""离线重放真实课件。--baseline 仅在未改动的 V1 上运行一次；--dev 不评新题、不写证据。

仅打印：python -B tools/rag_eval.py [--dev] [--gte 本地模型目录]。
同题重测并更新证据：加 --write。向量对照严格加载，不允许静默回落。
"""
import argparse
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
import json
from importlib.metadata import version
from math import ceil
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from tools.blind_check import PROBES
from tools.build_courses import PAGE_MAP
from tools.evaluate import CASES
from tools.qa_check import measure as qa_check
from xuntu.engine.classifier import TopicClassifier
from xuntu.engine.learning import LearningGenerator
from xuntu.engine.retrieval import Retriever, _materials, load_courses

FIXTURE = ROOT / 'tests/fixtures/rag_v2.json'
REPORT = ROOT / 'evidence/rag_v2.json'
V1_SHA = '3a867735e966727a32d23fe12399b3ec270f3f4c3103dc558eb8a461219df92d'
SEALED_SHA = '6f7707b4f8ef2e5797f918ee5e74eba726cc12f97a981f585911ef379a9c6f0c'
COURSES = ROOT / 'resources/courses'
RETRIEVAL = ROOT / 'xuntu/engine/retrieval.py'
BASELINE_SHA = '1d514ed6fc331e3515473761cb60b26b638ba000a1d58249750b3cd31a6eef95'

# 额外的单页抽查：逐页各两问，先定问题后运行，不并到封存检索指标。另列产品回归。
REVIEW = {
    'python.collections': ('元组的各个位置能重新赋值吗？', '集合和字典如何查找元素？'),
    'python.exceptions': ('异常找不到匹配的 except 会怎样？', 'finally 适合释放资源吗？'),
    'python.functions': ('迭代器耗尽时 next 会怎样？', '生成器遇到 yield 时会怎样？'),
    'sql.ownership': ('为什么不能只按 id 更新记录？', 'SQLite 怎么绑定参数？'),
    'sql.join': ('COUNT(*) 为什么会把零借阅算成一次？', '统计全体读者时，哪个表做左表？'),
    'sql.index': ('复合索引怎么排序？', '额外的索引会占用空间吗？'),
    'sql.transaction': ('原子性如何保证扣库存和写借单一起提交？', '写单失败时怎么回滚？'),
    'sql.normalization': ('函数依赖是什么意思？', 'BCNF 对非平凡依赖有什么要求？'),
    'http.rest': ('幂等请求的响应状态码会不同吗？', 'HTTP 和 REST 分别是什么？'),
    'http.async': ('并发请求会缩短单次传输吗？', '重试前的等待也计时吗？'),
    'ml.svm': ('软间隔允许分错类吗？', '核函数计算什么？'),
    'ml.evaluation': ('混淆矩阵怎么计数？', '降低分类阈值对误报有什么影响？'),
    'ml.overfit': ('过拟合有什么典型信号？', '用全体样本的均值填补缺失为什么会造成数据泄漏？'),
    'ml.regression': ('线性回归的斜率表示什么？', '学习率过大会怎样？'),
    'data.cleaning': ('Pandas 按 id 去重怎么保留最后一条？', '缺失时长直接填 0 会影响平均值吗？'),
    'data.visualization': ('比较类别大小用什么图表？', '研究两项数值的关系用什么图？'),
}


def extra_questions():
    for i, (topic, questions) in enumerate(REVIEW.items()):
        for j, q in enumerate(questions, 1):
            yield f'review-{2 * i + j:02}', 'review', topic, q
    yield 'ui-01', 'ui', 'sql.join', 'LEFT JOIN 为什么能保留没有订单的用户？'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fingerprint(data):
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def cases(dev_only=False):
    if digest(FIXTURE) != SEALED_SHA:
        raise ValueError('题集与封存摘要不一致')
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    data['v1_terms'] = {key: [row[0]] for key, row in CASES.items()}
    data['v1_spoken'] = {}
    for query, key, *_ in PROBES:
        data['v1_spoken'].setdefault(key or 'none', []).append(query)
    result = {}
    for group, items in data.items():
        if dev_only and group not in ('dev', 'v1_terms', 'v1_spoken'):
            continue
        if isinstance(items, list):
            items = {'none': items}
        n = 0
        for key, queries in items.items():
            expected = None
            if key != 'none':
                path, page = PAGE_MAP[key]
                expected = f'{Path(path).name}:{page}'
            for query in queries:
                n += 1
                result[f'{group}-{n:02}'] = (group, query, key if expected else None, expected)
    if len({q for _, q, *_ in result.values()}) != len(result):
        raise ValueError('评测集存在重复问题')
    return result


def summarize(rows, predictions):
    metrics = {}
    for name, (group, _, _, expected) in rows.items():
        if name not in predictions:
            continue
        out = predictions[name]
        m = metrics.setdefault(group, dict(positive=0, top1=0, top3=0, missed=0,
                                           negative=0, rejected=0, false_accepts=0, failures=[]))
        if expected:
            m['positive'] += 1
            m['top1'] += expected in out[:1]
            m['top3'] += expected in out
            m['missed'] += not out
        else:
            m['negative'] += 1
            m['rejected'] += not out
            m['false_accepts'] += bool(out)
        if (expected and expected not in out[:1]) or (not expected and out):
            m['failures'].append(name)
    if 'spoken' in metrics:
        metrics['new'] = {k: sum(metrics[g][k] for g in ('spoken', 'unrelated', 'insufficient') if g in metrics)
                          for k in metrics['spoken'] if k != 'failures'}
    return metrics


def measure(engine, rows, catalog, dev_only=False, first_pages=None):
    def search(row, hinted=False):
        _, query, topic, _ = row
        return engine.search(query=query, knowledge_point_ids=[topic] if hinted else [],
                             catalog=catalog, top_k=3, timeout=10)['materials']

    result = {}
    for condition in (('free',) if isinstance(engine, DenseReference) else ('free', 'hinted')):
        hinted = condition == 'hinted'
        outputs = {}
        for name, row in rows.items():
            if hinted and not row[2]:
                continue
            pages = search(row, hinted)
            outputs[name] = [f"{m['file_name']}:{m['page_number']}" for m in pages]
            if not hinted and first_pages is not None and row[0] in ('spoken', 'terms', 'unrelated', 'insufficient'):
                first_pages[name] = pages[0] if pages else None
        result[condition] = {'metrics': summarize(rows, outputs), 'ranked': outputs}
    if not dev_only:
        workload = [r for r in rows.values() if r[0] in ('spoken', 'unrelated', 'insufficient')]
        for row in workload[:10]:
            search(row)
        ms = []
        for i in range(100):
            start = perf_counter_ns()
            search(workload[i % len(workload)])
            ms.append(round((perf_counter_ns() - start) / 1e6, 3))
        result['warm_ms'] = dict(n=len(ms), median=median(ms), p95=sorted(ms)[ceil(.95 * len(ms)) - 1],
                                 maximum=max(ms), samples=ms)
        if first_pages is not None:
            for name, group, _, query in extra_questions():
                hits = search((group, query, None, None))
                first_pages[name] = hits[0] if hits else None
    return result


class DenseReference:
    """无拒答门槛、无词典、无提示的原始向量最近邻，不能用作问答。"""
    def __init__(self, encoder):
        self.encoder = encoder

    def search(self, *, query, knowledge_point_ids, catalog, top_k, timeout):
        pages = [m for course in catalog if course.get('published', True) for m in _materials(course)]
        docs = [' '.join(m['content'].split()) for m in pages]
        scores = self.encoder.similarities(query, docs, lambda: None)
        order = sorted(range(len(pages)), key=scores.__getitem__, reverse=True)
        return {'materials': [pages[i] for i in order[:top_k]]}


def peak_mib():
    try:
        import resource
    except ImportError:
        return None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / (1024 ** 2 if sys.platform == 'darwin' else 1024), 2)


def vector_experiment(folder, rows, catalog, dev_only, first_pages=None):
    from xuntu.engine.semantic import FILES, LocalGTE
    info = dict(model='Alibaba-NLP/gte-multilingual-base', files=FILES, dimensions=768,
                bytes=sum((folder / f).stat().st_size for f in FILES),
                dependencies={p: version(p) for p in ['tokenizers', 'safetensors', 'numpy', 'scipy']},
                semantic_sha256=digest(ROOT / 'xuntu/engine/semantic.py'),
                implementation='本地权重，NumPy 单句前向，截断到 512 tokens，CLS 归一化；仅缓存课文向量。',
                comparison='dense_raw 纯余弦无门槛，必误推负例；hybrid 为同模型 + 词法改写与置信门槛。',
                peak_note='RSS 是进程历史峰值，非模型独占。load 含文件校验；index 为整库首次编码。',
                peak_before_mib=peak_mib())
    start = perf_counter_ns()
    encoder = LocalGTE(folder)
    info['load_ms'] = round((perf_counter_ns() - start) / 1e6, 3)
    # 模型卡 sentence-transformers 示例，用独立已知余弦核对本地前向计算。
    check = encoder.similarities('what is the capital of China?',
                                 ['how to implement quick sort in python?', '北京', '快排算法介绍'], lambda: None)
    reference = [.301699698, .750387013, .320308506]
    info['model_card'] = dict(reference=reference, actual=check)
    if max(abs(a - b) for a, b in zip(reference, check, strict=True)) > 1e-4:
        raise ValueError('模型卡示例核对失败')
    start = perf_counter_ns()
    for course in catalog:
        for item in _materials(course):
            encoder.document(' '.join(item['content'].split()))
    info['index_ms'] = round((perf_counter_ns() - start) / 1e6, 3)
    documents = [' '.join(p['content'].split()) for c in catalog for p in _materials(c)]
    info['dev_peaks'] = {name: max(encoder.similarities(q, documents, lambda: None))
                         for name, (group, q, *_) in rows.items() if group == 'dev'}
    print('dense_raw')
    info['dense_raw'] = run(DenseReference(encoder), rows, catalog, dev_only)
    print('hybrid')
    info['hybrid'] = run(Retriever(encoder=encoder), rows, catalog, dev_only, first_pages)
    info['peak_after_mib'] = peak_mib()
    return info


def svm_reference(rows):
    classifier = TopicClassifier(ROOT / 'resources/train.json')
    raw, gated = {}, {}
    for name, (_, query, *_rest) in rows.items():
        raw[name] = [classifier.infer(query)[0]]
        label = classifier.predict(query)
        gated[name] = [label] if label else []
    # 类别不是页码；只统计单标签命中和拒识。
    by_topic = {k: (g, q, t, t) for k, (g, q, t, _) in rows.items()}
    metrics = {mode: summarize(by_topic, pred) for mode, pred in [('raw', raw), ('gated', gated)]}
    for groups in metrics.values():
        for m in groups.values():
            del m['top3']
    return metrics


def run(engine, rows, catalog, dev_only=False, first_pages=None):
    result = measure(engine, rows, catalog, dev_only, first_pages)
    for key, m in result['free']['metrics'].items():
        if key in ('new', 'dev', 'v1_terms', 'v1_spoken'):
            print(key, {k: v for k, v in m.items() if k != 'failures'})
    if not dev_only:
        print('P95 ms', result['warm_ms']['p95'])
    return result


@lru_cache(maxsize=32)
def original_page(path, number):
    """独立重读原件，不使用入库正文或检索器的切段、清洗函数。"""
    if path.suffix == '.pdf':
        import pymupdf
        with pymupdf.open(path) as doc:
            text = doc[number - 1].get_text()
    else:
        from pptx import Presentation
        slide = Presentation(path).slides[number - 1]
        text = '\n'.join(shape.text for shape in slide.shapes if shape.has_text_frame)
    return ''.join(text.split())


def locate(page, markdown):
    relative = Path(page['course_id']) / page['file_name']
    physical = page['page_number']
    text = original_page(COURSES / relative, physical)
    spans = []
    for block in markdown.split('\n\n'):
        if block.startswith('> '):
            quote = ''.join(block[2:].split())
            start = text.find(quote)
            spans.append([start, start + len(quote)] if quote and start >= 0 else None)
    return dict(file=relative.as_posix(), page=physical, spans=spans,
                located=bool(spans) and all(spans) and markdown.endswith('来源：' + page['source']))


def audit_counts(records):
    totals = {}
    for row in records:
        for method in row['methods']:
            for group in [row['group'], 'all']:
                counts = totals.setdefault(method, {}).setdefault(group, dict(
                    questions=0, no_page=0, answer_refused=0, grounded=0, located=0, marked_partial=0,
                    reviewed=0, supported=0, complete=0, should_have_refused=0))
                counts['questions'] += 1
                counts['no_page'] += row['top1'] is None
                counts['answer_refused'] += row['top1'] is not None and not row['grounded']
                if not row['grounded']:
                    continue
                counts['grounded'] += 1
                counts['located'] += row['citation']['located']
                counts['marked_partial'] += row['partial']
                if row['review']:
                    counts['reviewed'] += 1
                    counts['supported'] += row['review']['supported']
                    counts['complete'] += row['review']['complete']
                    counts['should_have_refused'] += row['review']['must_refuse']
    return totals


def audit_answers(rows, first_pages, previous):
    questions = rows.copy()
    for name, group, topic, q in extra_questions():
        path, physical = PAGE_MAP[topic]
        questions[name] = group, q, topic, f'{Path(path).name}:{physical}'
    if len({q for _, q, *_ in questions.values()}) != len(questions):
        raise ValueError('抽查与已有题目重复')
    reviews = {r['fingerprint']: r['review'] for r in previous.get('rows', []) if r['review']}
    generator = LearningGenerator()
    records = {}
    for method, predictions in first_pages.items():
        for name, page in predictions.items():
            group, query, _, expected = questions[name]
            row = dict(id=name, group=group, question=query, expected=expected, top1=None,
                       grounded=False, partial=None, answer=None, citation=None)
            if page is not None:
                result = generator.answer(job={}, knowledge_point={}, materials=[page],
                                          question=query, history=[], timeout=30)
                md = result['markdown']
                row.update(top1=f"{page['file_name']}:{page['page_number']}", answer=md,
                           grounded=result['grounded'], partial='没有直接说明问题的全部细节' in md,
                           citation=locate(page, md) if result['grounded'] else None)
            key = fingerprint(row)
            if key not in records:
                records[key] = dict(**row, fingerprint=key, methods=[], review=reviews.get(key))
            records[key]['methods'].append(method)
    entries = list(records.values())
    return dict(protocol='逐条用无提示实测首位单页、空历史和 30 秒超时抽取；不跳过错页，不递补。'
                         '无页不生成。两种方法相同记录合并，按方法分别计数。review 组另编每页两问，ui 为产品回归，均不进入封存指标。',
                locator='另开原件：PDF get_text 或 PPTX 当前幻灯片文本框顺序；去排版空白。spans 是各段在物理页从零开始的字符区间 [start,end)，'
                        'null 表示找不到。located 另要求出处相符；不代表回答正确。',
                review_note='review 为开发助手阅读问题和原段后单独给出的逐条判断，非独立出题者、非真人或盲评。'
                            'supported 看引文能否支持切题的主要断言，不把同页或逐字相同当作支持；complete 另看能否答全，'
                            'must_refuse 表示连相关的部分回答也不应给。null 不计入 reviewed。仅沿用问题、预期页、实际首位、回答及定位摘要完全一致的评语。',
                counts=audit_counts(entries), rows=entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--baseline', action='store_true')
    mode.add_argument('--dev', action='store_true')
    mode.add_argument('--write', action='store_true', help='用本次实验更新 current；保留原基线')
    parser.add_argument('--gte', type=Path, help='本地 gte-multilingual-base 目录，需 tokenizers、safetensors')
    args = parser.parse_args()
    rows = cases(args.dev)
    catalog = load_courses(COURSES)
    if args.dev:
        run(Retriever(encoder=None), rows, catalog, True)
        if args.gte:
            vector_experiment(args.gte, rows, catalog, True)
        return
    inputs = [FIXTURE, ROOT / 'resources/train.json', ROOT / 'xuntu/engine/topics.py',
              ROOT / 'xuntu/engine/classifier.py', *(COURSES / path for path, _ in PAGE_MAP.values())]
    frozen = dict(inputs={str(p.relative_to(ROOT)): digest(p) for p in dict.fromkeys(inputs)},
                  questions_sha256=sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest())
    env = dict(python=platform.python_version(), system=platform.platform(), machine=platform.machine())
    if args.baseline:
        if REPORT.exists() or digest(RETRIEVAL) != V1_SHA:
            raise ValueError('仅允许使用未改动的 V1 首次记录基线')
        report = dict(scope='自编固定题，作者也参与开发；非独立盲测、非真人验收。dev 用于开发，v1_* 为旧题回归。',
                      protocol={'new': 'spoken 64；unrelated 24 + insufficient 6。terms 单列，不并入。',
                                'free': '全库，无知识点提示，取前三，文件名与物理页同时正确才算命中。',
                                'hinted': '全库，传入正确知识点 ID，仅域内，不能与自由检索混为一谈。',
                                'counts': 'top1/top3 均为命中数，分母 positive（含拒答）；missed 是域内拒答数。negative 仅空结果算拒答。',
                                'svm': '原始及带门槛分类器用知识点 ID 计分，不是检索命中。',
                                'latency': '材料已导入，质量评测后再预热 10 次。按新题顺序循环，100 次单线程自由检索；P95 取排序第 95 个。',
                                'qa': '仅核验 V1 问答逐字引文和出处，不等于解释正确。多轮及跨页未纳入新题。'},
                      sealed=frozen, cases={k: dict(group=g, query=q, topic=t, page=p) for k, (g, q, t, p) in rows.items()},
                      baseline=dict(start=now(), environment=env, retrieval_sha256=V1_SHA,
                                    evaluator_sha256=digest(Path(__file__))))
        report['baseline']['tfidf'] = run(Retriever(), rows, catalog)
        report['baseline']['svm'] = svm_reference(rows)
        report['baseline']['end'] = now()
    else:
        report = json.loads(REPORT.read_text(encoding='utf-8'))
        baseline = {k: v for k, v in report.items() if k != 'current'}
        if report['sealed'] != frozen or fingerprint(baseline) != BASELINE_SHA:
            raise ValueError('基线、问题或课件已变更，不作同题对照')
        old = report.get('current', {})
        if args.write and 'vectors' in old and not args.gte:
            parser.error('已有向量对照；更新时请同时指定 --gte，或去掉 --write 仅测默认路径')
        print('V1', report['baseline']['tfidf']['free']['metrics']['new'])
        print('offline')
        first_pages = {'offline': {}}
        current = dict(start=now(), environment=env, retrieval_sha256=digest(RETRIEVAL),
                       evaluator_sha256=digest(Path(__file__)),
                       initial=old.get('initial'),
                       calibration_trial=old.get('calibration_trial'),
                       repeat='在同题上对首轮策略复测，非新盲测。initial 为首次记录，calibration_trial 为未采用的全局门槛实验。',
                       offline_note='默认路径：中文概念扩展 + 词法，不加载神经网络。提示检索保留 V1 硬过滤。',
                       offline=run(Retriever(encoder=None), rows, catalog, first_pages=first_pages['offline']))
        if args.gte:
            first_pages['hybrid'] = {}
            current['vectors'] = vector_experiment(args.gte, rows, catalog, False, first_pages['hybrid'])
        current['answer_audit'] = audit_answers(rows, first_pages, old.get('answer_audit', {}))
        print('top1 answers', {k: m['all'] for k, m in current['answer_audit']['counts'].items()})
        current['end'] = now()
        report['current'] = current
    qa = qa_check()
    report['baseline' if args.baseline else 'current']['qa'] = {k: v for k, v in qa.items() if k != 'rows'}
    print('qa', qa['cited'], qa['verbatim'], '/', qa['count'])
    if args.baseline or args.write:
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
