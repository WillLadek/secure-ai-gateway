"""Call an Ollama model on the same machine."""

import json
from http.client import HTTPConnection, HTTPException

MAX_RESPONSE_BYTES = 1024 * 1024


class BackendUnavailable(Exception):
    """The model could not produce a usable response."""


class OllamaBackend:
    def __init__(self, model, port=11434):
        if not 1 <= port <= 65535:
            raise ValueError("Use a port between 1 and 65535.")
        self.model = model
        self.port = port

    def generate(self, prompt):
        body = json.dumps({
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"num_predict": 128},
        }).encode("utf-8")

        connection = HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            connection.request(
                "POST", "/api/generate", body, {"Content-Type": "application/json"}
            )
            response = connection.getresponse()
            if response.status != 200:
                raise BackendUnavailable()

            raw_response = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw_response) > MAX_RESPONSE_BYTES:
                raise BackendUnavailable()
            result = json.loads(raw_response)
        except (OSError, HTTPException, ValueError):
            raise BackendUnavailable() from None
        finally:
            connection.close()

        text = result.get("response") if isinstance(result, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise BackendUnavailable()
        return text
