"""Task API integration without touching a real instance or downloading updates."""
import json
import multiprocessing
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.request import Request, urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import web_bridge as bridge


def _serve(root, pipe):
    from werkzeug.serving import make_server

    def fake_prepare():
        with (root / 'calls').open('a') as log:
            log.write('prepare\n')
        return {'ok': True, 'version': '2.0.0'}

    bridge.updater.prepare_update = fake_prepare
    server = make_server('127.0.0.1', 0, bridge.create_app(root / 'shared.db'))
    pipe.send(server.server_port)
    server.serve_forever()


def test_two_live_bridges(tmp_path):
    ctx = multiprocessing.get_context('spawn')
    servers = []
    urls = []
    payload = json.dumps(dict(method='POST', path='/api/update/prepare', requestId='same')).encode()

    def send(url):
        with urlopen(Request(url, payload, {'Content-Type': 'application/json'}), timeout=10) as response:
            return json.load(response)

    try:
        for _ in range(2):
            reader, writer = ctx.Pipe(False)
            with reader, writer:
                server = ctx.Process(target=_serve, args=(tmp_path, writer))
                server.start()
                servers.append(server)
                assert reader.poll(10)
                urls.append(f'http://127.0.0.1:{reader.recv()}/api/tasks')
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(send, urls)
        assert first['taskId'] == second['taskId']
        for url in urls:
            for _ in range(100):
                with urlopen(url + '/' + first['taskId'], timeout=5) as response:
                    reply = json.load(response)
                if 'result' in reply:
                    break
                time.sleep(.02)
            assert reply['result']['version'] == '2.0.0'
        assert (tmp_path / 'calls').read_text().splitlines() == ['prepare']
    finally:
        for server in servers:
            server.terminate()
            server.join(5)


@pytest.fixture
def api(tmp_path):
    return bridge.create_app(tmp_path / 'tasks.sqlite3').test_client()


def submit(api, path, method='POST', key='request-1', body=None):
    return api.post('/api/tasks', json=dict(method=method, path=path, requestId=key, body=body)).get_json()


def done(api, task):
    assert task['ok'], task
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        result = api.get('/api/tasks/' + task['taskId']).get_json()
        if result['state'] in ('failed', 'succeeded'):
            return result
        time.sleep(.02)
    pytest.fail('Task did not finish')


def test_lost_response_and_new_bridge(api, tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def check(force):
        entered.set()
        assert release.wait(5)
        return {'ok': True, 'forced': force}

    check = Mock(side_effect=check)
    monkeypatch.setattr(bridge.updater, 'check_update', check)
    path = '/api/update/check?force=1'
    try:
        task = submit(api, path, 'GET')
        assert task['state'] == 'queued' and entered.wait(3)
        other = bridge.create_app(tmp_path / 'tasks.sqlite3').test_client()
        duplicate = submit(other, path, 'GET')
        assert duplicate['taskId'] == task['taskId'] and duplicate['state'] == 'running'
        assert submit(other, '/api/update/check', 'GET')['error']['code'] == 'request_id_conflict'
    finally:
        release.set()
    final = done(other, task)
    assert final['result'] == {'ok': True, 'forced': True}
    assert submit(api, path, 'GET') == final
    check.assert_called_once_with(True)
    assert 'result' not in api.get('/api/tasks').get_json()['tasks'][0]


def test_creation_adapter_events(api, tmp_path, monkeypatch):
    script = tmp_path / 'fake.ps1'
    script.write_text("param($Action,$Root,$Name,$VerifySeconds)\n"
                      "if ($Action -eq 'prepare') { New-Item -ItemType Directory -Path (Join-Path $Root $Name) | Out-Null }\n"
                      "@{ok=$true;adapterPid=$PID;status=$env:MINDMUX_TASK_ID;profiles=@()} | ConvertTo-Json -Compress")
    adapter = SimpleNamespace(id='chatgpt', name='Test', backend=str(script))
    monkeypatch.setattr(bridge, '_find_adapter', lambda _: adapter)
    monkeypatch.setattr(bridge, '_client', lambda a: bridge.BackendClient(adapter=a, root=str(tmp_path)))
    path = '/api/adapters/chatgpt/profiles'
    body = {'label': '测试', 'launch': True}
    task = done(api, submit(api, path, body=body))
    assert task['state'] == 'succeeded', task['result']
    assert task['result']['launch']['status'] == task['taskId']
    assert submit(api, path, body=body)['result']['pid'] == task['result']['pid']
    assert submit(api, path, body={'label': '其他'})['error']['code'] == 'request_id_conflict'
    logs = api.get('/api/tasks/' + task['taskId'] + '/logs').get_json()['events']
    assert len([e for e in logs if e['source'] == 'adapter' and e['pid'] > 0]) == 3
    assert '测试' not in str(logs)


@pytest.mark.parametrize('method,path', [('GET', '/api/tasks'), ('POST', '/api/tasks'),
    ('POST', '/api/open-dir'), ('POST', '/api/update/check'), ('GET', '/api/update/check?url=x'),
    ('POST', 'https://localhost/api/update/apply'), ('POST', '/api/adapters/x/profiles/no/open')])
def test_forbidden_dispatch(api, method, path):
    assert submit(api, path, method)['error']['code'] == 'invalid_task'
    assert api.get('/api/tasks').get_json()['tasks'] == []
    assert api.get('/api/tasks/unknown').get_json()['error']['code'] == 'task_not_found'


def test_failed_result_keeps_original_shape(api, monkeypatch):
    monkeypatch.setattr(bridge, '_find_adapter', lambda _: None)
    result = done(api, submit(api, '/api/adapters/missing/profiles', 'GET'))
    assert result['state'] == 'failed'
    assert result['result']['profiles'] == []
    assert result['result']['error']['code'] == 'adapter_not_found'


def test_launcher_log_after_restart(api, tmp_path, monkeypatch):
    monkeypatch.setenv('MINDMUX_UPDATE_DIR', str(tmp_path))
    monkeypatch.setattr(bridge.updater, 'apply_update', lambda: {
        'ok': True, 'alreadyApplying': True, 'taskId': 'first', 'transactionId': 'tx'})
    task = done(api, submit(api, '/api/update/apply'))
    (tmp_path / 'launcher-events.jsonl').write_text(
        '{"taskId":"other","time":1,"stage":"other","pid":1}\n'
        '{"taskId":"first","time":2,"stage":"rollback","pid":2}\n{')
    other = bridge.create_app(tmp_path / 'tasks.sqlite3').test_client()
    events = other.get('/api/tasks/' + task['taskId'] + '/logs').get_json()['events']
    assert [e['stage'] for e in events if e['source'] == 'launcher'] == ['rollback']
    assert any(e['source'] == 'bridge' for e in events)
