import json
from pathlib import Path
from unittest.mock import patch

import pytest

from xuntu.config import ROOT, Settings, save_config, load_config
from xuntu.engine.classifier import TopicClassifier
from xuntu.engine.provider import EnhancedGenerator, LocalModel


def test_non_default_config_and_invalid_values(tmp_path):
    p = tmp_path / '选项.json'
    expected = Settings(top_k=1, provider='ollama', temperature=0, model='local:small')
    save_config(expected, p)
    assert load_config(p) == expected
    for invalid in ['{', '[]', '{"api_key":"not-permitted"}', '{"top_k":false}',
                    '{"timeout":0}', '{"provider":"cloud"}', '{"temperature":NaN}']:
        p.write_text(invalid, encoding='utf-8')
        with pytest.raises(ValueError, match='配置'):
            load_config(p)
    with pytest.raises(ValueError):
        save_config(Settings(), tmp_path)


def test_learned_model_abstains_and_infers_without_keyword():
    model = TopicClassifier(ROOT / 'resources/train.json')
    assert model.predict('负责按客户汇总金额') == 'sql.join'
    assert model.predict('今天中午吃什么？') is None
    assert model.predict('熟悉 JavaScript 和 CSS') is None


@pytest.mark.parametrize('provider', ['ollama', 'local-api'])
def test_loopback_protocol_quote_validation_and_fallback(provider):
    model = LocalModel(Settings(provider=provider))
    quote = '超平面与两侧支持向量之间的距离'
    text = json.dumps({'quote': quote, 'explanation': '间隔描述的是超平面与两侧支持向量之间的距离'})
    payload = {'message': {'content': text}}
    if provider == 'ollama':
        response, status = payload, {'models': [{'name': model.settings.model}]}
    else:
        response, status = {'choices': [payload]}, {'data': [{'id': model.settings.model}]}
    kwargs = dict(point={'title': 'SVM'}, pages=[{'content': quote, 'source': 'ml.pdf 第 1 页'}],
                  question='什么是间隔？', timeout=2)
    with patch.object(model, '_request', side_effect=[status, response, response]) as transport:
        model.check()
        assert 'ml.pdf 第 1 页' in model.explain(**kwargs)
        assert transport.call_args.args[0] == ('/api/chat' if provider == 'ollama' else '/v1/chat/completions')
        packet = transport.call_args.args[2]
        schema = packet['format'] if provider == 'ollama' else packet['response_format']['schema']
        assert schema['properties']['quote']['enum'] == [quote]
        with pytest.raises(ValueError, match='引文'):
            model.explain(**{**kwargs, 'pages': [{'content':'编造的引用', 'source':'test.pdf'}]})
        with pytest.raises(ValueError, match='引文未通过'):
            model.explain(**{**kwargs, 'pages': [{'content':'这句原文没有模型所引用的文字。', 'source':'test.pdf'}]})
    class Extractive:
        def generate(self, **kwargs):
            return {'markdown':'本地原文\n\n> ' + quote}
    with patch.object(model, '_request', side_effect=TimeoutError):
        with pytest.raises(ValueError, match='未就绪'):
            model.check()
        answer = EnhancedGenerator(Extractive(), model).generate(knowledge_point=kwargs['point'],
                                                               materials=kwargs['pages'], timeout=1)
        assert '本地原文' in answer['markdown'] and '保留离线' in answer['markdown']


@pytest.mark.parametrize(('body', 'error'), [
    ('在样本之间寻找具有最大距离的样本。', '关联不足'),
    ('硬间隔下，贴着间隔带两侧的样本就是支持向量。', '仅重复'),
])
def test_model_rejects_unsupported_or_duplicate_explanations(body, error):
    model = LocalModel(Settings(provider='local-api'))
    quote = '硬间隔下，贴着间隔带两侧的样本就是支持向量。'
    text = json.dumps({'quote': quote, 'explanation': body})
    with patch.object(model, '_request', return_value={'choices': [{'message': {'content': text}}]}) as call:
        pages = [{'content': quote, 'source': 'ml.pdf'}]
        with pytest.raises(ValueError, match=error):
            model.explain({'title': 'SVM'}, pages, '支持向量是什么？', 2)
        with pytest.raises(ValueError, match='引文'):
            model.explain({'title': 'SVM'}, pages, '支持向量是什么？', 2, excerpts=[])
        assert call.call_count == 1


def test_broken_training_and_missing_assets(tmp_path):
    from xuntu.engine import build_engine
    with pytest.raises(ValueError, match='语料'):
        build_engine(Settings(), tmp_path)
    settings = Settings(training_file=str(ROOT / 'resources/train.json'))
    with pytest.raises(ValueError, match='课件目录'):
        build_engine(settings, tmp_path)
    (tmp_path / 'resources/courses').mkdir(parents=True)
    with pytest.raises(ValueError, match='无文本'):
        build_engine(settings, tmp_path)
    broken = tmp_path / 'broken.json'
    broken.write_text('{}')
    with pytest.raises(ValueError, match='语料'):
        TopicClassifier(broken)
