"""从两份已保存的预测计算分类指标；不重新训练、筛题或修改原始结果。"""
import argparse
import json
from pathlib import Path

from sklearn.metrics import accuracy_score, precision_recall_fscore_support

ROOT = Path(__file__).resolve().parents[1]


def summarize(records, labels):
    expected, raw, gated = zip(*records)
    if sorted(expected) != labels:
        raise ValueError('每组应恰好包含 16 个不同知识点，各 1 个样例。')
    results = {}
    for name, predictions in (('raw', raw), ('gated', gated)):
        predicted = [p or 'abstain' for p in predictions]
        p, r, f, _ = precision_recall_fscore_support(
            expected, predicted, labels=labels, average='macro', zero_division=0)
        results[name] = dict(n=len(expected), correct=sum(a == b for a, b in zip(expected, predicted)),
                             rejected=predicted.count('abstain'), accuracy=accuracy_score(expected, predicted),
                             macro_precision=float(p), macro_recall=float(r), macro_f1=float(f))
    return results


def report(folder):
    read = lambda name: json.loads((folder / name).read_text(encoding='utf-8'))
    dev = read('evaluation.json')['retrieval_and_classifier']
    transfer = read('transfer.json')['cases']
    labels = sorted(json.loads((ROOT / 'resources/train.json').read_text(encoding='utf-8')))
    return {
        'scope': '仅域内题，按真实类别等权宏平均，零分母记 0，拒答计错且不作为额外类别。域外题单独统计。',
        'paraphrases': summarize([(r['topic'], r['svm_raw'][0], r['svm_pred']) for r in dev], labels),
        'transfer': summarize([(r['expected']['topic'], r['actual']['svm_raw'], r['actual']['svm_gated'])
                               for r in transfer if r['expected']['topic']], labels),
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, nargs='?', default=ROOT / 'evidence')
    print(json.dumps(report(parser.parse_args().folder), indent=2, ensure_ascii=False, allow_nan=False))
