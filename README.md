# Secure AI Gateway

A local Python demo of the access and data checks a gateway can apply before it forwards a prompt to an AI backend. Each decision produces a structured audit record.

## Run the demo

From the project directory, run this with Python 3.10 or later. The demo starts and stops its own local server and needs only the Python standard library.

```sh
python demo.py
```

On Windows, you can use `py -3 demo.py` or run the script with the full path to an installed Python executable.

| Request | Result | Backend calls |
| --- | --- | --- |
| Correct key and normal prompt | 200 Forwarded | 1 |
| No key | 401 Rejected | 0 |
| Invalid key | 401 Rejected | 0 |
| Correct key and a prompt containing the fictional `DEMO_SECRET_` marker | 403 Blocked | 0 |

The script sends real HTTP requests over loopback and checks each status, audit event, and backend call count.

## Follow the request

```mermaid
flowchart TD
    Request[POST /chat] --> Auth{Valid demo key?}
    Auth -- No --> Reject[401 Reject]
    Auth -- Yes --> Scan{Fake secret marker?}
    Scan -- Yes --> Block[403 Block]
    Scan -- No --> Forward[200 Simulated backend]
```

- In `gateway.py`, follow `do_POST` from the authorization check through the prompt check to the single backend call.
- In `demo.py`, look at how the script counts backend calls. That proves the upstream function never receives requests rejected by the gateway.
- The audit event contains the decision, reason, and HTTP status. It includes no request text or keys.

This gateway runs on loopback and checks for one case-sensitive fictional marker. The default demo uses a simulated model. The marker demonstrates the block-and-audit path. A real deployment would need a defined authentication and data-protection policy.

## Run the standalone server

```powershell
$env:GATEWAY_DEMO_KEY = 'choose-a-local-demo-key'
python gateway.py
```

The server listens on `127.0.0.1:8000`. Send a JSON body with a `prompt` field to `POST /chat` and use the same key in the `Authorization: Bearer` header.

## Try the two decisions manually

Run the standalone server with `GATEWAY_DEMO_KEY` set to `local-demo-key`. In a second PowerShell window, send a normal prompt.

```powershell
$request = @{
    Method = 'Post'
    Uri = 'http://127.0.0.1:8000/chat'
    Headers = @{ Authorization = 'Bearer local-demo-key' }
    ContentType = 'application/json'
    Body = (@{ prompt = 'What is network segmentation?' } | ConvertTo-Json)
}
Invoke-RestMethod @request
```

The client shows `200`, `allow`, and `forwarded`. The local server emits a JSON audit event with the same decision.

Keep the valid key and change the prompt to the fictional marker.

```powershell
$request.Body = (@{ prompt = 'DEMO_SECRET_example' } | ConvertTo-Json)
Invoke-RestMethod @request
```

PowerShell reports HTTP `403`. The gateway returns `block` with the reason `demo_secret_detected` and logs the decision. The automated demo verifies that the blocked prompt never reaches the simulated backend.

## Run with a local Ollama model

Open Ollama or run `ollama serve` in a separate terminal if it is idle. Use an installed local model. The Windows example below uses `qwen2.5:3b`.

```powershell
ollama list
$env:GATEWAY_DEMO_KEY = 'local-demo-key'
$env:GATEWAY_OLLAMA_MODEL = 'qwen2.5:3b'
python gateway.py
```

The gateway calls Ollama's [generate API](https://docs.ollama.com/api/generate) at `127.0.0.1:11434`. If your Ollama instance uses another local port, set `GATEWAY_OLLAMA_PORT` before starting the gateway.

Use the two PowerShell requests above to see a generated answer and a blocked prompt. To verify what happens during an outage, stop the Ollama instance you started for the demo and resend the normal prompt. The client and gateway audit log should show `503` and `backend_unavailable`. The gateway uses the simulator when `GATEWAY_OLLAMA_MODEL` is unset.

I ran the live check on Windows with `qwen2.5:3b`. The normal prompt returned a generated answer (`200`). The fake-secret marker returned `403` with zero model calls. After I stopped the Ollama test instance, the same normal request returned `503` with `backend_unavailable`.

The integration tests send real local HTTP requests to a stand-in for Ollama. They verify the upstream call count and the sanitized `503` response.

```sh
python -m unittest -v
```

## Portfolio inspiration

Kaden Hicklin's Secure AI Gateway project inspired this demo.
