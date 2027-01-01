from pathlib import Path
import json
import subprocess
import tempfile
import sys
import bridge as b

raw=''.join('llamacpp:'+k+' 0\n' for k in b.FIELDS)
raw+='cpu_seconds_total 3.7\nmemory_bytes 852000000\nmemory_peak_bytes 890000000\n'
data=b.render(raw+'junk 22\n# HELP hello\nllamacpp:unknown 4\n',1234)
assert len(data.splitlines())==14
assert 'junk' not in data and 'unknown' not in data
for bad in ('',raw+raw,raw.replace('3.7','nan'),raw.replace('3.7','-4')):
    try:
        b.render(bad,1234)
    except ValueError:
        continue
    raise AssertionError('Bad input accepted')
with tempfile.TemporaryDirectory() as d:
    for n in [1234,1235]:
        subprocess.run([sys.executable,'-I','-c',b.WRITE,d,b.render(raw,n)],check=True)
        assert (Path(d)/'llama.prom').read_text()==b.render(raw,n)
compile(b.READ,'read','exec')
subprocess.run(['bash','-n','-c',b.SETUP],check=True)
dashboard=json.loads(Path(__file__).with_name('inference.json').read_text())
assert len(dashboard['panels'])==10
for p in dashboard['panels']:
    for target in p['targets']:
        for metric in b.re.findall('homelab_ai_[a-z_]+', target['expr']):
            assert metric+' ' in data,metric
print('Collector, atomic replacement and dashboard references passed')
from unittest.mock import patch
from contextlib import redirect_stdout
import io
seen=[]
def fake(host,*args):
    if 'inspect' in args:
        return '233'
    if 'nsenter' in args:
        return raw.replace('tokens_predicted_total 0','tokens_predicted_total 9') if 'test' in args else raw
    if 'curl' in args:
        return json.dumps({'data':{'result':[{'metric':{'job':'lab-core'},'value':[0,'9']}]}})
    seen.append(args[-1])
with patch.object(b,'vm',fake),patch.object(b.time,'sleep'),redirect_stdout(io.StringIO()):
    assert b.collect(True)==9
assert len(seen)==2
print('Mock inference and Prometheus confirmation passed')
