"""Send real HTTP requests to the local gateway and verify the outcomes."""

import json
from http.client import HTTPConnection
from threading import Thread

from gateway import create_server, simulated_model, write_audit_event

# Fictional inputs for the self-contained demo. The standalone server reads its key
# from the environment.
DEMO_KEY = "local-demo-key"
NORMAL_PROMPT = "What is my cats name?"
FAKE_SECRET = "DEMO_SECRET_example"
EMAIL_PROMPT = "Draft a note to maya@example.com."
REDACTED_PROMPT = "Draft a note to [REDACTED_EMAIL]."


def send_request(port, key, prompt):
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["Authorization"] = f"Bearer {key}"

    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("POST", "/chat", json.dumps({"prompt": prompt}), headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def main():
    backend_calls = []
    events = []

    def record_model_call(prompt):
        backend_calls.append(prompt)
        return simulated_model(prompt)

    def record_audit_event(event):
        events.append(event)
        write_audit_event(event)

    cases = [
        ("Authenticated prompt", DEMO_KEY, NORMAL_PROMPT, 200, "allow", "forwarded", None, NORMAL_PROMPT),
        ("Missing key", None, NORMAL_PROMPT, 401, "reject", "invalid_credentials", None, None),
        ("Invalid key", "wrong-key", NORMAL_PROMPT, 401, "reject", "invalid_credentials", None, None),
        ("Sample email", DEMO_KEY, EMAIL_PROMPT, 200, "redact", "email_redacted",
         "redact_example_email", REDACTED_PROMPT),
        ("Fake secret and sample email", DEMO_KEY, FAKE_SECRET + " " + EMAIL_PROMPT,
         403, "block", "demo_secret_detected", "block_demo_credential", None),
    ]

    with create_server(DEMO_KEY, port=0, backend=record_model_call, audit=record_audit_event) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            for label, key, prompt, expected_status, decision, reason, rule_id, forwarded in cases:
                calls_before = len(backend_calls)
                events_before = len(events)
                status, response = send_request(server.server_port, key, prompt)
                sent = backend_calls[calls_before:]
                expected_calls = [] if forwarded is None else [forwarded]
                expected_event = {"decision": decision, "reason": reason, "status": expected_status}
                if rule_id:
                    expected_event["rule_id"] = rule_id

                assert status == expected_status, (label, status)
                assert all(response.get(k) == v for k, v in expected_event.items()), (label, response)
                assert sent == expected_calls, (label, sent)
                assert events[events_before:] == [expected_event], label
                print(f"PASS  {label}: HTTP {status}, backend calls={len(sent)}", flush=True)
        finally:
            server.shutdown()
            thread.join()

    print("All five checks passed.")


if __name__ == "__main__":
    main()
