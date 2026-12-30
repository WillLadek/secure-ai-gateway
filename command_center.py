"""Loopback-only AI security lab: role separation, review queue and metadata audit."""
import hmac
import json
import os
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gateway import simulated_model
from ollama_backend import BackendUnavailable, OllamaBackend
from prompt_policy import inspect_prompt


class Center:
    def __init__(self, database, backend=simulated_model, ttl=300, clock=time.time):
        self.backend, self.ttl, self.clock = backend, ttl, clock
        self.lock = threading.RLock()
        self.pending = {}
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, timestamp REAL, request_id TEXT, action TEXT, reason TEXT, actor TEXT)')
        self.event('system', 'started', 'pending_requests_not_restored', 'system')

    def event(self, rid, action, reason, actor):
        with self.lock:
            self.db.execute('INSERT INTO events(timestamp,request_id,action,reason,actor) VALUES(?,?,?,?,?)', (self.clock(), rid, action, reason, actor))
            # Bounded local history. No prompts, model answers or credentials on disk.
            self.db.execute('DELETE FROM events WHERE seq <= (SELECT COALESCE(MAX(seq),0)-10000 FROM events)')
            self.db.commit()

    def expire(self):
        with self.lock:
            for rid, item in list(self.pending.items()):
                if item['expires_at'] <= self.clock():
                    self.event(rid, 'expired', 'approval_timeout', 'system')
                    del self.pending[rid]

    def snapshot(self, reviewer=False):
        with self.lock:
            self.expire()
            events = [dict(row) for row in self.db.execute('SELECT * FROM events ORDER BY seq DESC LIMIT 100')]
            queue = []
            for rid, item in self.pending.items():
                record = {'request_id': rid, 'expires_at': item['expires_at'], 'reason': item['reason']}
                if reviewer:
                    record['prompt'] = item['prompt']
                queue.append(record)
            return {'pending': queue, 'events': events, 'pending_count': len(queue), 'mode': 'local_lab'}

    def forward(self, rid, prompt, actor):
        # Audit the attempt before invoking the backend. Storage failure prevents forwarding.
        self.event(rid, 'forward_attempt', 'policy_passed', actor)
        try:
            answer = self.backend(prompt)
        except Exception:
            self.event(rid, 'error', 'backend_unavailable', actor)
            return 503, {'request_id': rid, 'decision': 'error', 'reason': 'backend_unavailable'}
        self.event(rid, 'allow', 'forwarded', actor)
        return 200, {'request_id': rid, 'decision': 'allow', 'answer': answer}

    def submit(self, prompt):
        rid = uuid.uuid4().hex
        inspection = inspect_prompt(prompt)
        if inspection.decision == 'block':
            self.event(rid, 'block', inspection.rule_id, 'client')
            return 403, {'request_id': rid, 'decision': 'block', 'reason': inspection.rule_id}
        if inspection.decision == 'redact' or 'REVIEW_REQUIRED' in prompt:
            with self.lock:
                self.expire()
                if len(self.pending) >= 100:
                    self.event(rid, 'reject', 'queue_full', 'client')
                    return 429, {'reason': 'queue_full'}
                reason = inspection.rule_id or 'explicit_review_marker'
                self.event(rid, 'pending', reason, 'client')
                self.pending[rid] = {'prompt': inspection.prompt, 'reason': reason, 'expires_at': self.clock() + self.ttl}
            return 202, {'request_id': rid, 'decision': 'pending', 'reason': reason}
        return self.forward(rid, inspection.prompt, 'client')

    def decide(self, rid, decision):
        with self.lock:
            self.expire()
            item = self.pending.get(rid)
            if item is None:
                return 409, {'reason': 'not_pending_or_expired'}
            self.event(rid, decision, 'human_review', 'reviewer')
            # Consume under the lock: duplicate/concurrent approvals cannot forward twice.
            del self.pending[rid]
        if decision == 'deny':
            return 200, {'request_id': rid, 'decision': 'deny'}
        return self.forward(rid, item['prompt'], 'reviewer')


