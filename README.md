# MacBook cybersecurity homelab

I wanted to answer a small question. If a client opens a fictional inventory file on a machine that cannot reach my dashboards, can I still see the request in Grafana?

I built this on a six-core Intel MacBook Pro with 16 GB of RAM. One Ubuntu VM runs eight management containers. The other serves a synthetic document portal called Northstar Operations. One inventory request produced **two log records and one counted visit**. The Mac moves the logs between VMs manually.

[Build story](BUILD.md) · [Illustrated article](https://mansahaj.github.io/macbook-homelab/) · [PDF tour](homelab.pdf) · [Security dashboard](security-operations.json) · [Operations guide](OPERATIONS.md)

![The original management VM dashboard](grafana.png)

## Find the code

| Directory | Contents |
|---|---|
| [core](core/) | Six Compose projects, Caddy, monitoring, management firewall and the Python importer |
| [research](research/) | Boot policy, lab-mode CLI, isolation test, HTTP decoy and synthetic documents |
| [host](host/) | Mac log transfer and optional encrypted backup tool |
| [ai](ai/) | Optional Mac collector and Grafana dashboard for an existing llama.cpp server |
| [dashboards](dashboards/) | Four infrastructure dashboards alongside the root [Security Operations dashboard](security-operations.json) |
| [tests](tests/) | Offline parser, payload, dashboard and shell checks |

**Build status.** I verified the running lab with a synthetic HTTP request. These public setup scripts are a reconstruction for a fresh machine. I haven’t run the full rebuild from this checkout. The [source notes](OPERATIONS.md#source-notes) identify what changed.

## Try the parser first

From a checkout with Python 3.8 or newer, run

```bash
python3 requests.py < sample.log
python3 core/security/telemetry/ingest.py sample.log
python3 tests/check.py
```

The first example prints two JSON lines and reports `Requests: 1`. The second previews a Loki payload with the original nanosecond timestamps. Neither sends data. The sample uses a documentation address. The full lab below generates a fresh event for the dashboard.

## How the machines fit together

```mermaid
flowchart TD
    M[Mac browser] -->|HTTPS| C
    S[Second Mac] -->|Tailscale Serve| C
    subgraph CORE["lab-core · Ubuntu 24.04 · 2 vCPU / 4 GB / 50 GB"]
      C[Caddy] --> G[Grafana]
      C --> K[Uptime Kuma]
      C --> P[Portainer]
      N[Node Exporter and cAdvisor] -->|15 s scrapes| R[Prometheus]
      R --> G
      A[Alloy] --> L[Loki]
      I[Python importer] --> L
      L --> G
    end
    subgraph SEC["lab-security · Ubuntu 24.04 · 4 vCPU / 6 GB / 60 GB"]
      T[Disposable client] -->|research-net| H[Northstar HTTP]
      H --> D[Docker logs]
    end
    D -->|Pulled by Multipass| X[Mac batch transfer]
    X --> I
```

Both guests share one host and a virtual subnet. The core firewall filters management ports before Docker rewrites destinations. The research VM drops outbound traffic by default with a few exceptions. Its internal bridge has no gateway. Keep the decoy private and use synthetic data only. The Docker sockets on the management VM grant powerful access, even when mounted read-only.

## Rebuild on a fresh Intel Mac

Use a private, trusted network. This walkthrough assumes macOS, [Multipass](https://canonical.com/multipass/install), Git, Python 3 and an internet connection for installation. Allow 10 GB of guest RAM plus host overhead and space for two growing disks and snapshots. No external drive is required for the demo.

**Use new VM names as shown on a clean host.** If you already have either VM, stop here and inspect the files instead. The setup scripts install system services and firewall policies. Do not run them on an existing server. Review the [differences from my live build](OPERATIONS.md#source-notes) before starting.

### 1. Create the guests · Mac terminal

```bash
git clone https://github.com/mansahaj/macbook-homelab.git
cd macbook-homelab
multipass list
```

If using the ZIP, open the extracted folder instead. Run all Mac commands from the repository root.

```bash
multipass launch 24.04 --name lab-core --cpus 2 --memory 4G --disk 50G
multipass launch 24.04 --name lab-security --cpus 4 --memory 6G --disk 60G
multipass transfer --recursive core lab-core:/home/ubuntu/homelab
multipass transfer --recursive research lab-security:/home/ubuntu/homelab-security
multipass list
multipass exec lab-core -- ls /home/ubuntu/homelab/scripts/setup
multipass exec lab-security -- ls /home/ubuntu/homelab-security/scripts/setup
```

Record each VM’s eth0 IPv4 address. The lab assumes the Mac is the default IPv4 gateway and the Multipass SSH client. Check that 172.30.0.0/24 is unused. Pick a different subnet in [research setup](research/scripts/setup) if it overlaps an existing network. All VM commands below run as the default ubuntu user unless prefixed with sudo.

### 2. Bring up management · Mac, then lab-core

```bash
multipass shell lab-core
```

Inside **lab-core** run

```bash
ip -br addr show eth0
ip route
echo "$SSH_CONNECTION"
sudo apt-get update
sudo install -Dm644 ~/homelab/monitoring/metrics/local.conf /etc/systemd/system/prometheus-node-exporter.service.d/local.conf
sudo apt-get install -y docker.io docker-compose-v2 nftables prometheus-node-exporter openssl curl
sudo systemctl enable --now docker
bash ~/homelab/scripts/setup
sudo docker ps
sudo nft list table inet segmentation
sudo systemctl list-timers segmentation-rollback.timer --no-pager
```

[Setup](core/scripts/setup) pulls images first. It generates a Grafana secret, writes per-stack IP settings, restricts backend ports, starts the collectors, extracts Portainer’s public certificate locally and starts Caddy. Stop on errors. The new segmentation table has a **15-minute rollback**. Keep the original shell open. Only the segmentation table rolls back. Backend protection stays enabled.

In a **second Mac terminal** verify a fresh connection and all three routes before cancelling the timer.

```bash
multipass exec lab-core -- hostname
CORE_IP=$(multipass exec lab-core -- ip -4 -o addr show eth0 | awk '{split($4,a,"/"); print a[1]; exit}')
echo "$CORE_IP"
multipass exec lab-core -- sudo docker cp caddy:/data/caddy/pki/authorities/local/root.crt /home/ubuntu/homelab-root.crt
multipass exec lab-core -- sudo chmod 644 /home/ubuntu/homelab-root.crt
mkdir -p local
multipass transfer lab-core:/home/ubuntu/homelab-root.crt local/root.crt
for name in grafana uptime portainer; do
  curl --cacert local/root.crt --resolve "$name.home.arpa:443:$CORE_IP" \
    -sS -o /dev/null -w "$name %{http_code}\n" "https://$name.home.arpa/"
done
```

Confirm the address matches eth0. Expect lab-core and HTTP 2xx or 3xx for every site. If necessary, set CORE_IP to the recorded address. If the timer expired, follow [recovery](OPERATIONS.md#recovery). On success, back inside **lab-core** run

```bash
sudo systemctl stop segmentation-rollback.timer
sudo nft list table inet segmentation && sudo systemctl enable homelab-segmentation
sudo docker restart portainer
exit
```

### 3. Sign in and connect Grafana · Mac

On a fresh Mac, check for existing entries before adding this line. Replace conflicting entries instead of appending duplicates.

```bash
grep 'home.arpa' /etc/hosts
echo "$CORE_IP grafana.home.arpa uptime.home.arpa portainer.home.arpa" | sudo tee -a /etc/hosts
openssl x509 -in local/root.crt -noout -fingerprint -sha256
multipass exec lab-core -- openssl x509 -in /home/ubuntu/homelab-root.crt -noout -fingerprint -sha256
open local/root.crt
```

For browser access, compare fingerprints and trust only your own Caddy root for SSL in Keychain Access. Trusting a CA affects other sites too. Remove it after teardown. Never export the CA key. To avoid adding trust, keep using curl with --cacert for the command-line checks.

1. Open [Portainer](https://portainer.home.arpa) promptly and create the admin account. If a setup token is required, check `multipass exec lab-core -- sudo docker logs --tail 40 portainer` privately. Restart the container if setup timed out. Skip Edge Compute and select the local Docker environment.
2. Create a separate account at [Uptime Kuma](https://uptime.home.arpa). Add the checks in [Operations](OPERATIONS.md#availability).
3. Log into [Grafana](https://grafana.home.arpa) as admin. Retrieve the generated password privately using `multipass exec lab-core -- sudo cat /home/ubuntu/homelab/monitoring/metrics/grafana.secret`. Keep it out of screenshots.
4. Under Connections → Data sources add Prometheus at `http://127.0.0.1:9090` and Loki at `http://127.0.0.1:3100`. Save and test each. Grafana shares the VM network namespace, so localhost here means lab-core.
5. In Dashboards → New → Import, upload each JSON in [dashboards](dashboards/) and [security-operations.json](security-operations.json). Choose the matching source. The security dashboard will be empty until step 6.

### 4. Prepare the isolated VM · Mac, then lab-security

Before enabling the egress policy, stage the BusyBox image through the Mac. Keep the VMs separate and transfer only the image archive.

```bash
multipass exec lab-core -- sudo docker pull busybox:1.37
multipass exec lab-core -- sudo docker save -o /home/ubuntu/busybox-lab.tar busybox:1.37
multipass exec lab-core -- sudo chown ubuntu:ubuntu /home/ubuntu/busybox-lab.tar
multipass transfer lab-core:/home/ubuntu/busybox-lab.tar local/busybox-lab.tar
multipass transfer local/busybox-lab.tar lab-security:/home/ubuntu/busybox-lab.tar
multipass shell lab-security
```

Inside **lab-security** install the packages before restricting egress. Keep experimental containers stopped until after the reboot checks.

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 nftables curl
sudo systemctl enable --now docker
sudo docker load -i ~/busybox-lab.tar
ip route
resolvectl dns eth0
timedatectl timesync-status
```

Enter the first IPv4 resolver and the current numeric IPv4 time server from those outputs. If no IPv4 NTP server is selected, configure an approved IPv4 NTP source first. For an IPv6 resolver enter the address without a zone suffix or leave blank.

```bash
read -rp 'DNS IPv4 address: ' dns
read -rp 'NTP IPv4 address: ' ntp
read -rp 'DNS IPv6 address (optional): ' dns6
sudo bash ~/homelab-security/scripts/setup "$dns" "$ntp" ${dns6:+"$dns6"}
sudo lab-mode status
sudo docker network inspect research-net
sudo systemctl list-timers research-rollback.timer --no-pager
```

Keep that shell open. Setup schedules a 10-minute rollback of the new egress table and leaves the startup policy disabled until you confirm access. From a second terminal on the **Mac**, run this block within that window. Stop if the first command fails. If access was lost, wait for rollback and inspect the policy before retrying.

```bash
multipass exec lab-security -- hostname &&
multipass exec lab-security -- sudo systemctl stop research-rollback.timer &&
multipass exec lab-security -- sudo nft list table inet lab_egress &&
multipass exec lab-security -- sudo systemctl enable lab-egress
```

Once the service is enabled, exit the guest shell. On the **Mac** reboot and verify the system comes back in experiment mode.

```bash
multipass restart lab-security
multipass exec lab-security -- sudo lab-mode status
multipass exec lab-security -- systemctl is-active docker
multipass exec lab-security -- resolvectl query --cache=no example.com
multipass exec lab-security -- curl -I --max-time 5 https://example.com
```

Expect Docker active, DNS results and an HTTPS timeout. If HTTPS succeeds, stop and check the live rules. Verify the [management boundary](OPERATIONS.md#firewall-checks) before deploying the portal.

### 5. Check container isolation and serve Northstar · lab-security

Enter with `multipass shell lab-security` on the Mac. In the guest run

```bash
cd ~/homelab-security/infrastructure/isolation-test
sudo docker compose up -d
sudo docker exec isolation-client wget -T 5 -qO- http://test-server:8080
sudo docker exec isolation-client id
sudo docker exec isolation-client touch /test-file
sudo docker exec isolation-client ip route
sudo docker compose down
```

Expected results are an internal HTTP response, UID 65534, an intentional read-only error and only the connected subnet. The external research-net survives Compose teardown. For a clean checkpoint, exit and run the [snapshot commands](OPERATIONS.md#recovery) before returning to lab-security.

```bash
cd ~/homelab-security/deception/http-honeypot
sudo docker compose up -d
sudo docker port http-honeypot
sudo docker exec http-honeypot ip route
exit
```

No ports should print. The route list should have no default gateway.

### 6. Trace a request · Mac

```bash
bash host/collect.sh
```

The helper generates a fresh synthetic request, checks the last two Docker records, transfers them and calls the importer on lab-core. Expect the equipment inventory, HTTP 204 and two events submitted. This shortcut assumes a quiet lab with one client. It has no durable cursor, deduplication or concurrency handling.

In Grafana Explore, select Loki and use

```logql
{job="honeypot",host="lab-security"} | json | event_type="url"
```

Look for /documents/inventory.txt. Security Operations should count one request and one HTTP 200 for a single run in the selected interval. Docker can reuse IPs. Distinct IPs do not count people. This validates telemetry only. AI agent and deception experiments remain future work.
