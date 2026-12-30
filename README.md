# Secure AI Gateway

## AI Security Command Center foundation

The new command center extends the existing gateway with a browser dashboard, a metadata event feed, expiring human approvals, and a read-only API for a future ESP32 terminal. See [COMMAND_CENTER.md](COMMAND_CENTER.md) for setup, API details, limitations and the hardware roadmap. The original gateway and its demo below remain available.

On Windows, open PowerShell in this repository and run:

```powershell
.\start-center.ps1
```

Open `http://127.0.0.1:8001`. The launcher generates three separate session credentials and displays them locally. Paste the client and reviewer keys into the dashboard. It uses a simulated backend by default; set `GATEWAY_OLLAMA_MODEL=qwen2.5:3b` in the environment to use your installed Ollama model.

A local Python gateway that checks API keys, applies two named rules to synthetic data, and records structured audit events. Run it with a simulator or a local Ollama model.

## Run the demo

From the project directory, run this with Python 3.10 or later. The default demo starts and stops its own local server and uses the Python standard library.

```sh
python demo.py
```

On Windows, you can use `py -3 demo.py` or the full path to an installed Python executable.

| Request | Decision | Rule | Backend calls |
| --- | --- | --- | --- |
| Valid key and normal prompt | 200 Allow | — | 1 |
| Missing key | 401 Reject | — | 0 |
| Invalid key | 401 Reject | — | 0 |
| Valid key and sample `example.com` email | 200 Redact | `redact_example_email` | 1, with `[REDACTED_EMAIL]` |
| Valid key, fictional `DEMO_SECRET_` marker and sample email | 403 Block | `block_demo_credential` | 0 |

The tests send real loopback HTTP requests and check the exact prompt received by the backend, the status returned to the caller, and the metadata written to the audit log.

## Follow the request

```mermaid
flowchart TD
    Request[POST /chat] --> Auth{Valid demo key?}
    Auth -- No --> Reject[401 Reject]
    Auth -- Yes --> Scan{Check prompt policy}
    Scan -- "Credential marker" --> Block[403 Block]
    Scan -- "Sample email" --> Redact[Replace with REDACTED_EMAIL]
    Scan -- "No match" --> Forward[Forward to backend]
    Redact --> Forward
    Forward -- "Backend error" --> Unavailable[503 Backend unavailable]
```

- `gateway.py` handles request validation, authentication, responses, and JSON audit events.
- `prompt_policy.py` defines the two named rules. A block takes priority when both rules match.
- `ollama_backend.py` calls the local [Ollama generate API](https://docs.ollama.com/api/generate) and maps upstream failures to a sanitized `503`.
- Audit records include the decision, reason, status, and rule ID when a rule fires. They omit keys, prompt text, and model answers.

The policy is scoped to a fictional credential marker and sample addresses at `example.com`. It demonstrates request-side redaction and blocking in a loopback-only prototype.

## Run with a local Ollama model

Start Ollama and use an installed local model. This PowerShell example uses `qwen2.5:3b`. Leave `GATEWAY_OLLAMA_MODEL` unset for the simulator.

```powershell
$env:GATEWAY_DEMO_KEY = 'local-demo-key'
$env:GATEWAY_OLLAMA_MODEL = 'qwen2.5:3b'
python gateway.py
```

The server listens on `127.0.0.1:8000`. Ollama defaults to `127.0.0.1:11434`. Set `GATEWAY_OLLAMA_PORT` if your Ollama instance uses another local port.

From a second PowerShell tab, send a normal prompt.

```powershell
$request = @{
    Method = 'Post'
    Uri = 'http://127.0.0.1:8000/chat'
    Headers = @{ Authorization = 'Bearer local-demo-key' }
    ContentType = 'application/json'
    Body = (@{ prompt = 'Explain network segmentation in one sentence.' } | ConvertTo-Json)
}
Invoke-RestMethod @request
```

Use the same key for the redaction and block cases.

```powershell
$request.Body = (@{ prompt = 'Draft a note to maya@example.com.' } | ConvertTo-Json)
Invoke-RestMethod @request
$request.Body = (@{ prompt = 'DEMO_SECRET_example' } | ConvertTo-Json)
Invoke-RestMethod @request
```

PowerShell displays the deliberate `403` as an error. For the outage case, stop the Ollama test instance and send the normal prompt again. The gateway returns `503` with `backend_unavailable`.

## Integration tests

```sh
python -m unittest -v
```

These include a local HTTP stand-in for Ollama that records the exact request it gets. The tests verify that blocked requests never arrive, only the redacted prompt reaches Ollama, and an upstream error produces a sanitized `503`.

## Verified on Windows

With `qwen2.5:3b`, I verified that a normal prompt returned `200`, a sample email was replaced before Qwen received it (`200 redact`), and a prompt matching both rules was blocked (`403`) with zero calls to Qwen. In a separate outage check, stopping Ollama produced `503 backend_unavailable`.

## Portfolio inspiration

Kaden Hicklin's Secure AI Gateway project inspired this demo.
