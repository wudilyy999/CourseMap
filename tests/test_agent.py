"""协议校验与脱敏边界。这里不请求真实云端，也不使用服务密钥。"""
import json
from unittest.mock import MagicMock, patch

import pytest

from xuntu.config import Settings
from xuntu.engine.agent import DecisionAPI, Remote, Tool, run_agent


@pytest.mark.parametrize('base', ['http://example.com', 'https://user@example.org', 'https://example.org#secret',
                                  'https://example.org:0', 'https://example.org:70000', 'https://example.org?q=1',
                                  'https://example.org/..', 'https://example.org\n/', 'https://[bad'])
def test_bad_endpoints(base):
    with pytest.raises(ValueError):
        Remote(base, 'a', 'demo-token')


def test_environment_explicit_only(monkeypatch):
    for k in ('BASE', 'KEY', 'MODEL'):
        monkeypatch.delenv('COURSEMAP_API_' + k, raising=False)
    with pytest.raises(ValueError):
        Remote.environment()
    monkeypatch.setenv('COURSEMAP_API_BASE', 'https://example.org/v1')
    monkeypatch.setenv('COURSEMAP_API_MODEL', 'a')
    monkeypatch.setenv('COURSEMAP_API_KEY', 'demo-token')
    assert 'demo-token' not in repr(Remote.environment())


def scripted(*actions):
    api = MagicMock(label='协议替身')
    api.choose.side_effect = actions
    return api


def invoke(api, timeout=30):
    calls = []
    def tool(k):
        def call():
            calls.append(k)
            return 'public'+k, 'private'+k
        return Tool('test ' + k, call)
    result = run_agent('goal', {}, {k:tool(k) for k in 'abc'}, {'x':'one','y':'two'}, api=api, timeout=timeout)
    return result, calls


def test_observation_conditioned_choices():
    api = scripted('b', 'c', 'y')
    result, calls = invoke(api)
    assert calls == ['b','c'] and not result['fallback'] and result['suggestion'] == 'two'
    assert api.choose.call_args.args[2] == {'b':'publicb', 'c':'publicc'}
    assert 'private' not in str(api.choose.call_args_list)
    assert result['details']['b'] == 'privateb'
    result, calls = invoke(scripted('c', 'finish', 'x'))
    assert calls == ['c'] and result['suggestion'] == 'one'


@pytest.mark.parametrize('invalid', ['repeat', 'a', 'finish_with_args', None, TypeError('demo-token'),
                                     TimeoutError(), ConnectionError('demo-token')])
def test_invalid_or_repeated_tool_degrades_once(invalid):
    api = scripted('a',invalid)
    result, calls = invoke(api)
    assert result['fallback'] and result['action'] == 'x' and calls == ['a','b']
    assert 'demo-token' not in str(result) and api.choose.call_count == 2


def test_budget_does_not_start_new_request():
    api = scripted('a')
    assert invoke(api, timeout=0)[0]['fallback'] and not api.choose.called


@patch('xuntu.engine.agent.http.client.HTTPSConnection')
def test_https_protocol_and_no_redirect(connection):
    conn = connection.return_value
    response = conn.getresponse.return_value
    remote = Remote('https://example.org/v1/', 'a', 'demo-token')
    api = DecisionAPI(Settings(), remote)
    for status in [302, 401, 429, 503]:
        response.status = status
        result, _ = invoke(api)
        assert result['fallback'] and str(status) in result['trace'][0] and 'demo-token' not in str(result)
        assert not response.read.called
    assert connection.call_count == 4 and conn.close.call_count == 4
    response.status = 200
    def reply(text):
        return json.dumps({'choices':[{'message':{'content':text}}]}).encode()
    response.read.side_effect = [reply('{"action":"b"}'),reply('{"action":"finish"}'),reply('{"action":"y"}')]
    result, calls = invoke(api)
    assert calls == ['b'] and result['action'] == 'y' and not result['fallback']
    method, path, data, headers = conn.request.call_args.args
    assert (method, path) == ('POST','/v1/chat/completions')
    assert headers['Authorization'] == 'Bearer demo-token' and b'demo-token' not in data
    assert b'publicb' in data and b'privateb' not in data
    for malformed in [b'not json', b'x'*128001, reply('{"action":"b","args":{}}'), reply('{"action":"z"}')]:
        response.read.side_effect = None
        response.read.return_value = malformed
        assert invoke(api)[0]['fallback']
