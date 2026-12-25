# MacBook cybersecurity homelab

I used an Intel MacBook Pro and two Ubuntu VMs to trace a request from an isolated document server to Grafana. The management VM runs eight containers. The research VM runs a decoy web server with no published ports.

[Read the illustrated article](https://mansahaj.github.io/macbook-homelab/) · [Read the build log](BUILD.md) · [View the carousel](homelab.pdf) · [Grafana dashboard](security-operations.json)

![Grafana showing CPU, memory, disk, network traffic, uptime and monitoring health](grafana.png)

## Try the counting example

From the repo root with Python 3.8 or later, run

```sh
python3 requests.py < sample.log
```

The sample uses a documentation IP address. Expect two JSON records on stdout and `Requests: 1` on stderr. This offline example illustrates the counting rule. It handles the specific BusyBox log format in the sample and skips unrecognized lines. It doesn't send data to Loki or deduplicate imports.

## Use the dashboard

Import `security-operations.json` in Grafana and select a Loki data source. The dashboard expects streams labelled `job="honeypot"`, `host="lab-security"` and `service="http-honeypot"`. Log entries must be JSON with `source_ip`, `event_type` and `value`. Use a time range covering the ingested records. Unique source addresses count addresses, not people.

## Scope

This is a public record of the build with selected artifacts. The live VM configuration, private keys, raw logs and credentials stay off GitHub. The static article lives in [index.html](index.html). Preview it with `python3 -m http.server 8000 --bind 127.0.0.1`.
