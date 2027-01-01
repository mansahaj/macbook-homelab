# AI Infrastructure & Inference

Run this optional integration on the Intel Mac hosting both Multipass guests. It assumes the existing authenticated llama-server on lab-security with --metrics enabled, a key at /etc/homelab/ai/llama-api.key and cgroup v2. Core needs the Node Exporter service from this repo and Prometheus scraping it under job lab-core.

1. Inspect [bridge.py](bridge.py) and run `python3 ai/test_bridge.py` from the repo root.
2. Run `python3 ai/bridge.py setup` once. This adds a dedicated systemd override on Core and restarts Node Exporter briefly. The existing loopback binding is preserved. Unexpected command lines abort setup. If already installed, skip this step.
3. Run `python3 ai/bridge.py test`. It reads a baseline, submits a short local request and checks that the counter rose and reached Prometheus. Allow up to 40 seconds after inference. Test with no other clients active.
4. Start `python3 ai/bridge.py watch` in a foreground terminal. Ctrl+C stops the Mac loop. Use `once` to publish just one snapshot.
5. In Grafana open Dashboards → New → Import, upload [inference.json](inference.json) and choose the Prometheus data source. A separate terminal can run the test again.

The Mac runs a fixed Python probe in the server network namespace. Only the probe reads the key. The host validates an allowlist of numeric values and sends them to Core as a single textfile, atomically replaced by the ubuntu account. No inbound ports, direct VM route or change to nftables is needed. Users with Docker or sudo access are trusted. Core's ubuntu user can write metrics into this directory.

The default 15-second polling interval can miss short requests. The dashboard uses container memory including charged cache, so it can differ from Docker stats. Counters reset with the server. Sample age compares Prometheus time with the Mac clock. After 60 seconds without updates, new readings are hidden but historical data stays visible. Short tests do not measure steady-state performance or total request count.

If the test fails, inspect `sudo docker compose ps` in the AI directory on Security. Check the actual exporter command using `systemctl cat prometheus-node-exporter` on Core. Never share the key. To undo the integration, stop watch and run on Core:

```bash
sudo rm -f /etc/systemd/system/prometheus-node-exporter.service.d/zz-homelab-ai.conf
sudo systemctl daemon-reload
sudo systemctl restart prometheus-node-exporter
rm -f /var/lib/homelab-ai/llama.prom
```
