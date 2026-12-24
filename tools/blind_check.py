"""离线迁移探针：自动构造，非人类评测，未用于调参。按原样保留全部成败。"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))

from xuntu.engine.classifier import TopicClassifier
from xuntu.engine.retrieval import Retriever, load_courses


# 先固定口语问题和手标答案；页码从 1 开始，分别指 PDF 物理页和 PPTX 幻灯片。
PROBES = (
    ('我得记下每个球员进了几个球，名字当键、进球数当值，用字典合适吗？', 'python.collections', 'python.pdf', 1),
    ('年龄那栏有人填了个“保密”，转 int 就崩了，except 里该怎么接住？', 'python.exceptions', 'python.pdf', 2),
    ('日志十几个 G，能让生成器每次只吐一行，别一下全塞内存吗？', 'python.functions', 'python.pdf', 3),
    ('我就把网址末尾的订单号改了一位，咋连别人的订单也看到了？', 'sql.ownership', 'sql.pdf', 1),
    ('我想按班统计报名人数，没人报名的班也要列个零，得用哪种 JOIN？', 'sql.join', 'sql.pdf', 2),
    ('给手机号建完索引还在扫整张表，是我查的姿势不对吗？', 'sql.index', 'sql.pdf', 3),
    ('钱已经扣了，发券却失败了，有没有办法让这两步要成一起成，要撤一起撤？', 'sql.transaction', 'sql.pdf', 4),
    ('一个供应商换个电话，几百行采购单都得改，这张表该不该拆开呀？', 'sql.normalization', 'sql.pdf', 5),
    ('我把头像换成同一张照片，连发两遍 PUT 和连发两遍 POST 有啥不一样？', 'http.rest', 'http.pptx', 1),
    ('查快递的接口老超时，我想再试两回，又不想让窗口卡住，咋办？', 'http.async', 'http.pptx', 2),
    ('SVM 画那条线的时候，离线老远的点也算数吗？', 'ml.svm', 'ml.pdf', 1),
    ('十条垃圾短信拦下八条，还错拦了两条正常的，这个召回率咋算？', 'ml.evaluation', 'ml.pdf', 2),
    ('练习题几乎全对，一换成新样本就不行了，这算把答案背下来了吗？', 'ml.overfit', 'ml.pdf', 3),
    ('我拿面积估房租，跑梯度下降时误差反倒越跑越大，是步子迈大了？', 'ml.regression', 'ml.pdf', 4),
    ('同一台传感器同一分钟传了两遍，Pandas 里能只留后到的那条吗？', 'data.cleaning', 'data.pdf', 1),
    ('我得给老板看这半年每周的客流起伏，用柱子还是画条线更直观？', 'data.visualization', 'data.pdf', 2),
    ('我刚学吉他，左手一换和弦就按不响，咋练啊？', None, None, None),
    ('这盆薄荷的叶子都黄了，是不是水浇多了？', None, None, None),
    ('大衣洗完缩水了，还有办法弄回原来的尺寸吗？', None, None, None),
    ('我和房东的租房合同快到期了，续租押金还要再交一遍吗？', None, None, None),
)
TOP_K = 3


def measure():
    catalog = load_courses(ROOT / 'resources/courses')
    retriever = Retriever()
    # 仅由原分类器加载随包训练数据，不用训练样本生成问题或推导期望。
    svm = TopicClassifier(ROOT / 'resources/train.json')
    rows = []
    for query, topic, filename, page in PROBES:
        materials = retriever.search(query=query, knowledge_point_ids=[], top_k=TOP_K,
                                     catalog=catalog, timeout=10)['materials']
        raw, support, margin = svm.infer(query)
        gated = svm.predict(query)
        rank = next((i for i, m in enumerate(materials, 1)
                     if topic and (m['file_name'], m['page_number']) == (filename, page)), None)
        rows.append({
            'input': query,
            'expected': {'topic': topic, 'file_name': filename, 'page_number': page},
            'actual': {
                'retrieval': [{k: m[k] for k in ('course_id', 'file_name', 'page_number', 'similarity')}
                              for m in materials],
                'svm_raw': raw, 'svm_gated': gated, 'support': support, 'margin': margin,
            },
            'expected_page_rank': rank,
            'correct': {'retrieval': rank == 1 if topic else not materials,
                        'svm_raw': raw == topic, 'svm_gated': gated == topic},
        })

    positives = [r for r in rows if r['expected']['topic'] is not None]
    unrelated = [r for r in rows if r['expected']['topic'] is None]
    metrics = {'in_scope': len(positives), 'unrelated': len(unrelated)}
    for method in ('retrieval', 'svm_raw', 'svm_gated'):
        hits = sum(r['correct'][method] for r in positives)
        missed = sum(not r['actual'][method] for r in positives)
        rejected = sum(r['correct'][method] for r in unrelated)
        metrics[method] = {
            'in_scope_correct': hits, 'in_scope_wrong': len(positives) - hits - missed,
            'in_scope_rejected': missed, 'in_scope_accuracy': hits / len(positives),
            'unrelated_rejected': rejected, 'unrelated_false_accepts': len(unrelated) - rejected,
        }
    metrics['retrieval']['top3_hits'] = sum(r['expected_page_rank'] is not None for r in positives)
    return {
        'scope': '自动构造的口语迁移探针，不是人类评测；问题与手标期望在运行前固定，未用于调参。保留失败，不代表真实用户总体表现。',
        'protocol': {
            'retrieval': '全目录自由检索，不传知识点提示。首条文件名和物理页码同时正确才计命中，另报前三命中数。',
            'knowledge_point_ids': [], 'top_k': TOP_K,
            'svm_raw': 'TopicClassifier.infer 原始最高类别，无拒识能力。',
            'svm_gated': 'TopicClassifier.predict，沿用现有支持度和分类间隔门槛。',
            'unrelated': '期望为空；检索无结果或分类器返回 null 才算正确拒识。',
        },
        'metrics': metrics, 'cases': rows,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?', type=Path, default=ROOT / 'evidence/transfer.json')
    output = parser.parse_args().output
    report = measure()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(output, report['metrics'])