def create_center_server(center, keys, port=8001):
    if set(keys) != {'client', 'reviewer', 'device'} or len(set(keys.values())) != 3:
        raise ValueError('Supply three distinct client, reviewer and device keys.')
    if any(not isinstance(k, str) or len(k) < 24 or not k.isascii() or any(c.isspace() for c in k) for k in keys.values()):
        raise ValueError('Keys must be at least 24 ASCII characters without whitespace.')

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def reply(self, status, data, content_type='application/json'):
            body = json.dumps(data).encode() if content_type == 'application/json' else data
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def role(self):
            supplied = self.headers.get('Authorization', '').encode()
            for role, key in keys.items():
                if hmac.compare_digest(supplied, ('Bearer ' + key).encode()):
                    return role
            return None

        def dispatch(self):
            expected_host = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') not in (expected_host, f'localhost:{self.server.server_port}'):
                return self.reply(400, {'reason': 'invalid_host'})
            origin = self.headers.get('Origin')
            if origin and origin not in ('http://' + expected_host, f'http://localhost:{self.server.server_port}'):
                return self.reply(403, {'reason': 'cross_origin_denied'})
            assets = {'/': ('dashboard.html', 'text/html; charset=utf-8'), '/dashboard.js': ('dashboard.js', 'text/javascript'), '/dashboard.css': ('dashboard.css', 'text/css')}
            if self.command == 'GET' and self.path in assets:
                name, kind = assets[self.path]
                return self.reply(200, Path(__file__).with_name(name).read_bytes(), kind)
            role = self.role()
            if role is None:
                center.event('authentication', 'reject', 'invalid_credentials', 'unknown')
                return self.reply(401, {'reason': 'invalid_credentials'})
            if self.command == 'GET' and self.path == '/api/status' and role in ('reviewer', 'device'):
                return self.reply(200, center.snapshot(role == 'reviewer'))
            permitted = (self.path == '/api/chat' and role == 'client') or (self.path == '/api/decisions' and role == 'reviewer')
            if self.command != 'POST' or not permitted:
                center.event('authorization', 'reject', 'role_or_route_denied', role)
                return self.reply(403, {'reason': 'role_or_route_denied'})
            if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) != 1:
                return self.reply(400, {'reason': 'invalid_framing'})
            if self.headers.get_content_type() != 'application/json':
                return self.reply(415, {'reason': 'json_required'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 8192:
                    return self.reply(413, {'reason': 'body_size_limit'})
                raw = self.rfile.read(length)
                if len(raw) != length:
                    return self.reply(400, {'reason': 'incomplete_body'})
                data = json.loads(raw)
            except (ValueError, TimeoutError):
                return self.reply(400, {'reason': 'invalid_body'})
            if not isinstance(data, dict):
                return self.reply(400, {'reason': 'object_required'})
            if self.path == '/api/chat':
                prompt = data.get('prompt')
                if not isinstance(prompt, str) or not prompt.strip() or set(data) != {'prompt'}:
                    return self.reply(400, {'reason': 'prompt_required'})
                status, result = center.submit(prompt)
            else:
                rid, decision = data.get('request_id'), data.get('decision')
                if not isinstance(rid, str) or decision not in ('approve', 'deny') or set(data) != {'request_id', 'decision'}:
                    return self.reply(400, {'reason': 'invalid_decision'})
                status, result = center.decide(rid, decision)
            self.reply(status, result)

        def handle_request(self):
            try:
                self.dispatch()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:
                self.reply(503, {'reason': 'service_unavailable'})

        do_GET = handle_request
        do_POST = handle_request

    class Server(ThreadingHTTPServer):
        def service_actions(self):
            center.expire()

    return Server(('127.0.0.1', port), Handler)


def main():
    keys = {role: os.environ.get('CENTER_' + role.upper() + '_KEY', '') for role in ('client', 'reviewer', 'device')}
    runtime = Path(__file__).with_name('runtime')
    runtime.mkdir(exist_ok=True)
    model = os.environ.get('GATEWAY_OLLAMA_MODEL', '').strip()
    backend = OllamaBackend(model, int(os.environ.get('GATEWAY_OLLAMA_PORT', '11434'))).generate if model else simulated_model
    center = Center(runtime / 'audit.sqlite3', backend)
    with create_center_server(center, keys) as server:
        print('Command Center: http://127.0.0.1:8001 (' + (model or 'simulated backend') + ')', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            center.db.close()


if __name__ == '__main__':
    main()
