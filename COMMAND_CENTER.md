# AI Security Command Center — software foundation

## What changed

The original working gateway checks a shared API key, blocks the synthetic `DEMO_SECRET_` marker, redacts `example.com` addresses, and forwards to a simulator or Ollama. It remains intact on port 8000.

The command center is a separate entry point on port 8001 that reuses its policy and backend. Run this service instead of the original gateway when demonstrating human review. Direct use of the original gateway does not enforce the new approval workflow.

| Input | Command-center outcome | Model calls |
| --- | --- | --- |
| Normal prompt + client key | 200 with answer | 1 |
| Missing/invalid credential | 401 | 0 |
| `DEMO_SECRET_` anywhere | 403, cannot be overridden | 0 |
| Sample `example.com` address | Redacted, then 202 pending review | 0 until approved |
| `REVIEW_REQUIRED` marker | 202 pending review | 0 until approved |
| Reviewer approves pending request | 200 with answer to reviewer | 1 |
| Reviewer denies | 200 denial | 0 |
| Expired, already decided or unknown request | 409 | 0 |
| Backend unavailable | Sanitized 503; no automatic retry | At most one attempt |

The review marker is a lab trigger, not a prompt-injection detector. Input redaction is narrow and intentional; arbitrary domains, SSNs, keys, encoded secrets and model outputs are not scanned. Use synthetic data.

## Start on Windows

```powershell
cd 'C:\Users\Wrlad\Documents\Codex\2026-12-07\new-chat\work\ai-security-command-center'
.\start-center.ps1
```

The launcher generates random keys when absent and keeps them in its process environment. It prints them only to your local terminal. Do not share that terminal screenshot. No keys are included in the repository. If script execution is restricted, set three different `CENTER_CLIENT_KEY`, `CENTER_REVIEWER_KEY`, and `CENTER_DEVICE_KEY` environment variables (at least 24 characters), then run `python command_center.py` with your installed Python executable. Python 3.10+ is required; there are no third-party packages.

For real local inference, start Ollama and set this before the launcher:

```powershell
$env:GATEWAY_OLLAMA_MODEL = 'qwen2.5:3b'
```

Leave it unset for a deterministic simulation. The startup console identifies the backend. Open http://127.0.0.1:8001, enter the client key and reviewer key, click Connect reviewer, then use the four sample buttons. A browser refresh clears credentials. Stop the server with Ctrl+C.

## API and terminal contract

All API calls require `Authorization: Bearer <role-key>`. POST bodies must be JSON, maximum 8192 bytes. The host must be localhost/127.0.0.1 with the service port. Foreign browser origins are denied; no CORS permission is provided.

| Method/path | Role | Body / result |
| --- | --- | --- |
| POST `/api/chat` | client | `{ "prompt": "..." }`; returns answer or pending request ID |
| GET `/api/status` | reviewer | Pending sanitized prompts plus newest 100 metadata events |
| GET `/api/status` | device | Same events and queue metadata, **no prompt text** |
| POST `/api/decisions` | reviewer | `{ "request_id": "...", "decision": "approve" }` or `deny` |

An approval uses the server-held sanitized prompt, never replacement text sent by the reviewer. A lock consumes each request before forwarding, preventing double submission by concurrent reviewers. Approval is not a reusable permission. On backend failure or lost response, the request stays consumed; resubmission creates a new request requiring a new decision. The initiating client gets a pending ID; the resulting answer is returned to the approving reviewer, not asynchronously delivered to the original client in this version.

Run `python terminal_simulator.py` in a terminal with `CENTER_DEVICE_KEY` set. It prints pending count and the latest five events, using the same API intended for the physical display. Poll at about 3–5 seconds; use event `seq` to detect new alerts. Events include timestamp, request ID, action, reason and actor role. The terminal should signal `block`, `reject`, `pending`, `expired`, and `error` events. No firmware or physical hardware is included yet.

## Storage and security boundaries

- SQLite `runtime/audit.sqlite3` persists metadata only; the newest 10,000 events are retained. There is no Splunk delivery yet. Logs record decisions and forwarding attempts so you can explain what happened and why without capturing prompt/answer content.
- Pending prompts live only in process memory, are limited to 100, and expire after five minutes. Restart cancels pending requests; historical `pending` events remain history, not executable queue entries. The service periodically removes expired prompts.
- Client, reviewer and device keys must differ. Roles are authenticated separately. Anyone possessing both client and reviewer keys can self-approve; this single-person lab is not organizational separation of duties.
- The dashboard uses text nodes for untrusted content, no browser credential storage, and a restrictive content security policy. Only the authenticated reviewer API exposes pending sanitized prompts. The page itself is public on loopback.
- This is a loopback-only lab, not a production server. Python's HTTP server implements basic checks only: https://docs.python.org/3.13/library/http.server.html . No TLS, per-user identity, MFA, rate limiting, multi-process queue, durable approvals, or tamper-proof audit trail is claimed.
- Ollama remains reachable directly by software on the host. The gateway is not yet an enforced network boundary or a complete zero-trust architecture. A physical ESP32 cannot connect to loopback; add an authenticated TLS deployment boundary and block direct backend access before LAN use. Do not simply bind this development server to all interfaces.

## Validation

`python -m unittest -v` runs the original Ollama integration tests and command-center HTTP tests. They verify normal forwarding, block precedence, redaction before approval, missing/wrong-role keys, denial, timeout, concurrent approvals, replay rejection, restart behavior, sanitized backend failures, queue limits, request validation, origin/host checks and absence of sample prompt/answer/credential text in the audit database. `python demo.py` verifies the five original gateway scenarios.

## Next phases

1. Software foundation (this branch): local dashboard, metadata alerts, roles, review lifecycle, terminal API and tests.
2. Deployment boundary: TLS, backend isolation, individual identities, credential rotation, abuse limits; decide whether physical buttons may approve or only acknowledge alerts.
3. ESP32: provision a device identity, display safe event summaries, LED/buzzer alerts, reconnect behavior and status heartbeat. Validate on the exact board/display before enclosure design.
4. Enclosure: measure actual board/display/buttons, design mounts and cable relief, print a fit test before the finished case.
5. Portfolio: document threat model, demonstrate tests and explain limitations; add Splunk HEC only with a bounded delivery queue, failure handling and metadata-only payloads.

## Explain it in an interview

Practice explaining: what the two DLP demo rules detect and miss; why blocked requests cannot be approved; why device credentials cannot review; what the audit stores and omits; what happens on timeout/restart; and why this does not by itself establish zero trust. You should be able to trace one normal, one blocked and one approved request through the code and logs.
