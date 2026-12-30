import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from command_center import Center, create_center_server
from ollama_backend import BackendUnavailable

KEYS = {r: r + '-test-' + 'x' * 32 for r in ('client', 'reviewer', 'device')}


class CommandCenterTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = []
        self.now = [1000.0]
        self.path = str(Path(self.temp.name) / 'audit.sqlite3')
        def backend(prompt):
            self.calls.append(prompt)
            return 'test answer'
        self.center = Center(self.path, backend, clock=lambda: self.now[0])
        self.addCleanup(self.center.db.close)
        self.server = create_center_server(self.center, KEYS, port=0)
        thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        def stop():
            self.server.shutdown()
            thread.join()
            self.server.server_close()
        self.addCleanup(stop)

    def request(self, path, role='client', body=None, headers=None):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        hdr = {'Authorization': 'Bearer ' + KEYS.get(role, 'invalid'), 'Content-Type': 'application/json'}
        hdr.update(headers or {})
        connection.request('POST' if body is not None else 'GET', path, json.dumps(body) if body is not None else None, hdr)
        response = connection.getresponse()
        status, raw = response.status, response.read()
        connection.close()
        return status, json.loads(raw)

    def pending(self, prompt='REVIEW_REQUIRED explain access control'):
        status, result = self.request('/api/chat', body={'prompt': prompt})
        self.assertEqual(status, 202)
        self.assertEqual(self.calls, [])
        return result['request_id']

    def test_auth_and_roles(self):
        self.assertEqual(self.request('/api/status', 'wrong')[0], 401)
        self.assertEqual(self.request('/api/status', 'client')[0], 403)
        self.assertEqual(self.request('/api/chat', 'device', {'prompt': 'hello'})[0], 403)
        self.assertEqual(self.request('/api/chat', 'reviewer', {'prompt': 'hello'})[0], 403)
        rid = self.pending()
        for role in ('client', 'device'):
            self.assertEqual(self.request('/api/decisions', role, {'request_id': rid, 'decision': 'approve'})[0], 403)
        self.assertEqual(self.calls, [])

    def test_block_cannot_be_overridden(self):
        status, result = self.request('/api/chat', body={'prompt': 'REVIEW_REQUIRED DEMO_SECRET_test'})
        self.assertEqual(status, 403)
        self.assertEqual(self.request('/api/decisions', 'reviewer', {'request_id': result['request_id'], 'decision': 'approve'})[0], 409)
        self.assertEqual(self.calls, [])

    def test_normal_forwards(self):
        self.assertEqual(self.request('/api/chat', body={'prompt': 'hello'})[0], 200)
        self.assertEqual(self.calls, ['hello'])

    def test_redacted_approval_and_private_device_feed(self):
        rid = self.pending('Contact maya@example.com')
        status, state = self.request('/api/status', 'device')
        self.assertEqual(status, 200)
        self.assertNotIn('prompt', state['pending'][0])
        status, state = self.request('/api/status', 'reviewer')
        self.assertEqual(state['pending'][0]['prompt'], 'Contact [REDACTED_EMAIL]')
        self.assertEqual(self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'approve'})[0], 200)
        self.assertEqual(self.calls, ['Contact [REDACTED_EMAIL]'])
        self.assertEqual(self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'approve'})[0], 409)
        disk = Path(self.path).read_bytes()
        for secret in (b'maya@example.com', b'Contact', b'test answer', KEYS['reviewer'].encode()):
            self.assertNotIn(secret, disk)

    def test_denial_and_expiration(self):
        rid = self.pending()
        self.assertEqual(self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'deny'})[0], 200)
        rid = self.pending()
        self.now[0] += 301
        self.assertEqual(self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'approve'})[0], 409)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.center.pending, {})

    def test_concurrent_approval_executes_once(self):
        rid = self.pending()
        def approve(_):
            return self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'approve'})[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(approve, range(2))), [200, 409])
        self.assertEqual(len(self.calls), 1)

    def test_restart_preserves_events_not_prompts(self):
        rid = self.pending()
        restarted = Center(self.path)
        try:
            self.assertEqual(restarted.decide(rid, 'approve')[0], 409)
            self.assertTrue(any(e['request_id'] == rid for e in restarted.snapshot()['events']))
        finally:
            restarted.db.close()

    def test_backend_failure_no_retry(self):
        rid = self.pending()
        def failed(prompt):
            self.calls.append(prompt)
            raise BackendUnavailable('private backend error')
        self.center.backend = failed
        status, result = self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'approve'})
        self.assertEqual(status, 503)
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(self.request('/api/decisions', 'reviewer', {'request_id': rid, 'decision': 'approve'})[0], 409)
        self.assertEqual(len(self.calls), 1)

    def test_invalid_inputs_and_cross_origin(self):
        for body in ([], {'prompt': ''}, {'prompt': 12}, {'prompt': 'hello', 'override': True}):
            self.assertEqual(self.request('/api/chat', body=body)[0], 400)
        self.assertEqual(self.request('/api/chat', body={'prompt': 'a' * 9000})[0], 413)
        self.assertEqual(self.request('/api/chat', body={'prompt': 'hello'}, headers={'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.request('/api/status', 'device', headers={'Host': 'evil.example'})[0], 400)
        self.assertEqual(self.calls, [])

    def test_queue_bound(self):
        for _ in range(100):
            self.pending()
        self.assertEqual(self.request('/api/chat', body={'prompt': 'REVIEW_REQUIRED extra'})[0], 429)
        self.assertEqual(len(self.center.pending), 100)

    def test_identical_keys_rejected(self):
        with self.assertRaises(ValueError):
            create_center_server(self.center, dict.fromkeys(KEYS, 'x' * 32), port=0)


if __name__ == '__main__':
    unittest.main()
