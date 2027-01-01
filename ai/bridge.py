"""Run on the Multipass host. Only numeric samples cross from Security to Core."""
import argparse
import json
import math
import re
import subprocess
import time

FIELDS = (
    "prompt_tokens_total", "prompt_tokens_cached_total", "prompt_seconds_total",
    "tokens_predicted_total", "tokens_predicted_seconds_total",
    "prompt_tokens_seconds", "predicted_tokens_seconds", "requests_processing",
    "requests_deferred", "kv_preemptions_total",
)
RESOURCES = ("cpu_seconds_total", "memory_bytes", "memory_peak_bytes")
DIRECTORY = "/var/lib/homelab-ai"
DROPIN = "/etc/systemd/system/prometheus-node-exporter.service.d/zz-homelab-ai.conf"

# The namespace switch affects networking only. The secret stays on Security.
READ = """
from pathlib import Path
import urllib.request as u
import json, sys
class NoRedirect(u.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None
opener = u.build_opener(u.ProxyHandler({}), NoRedirect())
key = Path('/etc/homelab/ai/llama-api.key').read_text().strip()
def call(path, data=None):
    req = u.Request('http://127.0.0.1:8080/' + path, data,
                    {'Authorization':'Bearer ' + key, 'Content-Type':'application/json'})
    with opener.open(req, timeout=60) as response:
        return response.read(131072).decode()
if sys.argv[1] == 'test':
    answer = json.loads(call('v1/chat/completions', json.dumps({
        'model':'qwen-lab','temperature':0,'max_tokens':32,
        'messages':[{'role':'user','content':'List the four seasons in English.'}]
    }).encode()))
    assert answer['usage']['completion_tokens'] > 0
metrics = call('metrics')
pid = sys.argv[2]
group = next(line[3:] for line in Path('/proc/'+pid+'/cgroup').read_text().splitlines()
             if line.startswith('0::'))
if not group.startswith('/') or group == '/':
    raise ValueError('Expected container cgroup v2')
d = Path('/sys/fs/cgroup'+group)
cpu = dict(line.split() for line in (d/'cpu.stat').read_text().splitlines())
print(metrics)
print('cpu_seconds_total', int(cpu['usage_usec']) / 1e6)
print('memory_bytes', int((d/'memory.current').read_text()))
print('memory_peak_bytes', int((d/'memory.peak').read_text()))
"""

SETUP = """
set -eu
unit=prometheus-node-exporter
dir=$1
conf=$2
test ! -e "$conf" || { echo "Override exists. Inspect it before changing it."; exit 1; }
test "$(systemctl show -p MainPID --value "$unit")" != 0
pid=$(systemctl show -p MainPID --value "$unit")
args=$(tr '\\000' ' ' < "/proc/$pid/cmdline")
test "$args" = '/usr/bin/prometheus-node-exporter --web.listen-address=127.0.0.1:9100 ' ||
    { echo "Unexpected exporter flags. Leaving them untouched."; exit 1; }
install -d -m 755 -o ubuntu -g ubuntu "$dir"
printf '%s\\n' '[Service]' 'ExecStart=' "ExecStart=${args}--collector.textfile.directory=$dir" > "$conf"
systemctl daemon-reload
if ! systemctl restart "$unit" || ! curl -fsS --retry 4 --retry-connrefused http://127.0.0.1:9100/metrics | grep '^node_textfile_scrape_error 0$'; then
    rm "$conf"
    systemctl daemon-reload
    systemctl restart "$unit"
    exit 1
fi
"""

WRITE = """
import os, sys, tempfile
with tempfile.NamedTemporaryFile(dir=sys.argv[1], mode='w', delete=False) as f:
    f.write(sys.argv[2])
os.chmod(f.name, 0o644)
os.replace(f.name,sys.argv[1]+'/llama.prom')
"""

def vm(name, *cmd):
    return subprocess.run(['multipass','exec',name,'--',*cmd], check=True,
                          stdout=subprocess.PIPE, text=True, timeout=100).stdout

def render(raw, now):
    values = {}
    for line in raw.splitlines():
        bits = line.split()
        if len(bits) != 2:
            continue
        key, value = bits
        if key.startswith('llamacpp:') and key[9:] in FIELDS:
            key = key[9:]
        elif key not in RESOURCES:
            continue
        number = float(value)
        if not math.isfinite(number) or number < 0 or key in values:
            raise ValueError('Invalid sample for ' + key)
        values[key] = number
    missing = set(FIELDS + RESOURCES) - values.keys()
    if missing:
        raise ValueError('Missing series: ' + ', '.join(sorted(missing)))
    values['last_success_timestamp_seconds'] = int(now)
    return ''.join(f'homelab_ai_{k} {v}\n' for k,v in sorted(values.items()))

def collect(test=False):
    pid = vm('lab-security','sudo','docker','inspect','-f','{{.State.Pid}}','llama-server').strip()
    if not re.fullmatch('[1-9][0-9]*',pid):
        raise RuntimeError('llama-server is stopped')
    if test:
        before = collect()
    raw = vm('lab-security','sudo','nsenter','-t',pid,'-n','python3','-I','-c',
             READ,'test' if test else 'read',pid)
    data = render(raw,time.time())
    vm('lab-core','python3','-I','-c',WRITE,DIRECTORY,data)
    print(data,flush=True)
    count = float(next(line.split()[1] for line in data.splitlines()
                       if line.startswith("homelab_ai_tokens_predicted_total ")))
    if test:
        if count <= before:
            raise RuntimeError("Generated tokens did not increase")
        url = ("http://127.0.0.1:9090/api/v1/query?query="
               "homelab_ai_tokens_predicted_total")
        for _ in range(8):
            time.sleep(5)
            samples = json.loads(vm("lab-core","curl","-fsS",url))["data"]["result"]
            if any(x["metric"].get("job") == "lab-core" and
                   float(x["value"][1]) >= count for x in samples):
                print("Prometheus confirmed generated tokens:", count)
                return count
        raise RuntimeError("Sample written but not confirmed in Prometheus within 40s")
    return count

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=['setup','once','test','watch'])
    action = parser.parse_args().action
    if action == 'setup':
        print(vm('lab-core','sudo','bash','-c',SETUP,'setup',DIRECTORY,DROPIN))
    elif action == 'watch':
        while True:
            start = time.monotonic()
            try:
                collect()
            except (subprocess.SubprocessError, ValueError, RuntimeError) as exc:
                print('Sample failed:',type(exc).__name__,flush=True)
            time.sleep(max(1,15-(time.monotonic()-start)))
    else:
        collect(action == 'test')
