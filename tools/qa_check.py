"""记录逐题检索与问答；衡量是否给出可核对的引文，不把返回文字等同于答对。"""
import json
import hashlib
from pathlib import Path
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
from tools.evaluate import CASES, TOPICS
from xuntu.engine.retrieval import load_courses, Retriever
from xuntu.engine.learning import LearningGenerator


def measure():
    catalog = load_courses(ROOT / 'resources/courses')
    generator, retriever = LearningGenerator(), Retriever()
    rows = []
    for key, (query, _) in CASES.items():
        point = {'id':key, 'title':TOPICS[key][0]}
        courses = [c for c in catalog if c['id'] == key.partition('.')[0]]
        materials = retriever.search(query=point['title'] + ' ' + query, knowledge_point_ids=[key],
                                     catalog=courses, top_k=3, timeout=10)['materials']
        result = generator.answer(knowledge_point=point, materials=materials, job={}, question=query,
                                  history=[], timeout=2)
        quotes = [block[2:] for block in result['markdown'].split('\n\n') if block.startswith('> ')]
        verified = bool(quotes) and any(m['source'] in result['markdown'] and all(q in m['content'] for q in quotes)
                                        for m in materials)
        rows.append({'point':key, 'question':query, 'sources':[m['source'] for m in materials],
                     'cited':bool(result.get('grounded') and any(m['source'] in result['markdown'] for m in materials)),
                     'verbatim':verified, 'partial':'没有直接说明问题的全部细节' in result['markdown'],
                     'answer':result['markdown']})
    digest = hashlib.sha256((ROOT / 'xuntu/engine/learning.py').read_bytes()).hexdigest()
    return {'at':datetime.now().astimezone().isoformat(timespec='seconds'), 'learning_sha256':digest,
            'count':len(rows), 'cited':sum(r['cited'] for r in rows),
            'verbatim':sum(r['verbatim'] for r in rows), 'partial':sum(r['partial'] for r in rows), 'rows':rows}


if __name__ == '__main__':
    path = Path(sys.argv[1]) if len(sys.argv)>1 else ROOT / 'artifacts/qa.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    findings = measure()
    path.write_text(json.dumps(findings, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print('可定位来源的回应', findings['cited'], '/', findings['count'])
