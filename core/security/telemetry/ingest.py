"""Manual import of timestamped BusyBox httpd -vv records from this lab."""
import argparse
from datetime import datetime, timezone
import json
import re
import urllib.request

LOKI = "http://127.0.0.1:3100/loki/api/v1/push"
LINE = re.compile(
    r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.(\d{1,9})Z '
    r'\[::ffff:([\d.]+)\]:(\d+): (url|response):(.+)'
)


def payload(lines):
    values = []
    for line in lines:
        match = LINE.fullmatch(line.strip())
        if not match:
            continue
        stamp, fract, ip, port, kind, value = match.groups()
        utc = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
        ns = str(int(utc.timestamp()) * 10**9 + int(fract.ljust(9, '0')))
        record = dict(source_ip=ip, source_port=int(port), event_type=kind,
                      value=value, service="http-honeypot")
        values.append([ns, json.dumps(record)])
    if not values:
        raise ValueError("No matching BusyBox events")
    values.sort(key=lambda pair: int(pair[0]))
    labels = dict(job="honeypot", host="lab-security",
                  service="http-honeypot", environment="research")
    return {"streams": [{"stream": labels, "values": values}]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args()
    with open(args.file, encoding="utf-8") as source:
        batch = payload(source)
    if args.push:
        req = urllib.request.Request(LOKI, data=json.dumps(batch).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as response:
            print("HTTP status:", response.status)
            print("Events submitted:", len(batch["streams"][0]["values"]))
    else:
        print(json.dumps(batch, indent=2))
