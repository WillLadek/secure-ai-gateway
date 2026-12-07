"""Verify forwarding and outage handling with a local Ollama API stand-in."""

import json
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from demo import DEMO_KEY, EMAIL_PROMPT, FAKE_SECRET, NORMAL_PROMPT, REDACTED_PROMPT, send_request
from prompt_policy import inspect_prompt
from gateway import create_server
from ollama_backend import OllamaBackend


def run_server(test, server):
    worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    worker.start()

    def stop_server():
        server.shutdown()
        worker.join()
        server.server_close()

    test.addCleanup(stop_server)


class OllamaGatewayTest(unittest.TestCase):
    def setUp(self):
        self.upstream_requests = []
        self.audit_events = []
        upstream_requests = self.upstream_requests

        class ModelHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                upstream_requests.append((self.path, body))

                if body["prompt"] == "Simulate an unavailable model":
                    self.send_error(503)
                    return

                content = b'{"response":"A test model answer."}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

        model = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
        run_server(self, model)

        gateway = create_server(
            DEMO_KEY,
            port=0,
            backend=OllamaBackend("test-model", model.server_port).generate,
            audit=self.audit_events.append,
        )
        run_server(self, gateway)
        self.port = gateway.server_port

    def test_only_allowed_prompt_reaches_model(self):
        self.assertEqual(send_request(self.port, "wrong", NORMAL_PROMPT)[0], 401)
        self.assertEqual(send_request(self.port, DEMO_KEY, FAKE_SECRET)[0], 403)
        self.assertEqual(self.upstream_requests, [])

        status, response = send_request(self.port, DEMO_KEY, NORMAL_PROMPT)
        self.assertEqual(status, 200)
        self.assertEqual(response["answer"], "A test model answer.")
        self.assertEqual(self.upstream_requests, [
            ("/api/generate", {
                "model": "test-model",
                "prompt": NORMAL_PROMPT,
                "stream": False,
                "options": {"num_predict": 128},
            }),
        ])

    def test_only_redacted_prompt_reaches_ollama_and_logs_rule(self):
        status, response = send_request(self.port, DEMO_KEY, EMAIL_PROMPT)
        self.assertEqual(status, 200)
        self.assertEqual(response["decision"], "redact")
        self.assertEqual(len(self.upstream_requests), 1)
        self.assertEqual(self.upstream_requests[0][1]["prompt"], REDACTED_PROMPT)
        self.assertEqual(self.audit_events, [{
            "decision": "redact",
            "reason": "email_redacted",
            "status": 200,
            "rule_id": "redact_example_email",
        }])

    def test_upstream_error_returns_sanitized_503(self):
        status, response = send_request(
            self.port, DEMO_KEY, "Simulate an unavailable model"
        )
        expected = {"decision": "error", "reason": "backend_unavailable", "status": 503}
        self.assertEqual(status, 503)
        self.assertEqual(response, expected)
        self.assertEqual(self.audit_events, [expected])


class PromptPolicyTest(unittest.TestCase):
    def test_redacts_multiple_case_insensitive_matches(self):
        result = inspect_prompt("Send to Maya@Example.com and alex+test@example.com.")
        self.assertEqual(result.prompt, "Send to [REDACTED_EMAIL] and [REDACTED_EMAIL].")
        self.assertEqual(result.rule_id, "redact_example_email")

    def test_preserves_a_different_domain(self):
        prompt = "Send to maya@example.com.invalid."
        self.assertEqual(inspect_prompt(prompt).prompt, prompt)


if __name__ == "__main__":
    unittest.main()
