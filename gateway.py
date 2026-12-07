"""Run a local gateway in front of a simulated or Ollama backend."""

import hmac
import json
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ollama_backend import BackendUnavailable, OllamaBackend
from prompt_policy import inspect_prompt

MAX_REQUEST_BYTES = 8192


def simulated_model(prompt):
    return "Simulated AI response."


def write_audit_event(event):
    print(json.dumps(event), file=sys.stderr, flush=True)


def create_server(api_key, port=8000, backend=simulated_model, audit=write_audit_event):
    if not api_key or not api_key.isascii() or any(char.isspace() for char in api_key):
        raise ValueError("The gateway key must be nonempty ASCII with no whitespace.")

    expected_auth = f"Bearer {api_key}".encode("ascii")

    class GatewayHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Use only the audit fields from reply(), excluding the raw request line.
            pass

        def do_POST(self):
            if self.path != "/chat":
                self.reply(HTTPStatus.NOT_FOUND, "reject", "unknown_route")
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.reply(HTTPStatus.BAD_REQUEST, "reject", "invalid_content_length")
                return

            if length > MAX_REQUEST_BYTES:
                self.reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "reject", "request_too_large")
                return

            if length <= 0:
                self.reply(HTTPStatus.BAD_REQUEST, "reject", "missing_body")
                return

            # Consume the bounded body before responding so the client receives
            # the rejection cleanly when the connection closes.
            self.connection.settimeout(5)
            try:
                body = self.rfile.read(length)
            except TimeoutError:
                self.reply(HTTPStatus.REQUEST_TIMEOUT, "reject", "body_timeout")
                return
            if len(body) != length:
                self.reply(HTTPStatus.BAD_REQUEST, "reject", "incomplete_body")
                return

            supplied_auth = self.headers.get("Authorization", "").encode("utf-8")
            if not hmac.compare_digest(supplied_auth, expected_auth):
                self.reply(HTTPStatus.UNAUTHORIZED, "reject", "invalid_credentials")
                return

            try:
                data = json.loads(body)
            except ValueError:
                self.reply(HTTPStatus.BAD_REQUEST, "reject", "invalid_json")
                return

            prompt = data.get("prompt") if isinstance(data, dict) else None
            if not isinstance(prompt, str) or not prompt.strip():
                self.reply(HTTPStatus.BAD_REQUEST, "reject", "missing_prompt")
                return

            inspection = inspect_prompt(prompt)
            if inspection.decision == "block":
                self.reply(
                    HTTPStatus.FORBIDDEN, "block", "demo_secret_detected",
                    rule_id=inspection.rule_id,
                )
                return

            try:
                answer = backend(inspection.prompt)
            except BackendUnavailable:
                self.reply(
                    HTTPStatus.SERVICE_UNAVAILABLE, "error", "backend_unavailable",
                    rule_id=inspection.rule_id,
                )
                return

            reason = "email_redacted" if inspection.rule_id else "forwarded"
            self.reply(
                HTTPStatus.OK, inspection.decision, reason,
                rule_id=inspection.rule_id, answer=answer,
            )

        def reply(self, status, decision, reason, *, rule_id=None, **fields):
            event = {"decision": decision, "reason": reason, "status": int(status)}
            if rule_id:
                event["rule_id"] = rule_id
            audit(event)

            response = json.dumps({**event, **fields}).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    return ThreadingHTTPServer(("127.0.0.1", port), GatewayHandler)


def main():
    key = os.environ.get("GATEWAY_DEMO_KEY", "")
    if not key:
        raise SystemExit("Set GATEWAY_DEMO_KEY before starting the server.")

    model = os.environ.get("GATEWAY_OLLAMA_MODEL", "").strip()
    backend = simulated_model
    backend_label = "simulated model"
    if model:
        try:
            port = int(os.environ.get("GATEWAY_OLLAMA_PORT", "11434"))
            backend = OllamaBackend(model, port).generate
        except ValueError as error:
            raise SystemExit(f"Invalid GATEWAY_OLLAMA_PORT: {error}") from None
        backend_label = f"Ollama model {model}"

    with create_server(key, backend=backend) as server:
        print(f"Listening at http://127.0.0.1:8000/chat ({backend_label})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
