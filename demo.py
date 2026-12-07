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
        ("Authenticated prompt", DEMO_KEY, NORMAL_PROMPT, 200, "forwarded", 1),
        ("Missing key", None, NORMAL_PROMPT, 401, "invalid_credentials", 0),
        ("Invalid key", "wrong-key", NORMAL_PROMPT, 401, "invalid_credentials", 0),
        ("Prompt with fake secret", DEMO_KEY, FAKE_SECRET, 403, "demo_secret_detected", 0),
    ]

    with create_server(DEMO_KEY, port=0, backend=record_model_call, audit=record_audit_event) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            for label, key, prompt, expected_status, reason, expected_calls in cases:
                calls_before = len(backend_calls)
                events_before = len(events)
                status, response = send_request(server.server_port, key, prompt)
                calls = len(backend_calls) - calls_before

                assert status == expected_status, (label, status)
                assert response["reason"] == reason, (label, response)
                assert calls == expected_calls, (label, calls)
                assert len(events) == events_before + 1, label
                assert set(events[-1]) == {"decision", "reason", "status"}, events[-1]
                print(f"PASS  {label}: HTTP {status}, backend calls={calls}", flush=True)
        finally:
            server.shutdown()
            thread.join()

    assert backend_calls == [NORMAL_PROMPT]
    print("All four checks passed.")


if __name__ == "__main__":
    main()
