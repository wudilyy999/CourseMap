import pytest

from tools.peer_review import compare, digest, generate, materials


def test_blank_forms(tmp_path):
    folder = tmp_path / '独立评阅'
    generate(folder)
    assert len(list(folder.glob('*.html'))) == 3
    for path in folder.glob('*.html'):
        text = path.read_text(encoding='utf-8')
        assert all(x not in text for x in ('"expected"', '"actual"', '"supported"', '/*DATA*/', '按班级统计 48 小时'))
    with pytest.raises(FileExistsError):
        generate(folder)


def test_comparison_rejects_incomplete_and_duplicate_forms():
    forms, _ = materials()
    a, b, c = [dict(form=name, version=digest(rows), results={k: ['否']*4 if name == 'C' else ['partial'] for k in rows})
               for name, rows in forms.items()]
    with pytest.raises(ValueError):
        compare([a, a])
    with pytest.raises(ValueError):
        compare([b])
    first = next(iter(a['results']))
    b['results'][first] = ['uncertain']
    stats = compare([a, b, c])
    assert stats['双人']['一致'] == 59 and stats['引文核对']['分母'] == 30
    del a['results'][first]
    with pytest.raises(ValueError):
        compare([a, b])
