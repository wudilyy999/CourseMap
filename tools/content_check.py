"""离线验收：逐张题卡重读物理页、核对技术依据、检查同岗线索，逐个招聘摘要试排。"""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
from xuntu.application_service import ApplicationService
from xuntu.coach import Coach, ROLES, _page_tool, related
from xuntu.engine.retrieval import _read_pages


def audit(folder):
    service = ApplicationService(Path(folder) / 'audit.db', demo=True)
    service.login('student', 'Demo12345!')
    coach = Coach(service)
    sources = coach.sources
    docs = {s['url']: s['id'] for s in sources if s['kind'] == '技术文档'}
    # 总页引用可以落在目录中同页的具体章节，反向则不作未查锚点的承诺。
    for url, key in list(docs.items()):
        docs.setdefault(url.partition('#')[0], key)
    cards, jobs = [], []
    for card in coach.bank.values():
        cid = card['point'].split('.')[0]
        path = ROOT / 'resources' / 'courses' / cid / (cid + ('.pptx' if cid == 'http' else '.pdf'))
        raw = list(_read_pages(path))[card['page']-1]
        quote, citation = _page_tool(service, card).call()
        matched = related(card, sources)
        refs = list(dict.fromkeys([card['reference'], *card.get('references', [])]))
        cards.append(dict(id=card['id'], role=card['role'], citation=citation,
            original=quote == card['quote'] and ''.join(quote.split()) in ''.join(raw.split())
                     and f'{path.name} · 第 {card["page"]} 页' in citation,
            docs=[docs[url] for url in refs if url in docs], missing_refs=[u for u in refs if u not in docs],
            jobs=[s['id'] for s in matched if s['kind'] == '招聘'],
            stories=[s['id'] for s in matched if s['kind'] == '亲历']))
    for s in sources:
        if s['kind'] != '招聘':
            continue
        title = ROLES[s['role']] + ' · 摘要 ' + s['id'] + ' · ' + s['title']
        row = dict(id=s['id'], role=s['role'], trial=False)
        try:
            job = service.analyze_job(title[:120], s['note'])
            view = coach.view(job['id'])
            row.update(course_points=len(job['knowledge_points']), inferred=view['profile']['role'])
            if view['profile']['role'] != s['role']:
                view = coach.view(job['id'], role=s['role'])
            row['automatic'] = bool(view['plan'])
            if view['available']:
                first = view['plan'][0]['case_id'] if view['plan'] else view['available'][0]
                coach.start(view, first)
                row.update(trial=True, first=first)
        except ValueError as exc:
            if getattr(exc, 'code', '') != 'NO_KNOWLEDGE_POINTS':
                raise
            row.update(error=str(exc), unsupported=True)
        jobs.append(row)
    return dict(scope='仅查离线版本。原页匹配忽略空白，链接匹配到同一文档，总页允许对应到同页锚点；同方向共同标签不保证直接考过。试练使用已含方向的编辑摘要标题，不是盲测。',
                pack=coach.version, sources=dict(Counter(s['kind'] for s in sources)),
                duplicate_urls=[u for u, n in Counter(s['url'] for s in sources).items() if n > 1],
                coverage={k: sum(bool(c[k]) for c in cards) for k in ('original', 'docs', 'jobs', 'stories')},
                automatic=sum(bool(j.get('automatic')) for j in jobs), trial=sum(j['trial'] for j in jobs), cases=cards, jobs=jobs)


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        report = audit(tmp)
    print({k: v for k, v in report.items() if k not in ('cases', 'jobs')})
    for c in report['cases']:
        if not c['original'] or c['missing_refs'] or not c['stories']:
            print(c['id'], c['original'], c['missing_refs'], c['stories'])
    print([j for j in report['jobs'] if not j['trial'] or j.get('inferred') != j['role']])
    if '--write' in sys.argv:
        (ROOT / 'evidence/content_v2.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    if (report['duplicate_urls'] or any(not j['trial'] and not j.get('unsupported') for j in report['jobs']) or
            any(not c['original'] or c['missing_refs'] for c in report['cases'])):
        raise SystemExit('题包或摘要试练存在待处理问题。')
