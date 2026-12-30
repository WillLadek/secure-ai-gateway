"""Read the same metadata-only interface planned for an ESP32 display."""
import json
import os
from urllib.request import Request, urlopen

if __name__ == '__main__':
    request = Request('http://127.0.0.1:8001/api/status', headers={'Authorization': 'Bearer ' + os.environ.get('CENTER_DEVICE_KEY', '')})
    with urlopen(request, timeout=5) as response:
        state = json.load(response)
    print('AI SECURITY TERMINAL | pending:', state['pending_count'])
    for event in state['events'][:5]:
        print(event['action'], '|', event['reason'], '|', event['request_id'][:12])
