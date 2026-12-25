"""Sanitized BusyBox log example. Count URL events, like the Grafana dashboard."""
import json
import re
import sys

def events(lines):
    for line in lines:
        match = re.fullmatch(r'(\S+) \[::ffff:([\d.]+)\]:(\d+): (url|response):(.+)', line.rstrip())
        if match:
            timestamp, address, port, kind, value = match.groups()
            yield dict(timestamp=timestamp, source_ip=address, source_port=int(port),
                       event_type=kind, value=value)

if __name__ == '__main__':
    count = 0
    for event in events(sys.stdin):
        print(json.dumps(event))
        count += event['event_type'] == 'url'
    print(f'Requests: {count}', file=sys.stderr)
