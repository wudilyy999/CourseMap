"""稳定知识点 ID 与实际入库课程解耦；只用原页中的明确术语建立阅读关联。"""
from copy import deepcopy
from functools import lru_cache
import re

from .retrieval import _materials


# 候选限制避免把操作系统的索引、数据库的函数依赖等误作其他领域知识。
RULES = {
    'python.collections': (('ml', 'embedded', 'cloud', 'os'), r'\b(?:dict|tuple|list|dictionary)\b|字典|元组|列表'),
    'python.exceptions': (('ml', 'embedded', 'cloud', 'os'), r'\b(?:try|except|ValueError)\b|异常处理'),
    'python.functions': (('ml', 'embedded', 'cloud', 'os'), r'\b(?:yield|generator|iterator|def)\b|迭代器|生成器'),
    'sql.ownership': (('database',), r'\bSQL\b|\bSELECT\s|关系代数|relational\s+algebra'),
    'sql.join': (('database',), r'\bJOIN\b|GROUP\s+BY|关联查询|聚合查询'),
    'sql.index': (('database',), r'\bind(?:ex|ices|exes)\b|B\+\s*tree|索引|查询优化'),
    'sql.transaction': (('database', 'cloud'), r'\btransactions?\b|\bACID\b|isolation\s+level|数据库事务'),
    'sql.normalization': (('database',), r'\bnormali[sz]ation\b|normal\s+form|\bBCNF\b|\b[123]NF\b|函数依赖|范式'),
    'http.rest': (('cloud',), r'\bhttps?\b(?!\s*[:/])|\bRESTful\b|\bREST\s+API\b|REST\s*接口'),
    'http.async': (('cloud', 'os'), r'\basynchronous\b|\btimeout\b|\bretr(?:y|ies)\b|异步|超时|重试'),
    'ml.svm': (('ml',), r'\bSVM\b|support\s+vector\s+machines?|支持向量机'),
    'ml.evaluation': (('ml',), r'confusion\s+matrix|\bprecision\b|\brecall\b|\bF1\b|混淆矩阵|精确率|召回率'),
    'ml.overfit': (('ml',), r'overfitting|cross[\s-]*validation|regulari[sz]ation|过拟合|交叉验证|正则化'),
    'ml.regression': (('ml',), r'linear\s+regression|gradient\s+descent|线性回归|梯度下降'),
    'data.cleaning': (('ml',), r'\bpandas\b|missing\s+(?:values?|data)|data\s+(?:cleaning|preprocessing)|缺失值|数据清洗|数据预处理'),
    'data.visualization': (('ml', 'cloud'), r'\bmatplotlib\b|data\s+visuali[sz]ation|数据可视化|图表选择'),
}
PATTERNS = {key: re.compile(pattern, re.I) for key, (_, pattern) in RULES.items()}


def imported_catalog(catalog, documents):
    names = {(d['course_id'], d['file_name']) for d in documents}
    result = []
    for course in catalog:
        pages = [p for p in _materials(course) if (course['id'], p['file_name']) in names]
        if pages:
            result.append({**course, 'content': '\n\n'.join(
                f"## 来源：{p['file_name']} · 第 {p['page_number']} 页\n\n{p['content']}" for p in pages)})
    return result


@lru_cache(maxsize=2)
def _evidence(catalog):
    result = {key: [] for key in RULES}
    for cid, title, content in catalog:
        relevant = [key for key, (candidates, _) in RULES.items() if cid in candidates]
        if not relevant:
            continue
        candidates = {key: [] for key in relevant}
        for page in _materials({'id': cid, 'title': title, 'content': content}):
            text = page['content']
            for key in relevant:
                if key.startswith('python.') and not re.search(r'\bPython\b', text, re.I):
                    continue
                if key == 'http.async' and not re.search(r'network|request|response|server|client|I/O|网络|请求|超时', text, re.I):
                    continue
                match = PATTERNS[key].search(text)
                if match:
                    candidates[key].append((len(PATTERNS[key].findall(text)), min(len(text), 1500),
                        {'course_id': cid, 'file_name': page['file_name'],
                        'page_number': page['page_number'],
                        'quote': text[max(0, match.start() - 45):match.end() + 100].strip()}))
        for key, pages in candidates.items():
            result[key].extend(p[2] for p in sorted(pages, key=lambda p: (-p[0], -p[1]))[:2])
    for key, pages in result.items():
        priority = RULES[key][0]
        pages.sort(key=lambda p: priority.index(p['course_id']))
    return result


def relink(job, catalog, documents):
    """返回当前阅读关联；不覆盖原始分析、人工复核或历史课程快照。"""
    if not documents:
        return job  # 尚未导入真实课件的独立演示库仍使用原课程。
    job = deepcopy(job)
    index = _evidence(tuple((c['id'], c['title'], c['content'])
                           for c in imported_catalog(catalog, documents)))
    for point in job.get('knowledge_points', []):
        evidence = deepcopy(index.get(point['id'], []))
        point['course_ids'] = list(dict.fromkeys(p['course_id'] for p in evidence))
        point['course_evidence'] = evidence
        point['course_link_note'] = ('按真实 PDF 原页术语关联阅读' if evidence
                                    else '已导入的真实 PDF 尚未找到该知识点依据')
    job['course_ids'] = list(dict.fromkeys(cid for p in job.get('knowledge_points', []) for cid in p['course_ids']))
    job['course_link_version'] = 'imported-pdf-v1'
    return job
