# Operating the lab

[Start here](README.md) · [Build notes](BUILD.md)

## Source notes

The live machines were built over several sessions. This edition reconstructs a fresh installation from the terminal history and saved project files. The live Mac and VM disks were not available for export. Treat the commands as a reference build, not a backup.

| Component | What is here |
|---|---|
| Original public materials | Build log, Pages article, screenshots, PDF, sample parser and security dashboard. The original GitHub layout keeps these in the root. |
| Grafana | Three additional saved JSON exports for containers, logging and HTTP traffic. Homelab.json recreates the VM panels from the recorded queries. |
| Core | Portainer, Caddy, Prometheus, Alloy and node exporter settings reflect the recorded setup. Compose files, Loki configuration, cAdvisor mounts and unit definitions were assembled from the available excerpts and inspections. Kuma accounts, monitor IDs, Docker volumes and UI settings are not exported. |
| Research | Northstar, synthetic documents, isolation test, lab-mode and firewall rules follow the recorded build. IP settings are now install-time inputs. The CLI adds a check for running containers before maintenance. |
| Setup and import | New setup wrappers install the services. The importer preserves the original event format but now previews by default. The Mac helper runs the original manual transfer as one batch. |
| Backup | Optional saved script with segmentation service added to its inventory. An actual disaster recovery drill is pending. |

The observed environment used Ubuntu 24.04 x86-64, Docker 29.1.3 and Compose 2.40.3. Some image tags track releases. Confirm image availability before installing. Record exact digests with `sudo docker image ls --digests` for repeat runs. Pin tested digests before relying on reproducibility. Never commit generated certificates, keys, secrets, VM logs or backup archives.

## Availability

On lab-core check the local APIs after startup.

```bash
curl -fsS http://127.0.0.1:9090/-/ready
curl -i http://127.0.0.1:3100/ready
curl -fsS 'http://127.0.0.1:9090/api/v1/query?query=up' | python3 -m json.tool
curl -fsSG http://127.0.0.1:9090/api/v1/query --data-urlencode 'query=count(container_memory_working_set_bytes{name!=""})'
sudo docker exec prometheus promtool check config /etc/prometheus/prometheus.yml
sudo docker logs --tail 30 alloy
```

Allow time for the first scrape and Loki startup. A persistent 503 merits checking `sudo docker logs --tail 50 loki`. Expect lab-core, prometheus and cadvisor up. If only the root cgroup appears, verify the containerd socket and Docker storage configuration. When changing Prometheus, check the config before `sudo docker kill --signal=SIGHUP prometheus`.

In Kuma create four checks against the **lab-core eth0 IPv4 address**. Use a 30-second interval and record retries. The Kuma container reaches the VM via its Docker bridge. Its localhost refers to itself.

| Name | Type | Target |
|---|---|---|
| SSH | TCP | 22 |
| Caddy | TCP | 443 |
| Portainer | TCP | 9443 |
| Grafana | HTTP | http://CORE_IP:3000/api/health |

Replace CORE_IP with the VM address. This tests the Grafana backend. Test the HTTPS path separately from the Mac. For an optional outage drill, run `date -u && sudo docker stop portainer` in lab-core. Wait for the Down event, run `sudo docker start portainer` and record Up. Always restart Portainer. Detection time depends on retry settings. A host outage also takes Kuma offline.

## Firewall checks

On the Mac, use the CORE_IP from the README.

```bash
for p in 22 443 3000 3001 9443; do nc -G 3 -zv "$CORE_IP" "$p"; done
multipass exec lab-security -- nc -zv -w 3 "$CORE_IP" 22
multipass exec lab-security -- nc -zv -w 3 "$CORE_IP" 443
multipass exec lab-core -- sudo nft list table inet segmentation
multipass exec lab-core -- sudo nft list table inet homelab
```

