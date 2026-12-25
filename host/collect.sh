#!/bin/bash
# One batch per request. Run on the Mac on a quiet lab.
set -euo pipefail
umask 077
file=$(mktemp)
trap 'rm -f "$file"' EXIT
multipass exec lab-core -- curl -fsS http://127.0.0.1:3100/ready
multipass exec lab-security -- bash /home/ubuntu/homelab-security/scripts/request
multipass exec lab-security -- bash -c 'sudo docker logs --timestamps --tail 2 http-honeypot 2>&1' > "$file"
grep -q 'url:/documents/inventory.txt' "$file"
grep -q 'response:200' "$file"
dest=/home/ubuntu/homelab/security/telemetry
multipass transfer "$file" "lab-core:$dest/honeypot.log"
multipass exec lab-core -- python3 "$dest/ingest.py" "$dest/honeypot.log" --push
