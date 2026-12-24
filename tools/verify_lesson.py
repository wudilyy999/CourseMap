"""对 LEFT JOIN 课件做独立行为核对；只执行此脚本内固定的微型实验，不执行用户或模型输出。"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pymupdf

ROOT = Path(__file__).resolve().parents[1]


def check():
    question = 'LEFT JOIN 没有匹配时会怎样？'
    claim = 'LEFT JOIN 保留所有左表行。没有匹配时，右表的列用 NULL 补齐。'
    with pymupdf.open(ROOT / 'resources/courses/sql/sql.pdf') as pdf:
        page = pdf[1].get_text()
    assert claim in page
    outputs = {}
    for stage in ('qa_initial', 'qa_final'):
        records = json.loads((ROOT / 'evidence' / f'{stage}.json').read_text(encoding='utf-8'))
        row = next(r for r in records['rows'] if r['question'] == question)
        outputs[stage] = row['answer']
    assert claim not in outputs['qa_initial'] and claim in outputs['qa_final']
    # 复建第 2 页小表：读者 7 有两张借单，8 没有。用内连接做对照。
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('''
            CREATE TABLE members(id INTEGER PRIMARY KEY);
            CREATE TABLE loans(id INTEGER PRIMARY KEY, owner_id INTEGER);
            INSERT INTO members VALUES(7),(8);
            INSERT INTO loans VALUES(41,7),(43,7);
        ''')
        left = db.execute('''SELECT m.id, l.id FROM members AS m LEFT JOIN loans AS l
                             ON l.owner_id=m.id ORDER BY m.id,l.id''').fetchall()
        inner = db.execute('''SELECT m.id, l.id FROM members AS m INNER JOIN loans AS l
                              ON l.owner_id=m.id ORDER BY m.id,l.id''').fetchall()
        counts = db.execute('''SELECT m.id, COUNT(*), COUNT(l.id) FROM members AS m
                               LEFT JOIN loans AS l ON l.owner_id=m.id GROUP BY m.id ORDER BY m.id''').fetchall()
    assert left == [(7, 41), (7, 43), (8, None)] and inner == [(7, 41), (7, 43)]
    assert counts == [(7, 2, 2), (8, 1, 0)]
    return dict(scope='独立 SQLite 对照实验；非人工评审，非面试评分。', sqlite=sqlite3.sqlite_version,
                source='sql.pdf 第 2 页 · 原理和例子', question=question, claim=claim,
                **outputs, pair_columns=['m.id', 'l.id'], left_join=left, inner_join=inner,
                count_columns=['m.id', 'COUNT(*)', 'COUNT(l.id)'], counts=counts,
                result='通过：LEFT JOIN 保留读者 8，右表字段为 NULL；COUNT(*) 为 1，COUNT(l.id) 为 0。')


if __name__ == '__main__':
    print(json.dumps(check(), indent=2, ensure_ascii=False))