Expect only 22 and 443 from the host. Both guest requests should time out and counters should rise. For IPv6, find the core address via `multipass exec lab-core -- ip -6 addr show eth0 scope global` and repeat the guest checks with nc -6 and the numeric address without the prefix. The eth0 exception is IPv4 only. The policy protects named ports and trusts the gateway address. It does not authenticate a device by its IP.

Inside lab-security, verify packet drops on the ordinary Docker bridge separately from the absence of a default route on research-net.

```bash
sudo nft list chain inet lab_egress forward
sudo docker run --rm --pull never --network bridge --cap-drop ALL --security-opt no-new-privileges:true busybox:1.37 wget -T 5 -O /dev/null http://192.0.2.1
sudo nft list chain inet lab_egress forward
sudo docker run --rm --pull never --network research-net --cap-drop ALL busybox:1.37 ip route
```

The documentation address should time out. Compare counter deltas. Other traffic can affect counters. A timeout alone proves little. If internal HTTP times out, inspect bridge filtering and the forward chain before changing any rule. Do not flush the shared ruleset.

During the isolation test, inspect the actual controls in lab-security.

```bash
sudo docker exec isolation-client grep -E 'CapEff|CapPrm|NoNewPrivs|Seccomp' /proc/self/status
sudo docker exec isolation-client sh -c 'echo ok >/tmp/test && cat /tmp/test'
sudo docker inspect isolation-client --format '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}}'
sudo docker stats --no-stream
```

Expect zero effective capabilities, NoNewPrivs 1, seccomp 2, writable tmpfs and limits of 67108864 bytes, 250000000 NanoCPUs and 32 processes.

## Maintenance

On lab-security stop the research services before updates. The temporary opening also affects forwarding. Do not run untrusted workloads on this VM.

```bash
cd ~/homelab-security/deception/http-honeypot
sudo docker compose down
sudo docker ps
sudo lab-mode maintenance
sudo apt-get update
sudo lab-mode experiment
sudo lab-mode status
```

Restore experiment mode even if updates fail. Docker startup checks both chains. It can fail to restart during maintenance. Return to experiment mode and start Docker again before starting the decoy. The firewall service is a oneshot. Check live rules with lab-mode instead of relying on systemd status. DNS is still an outbound channel. The time source may rotate. Verify with timedatectl timesync-status after a reboot. These controls do not provide full isolation from hostile code.

## Optional second Mac

1. Install [Tailscale](https://tailscale.com/download) on lab-core and the second Mac. Leave lab-security off the tailnet. On core use `sudo tailscale up --shields-up --accept-dns=false` and check `tailscale status`.
2. In your tailnet policy allow only the intended second device to reach core TCP 22 and 443. Check existing grants for wider access before running `sudo tailscale set --shields-up=false`.
3. On core use `sudo tailscale serve --bg --tcp=443 tcp://127.0.0.1:8443` and check `tailscale serve status`. This forwards raw TCP to Caddy. Keep public Funnel disabled.
4. On the second Mac generate a dedicated passphrase-protected key with `ssh-keygen -t ed25519 -f ~/.ssh/homelab_ed25519` if that path is unused. Transfer only the .pub file to the Intel Mac. From there run `multipass transfer ~/Downloads/homelab_ed25519.pub lab-core:/home/ubuntu/homelab_ed25519.pub`. Inside core append the key using `mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat ~/homelab_ed25519.pub >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`. Preserve the Multipass key.
5. Set the second Mac SSH alias homelab to the core Tailscale IPv4 address with User ubuntu and IdentityFile ~/.ssh/homelab_ed25519. Compare the SSH fingerprint with `sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` through Multipass before accepting it. Test `ssh homelab hostname`.
6. Map the same three .home.arpa names on the second Mac to the Tailscale address. Transfer only the verified public CA certificate. Repeat browser and direct-port checks. For private access only, use [Serve](https://tailscale.com/docs/reference/tailscale-cli/serve).

## Recovery

From macOS, with the disposable stack removed, take a snapshot before deploying the portal.

```bash
multipass stop lab-security &&
multipass snapshot lab-security --name security-baseline
multipass start lab-security
multipass list --snapshots
```

For the original sequence, monitoring-baseline followed metrics, pre-hardening preceded firewall changes, hardened-baseline followed the core reboot test and egress-configured preceded security-baseline. The consolidated installers skip intermediate states. A snapshot lives on the same disk. Restore only after preserving newer work. See [Multipass snapshot documentation](https://canonical.com/multipass/docs/latest/reference/command-line-interface/snapshot/).

- If the core timer expires, verify the segmentation table is absent. From the original Mac shell in core, schedule another timed deletion under a fresh unit name, then run `sudo systemctl restart homelab-segmentation`. Repeat the checks and stop the new timer before enabling the service. Never reload an existing table by appending the same rules repeatedly.
- If Portainer changes its certificate, re-extract the public certificate from the trusted local container using the final commands of core/scripts/setup. Recreate Caddy so the mount is current. Never turn off upstream certificate verification.
- If an address changes, refresh per-stack .env files, the Mac hosts entries and relevant firewall inputs before recreating services. For DNS or NTP changes, regenerate and validate the rules before reboot.
- If the portal is missing after reboot, its restart policy is deliberate. Verify lab-mode and run `sudo docker compose up -d` from the portal directory.
- For cleanup, run `sudo docker compose down` from the relevant stack folder. Leave named volumes intact. Remove lab hosts entries and trust settings when retiring the lab.

### Optional encrypted backup

Review [the script](host/homelab-backup.sh) before running on the second Mac. It expects the homelab SSH alias, passwordless sudo on core, age on the Mac and the original eight Docker volume names. Check `sudo docker volume ls` first. The script installs a root service on core. It stops seven containers briefly during backup, archives sensitive data and encrypts it to your age recipient. Store an independent protected copy of the recovery key before any scheduled run.

```bash
bash host/homelab-backup.sh setup
bash host/homelab-backup.sh backup
bash host/homelab-backup.sh status
```

The backup action fetches and verifies an archive and compares the Caddyfile. This is not a full restore test. Rehearse recovery in a separate VM. Review retention before using the optional daily action. Daily archives remain on the VM until fetched. Use fetch to copy the latest archive and disable to stop scheduling. Research data and host settings require separate backup.

## Reading the dashboards

| Import | Data source | What to check |
|---|---|---|
| [Homelab](dashboards/Homelab.json) | Prometheus | VM CPU, memory, root disk and traffic. Summing virtual interfaces may count a packet more than once. |
| [Docker containers](dashboards/Docker-Container-Monitoring.json) | Prometheus | Named cAdvisor series instead of a single root cgroup. |
| [Central logging](dashboards/Security-Centralized-Logging.json) | Loki | Selected Docker streams tagged with job docker. |
| [HTTP traffic](dashboards/Security-HTTP-Traffic.json) | Loki | Caddy access events after opening a dashboard. |
| [Security Operations](security-operations.json) | Loki | One URL event and a separate response event per successful synthetic visit. |

The original request was a controlled test. A URL record alone cannot establish malicious intent. For a manual import without generating traffic, on the Mac collect the desired batch and inspect it before pushing. Import a given batch once.

```bash
multipass exec lab-security -- bash -c 'sudo docker logs --timestamps --tail 100 http-honeypot 2>&1' > local/batch.log
multipass transfer local/batch.log lab-core:/home/ubuntu/homelab/security/telemetry/batch.log
multipass exec lab-core -- bash -c 'cd ~/homelab/security/telemetry && python3 ingest.py batch.log'
```

After reviewing the preview, repeat only the last command with `--push` after batch.log. Unknown formats are skipped. This parser expects the IPv4-mapped BusyBox syntax in sample.log. The dashboard uses event time, so adjust its range when replaying older records. Loki can reject old events.
