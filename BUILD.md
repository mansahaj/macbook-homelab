# How I turned my old MacBook into a cybersecurity lab

*Mansahaj Singh Popli · December 2026*

My first question was whether I needed to buy a hard drive. I had an old Intel MacBook Pro, a few ideas for security experiments and very little interest in spending money before I knew what the laptop could handle.

A week later, I had two Ubuntu servers on it. I could manage containers from a second Mac, see a service go down, and trace a request to a fictional company's equipment inventory. Getting there involved a few reassuring green status lights that turned out to mean much less than I thought.

This is my build log. I've included the checks I used along the way, including the ones that failed. **Mac** means the Intel host. **Core** and **Security** are separate Ubuntu shells. The configuration excerpts are shortened and addresses are replaced with variables. They document this build rather than installing it unattended.

## 01 / What would fit on the Mac?

**Mac · hardware inventory**

```sh
system_profiler SPHardwareDataType | grep -E 'Model Identifier|Processor Name|Total Number of Cores|Memory'
sw_vers
df -h /
```

I had a MacBookPro15,1 running macOS 15.3.2, a six-core 2.2 GHz Core i7 and 16 GB of RAM. The internal SSD had 213 GiB available. That answered the hard drive question. I could get started with the disk I had.

I wanted to learn what happens when a Linux machine boots, how its network interfaces work and which services come back after a reboot. Multipass let me keep macOS and create an Ubuntu machine I could stop, resize and snapshot. Docker would run inside Ubuntu. That distinction mattered later when I started writing firewall rules.

| Machine | Virtual CPUs | RAM | Disk allocation |
|---|---:|---:|---:|
| lab-core | 2 | 4 GB | 50 GB |
| lab-security, initially | 2 | 3 GB | 30 GB |
| lab-security, after resizing | 4 | 6 GB | 60 GB |

The last two rows describe the same VM. I started with just the first row. At the final allocation, the two guests share six virtual CPUs and have 10 GB of configured memory between them. Both depend on one physical laptop. If it goes to sleep, the monitor goes to sleep with the thing it's monitoring.

```mermaid
flowchart TD
  M[Second MacBook] -->|Tailscale and SSH| A[Administration]
  M -->|Tailscale Serve| C[Caddy]
  subgraph CORE["lab-core · management"]
    A --> D[Docker Engine]
    C --> G[Grafana]
    C --> K[Uptime Kuma]
    C --> P[Portainer]
    P --> D
    N[Node Exporter and cAdvisor] -->|Metrics| T[Prometheus]
    T --> G
    L[Loki] --> G
    Y[Alloy] -->|Selected application logs| L
    I[Python parser] --> L
  end
  subgraph SEC["lab-security · research-net"]
    B[Temporary test client] -->|HTTP| H[Northstar portal]
    H --> R[Docker logs]
  end
  R -->|Manual export| X[Intel Mac host]
  X -->|Multipass transfer| I
```


## 02 / My first Linux server

**Mac · create the management VM**

```sh
multipass launch 24.04 --name lab-core --cpus 2 --memory 4G --disk 50G
multipass list
multipass info lab-core
multipass shell lab-core
```

Ubuntu 24.04 LTS came up using about 413 MiB of memory and 1.9 GiB of disk. I wrote down the address on `eth0`. Later, `multipass list` showed several more addresses as Docker added bridges and Tailscale added its own interface. Picking an address at random from that list would have made debugging miserable.

**Core · establish a baseline**

```sh
hostname
ip -br addr
ip route
free -h
df -h /
systemctl --failed --no-pager
```

I learned to glance at the prompt before pasting anything. I once tried `multipass restart lab-core` from inside lab-core. Ubuntu answered `multipass: command not found`. Another time I used the Mac version of `nc` with its `-G` timeout flag inside Ubuntu. The Linux version wanted `-w`. Neither error had anything to do with the firewall I was testing.

## 03 / From hello-world to a stack

**Core · Docker setup and smoke test**

```sh
sudo apt update
sudo apt install docker.io docker-compose-v2
sudo systemctl enable --now docker
sudo docker --version
sudo docker compose version
sudo docker run --rm hello-world
mkdir -p ~/homelab/{infrastructure,monitoring,security,ai,backups,scripts}
```

I was running Docker Engine 29.1.3 and Compose 2.40.3. The first run of `hello-world` pulled an amd64 image, started a container and printed its message. The container exited. The next question was how to run something that should still be there tomorrow.

A Compose file describes the services, networks and storage in one project. Portainer calls a group of services deployed together a stack. I kept separate Compose projects for management, metrics, logging and the reverse proxy so I could change one without recreating the others.

**Core · Portainer Compose excerpt**. Throughout this guide, set `CORE_IP` in each shell to Core’s private IPv4 address from Multipass. For Compose under sudo I use a local `.env` file in the project directory because sudo can discard shell variables.

```yaml
services:
  portainer:
    image: portainer/portainer-ce:lts
    container_name: portainer
    restart: unless-stopped
    ports:
      - "${CORE_IP:?set CORE_IP}:9443:9443"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - portainer_data:/data
volumes:
  portainer_data:
```

Portainer gave me a browser interface for Docker. The named volume kept its settings outside the container. The socket mount let it manage the Docker daemon. That's a lot of authority to give a web application, so I kept it on the management VM and later restricted how I could reach it.

**Core · from each Compose project directory**

```sh
sudo docker compose config -q && sudo docker compose up -d
sudo docker compose ps
sudo docker volume ls
```

I used bind mounts for files I wanted to edit, like the Prometheus configuration. I used named volumes for data the applications maintained, like Grafana's database. That distinction came up again when I started planning backups.

## 04 / The 40 seconds I spent waiting for a red light

My second container was Uptime Kuma. I pointed a monitor at Portainer, waited for a successful check, then deliberately stopped Portainer. I wanted to know whether the dashboard would notice and whether I could still manage Docker without the web interface.

**Core · controlled outage**

```sh
date -u
sudo docker stop portainer
# After observing the failed check in Kuma
sudo docker start portainer
sudo docker ps
```

The shell printed 07:13:53 UTC. Kuma displayed local time, so I had to put both clocks in the same time zone before subtracting them.

| Event | Local time |
|---|---|
| Issued the stop command | 23:13:53 |
| Kuma recorded the failed check | 23:14:33 |
| Kuma recorded recovery | 23:15:03 |

![Uptime Kuma event history for Portainer](kuma.png)

It took roughly **40 seconds to detect the outage** in that run. The two Kuma events are 30 seconds apart. Those numbers answer different questions. I didn't record the exact time I started the container again, so I can't infer how long recovery took.

Kuma stayed up because Docker was still running both services independently. A TCP check tells me that something accepts connections on a port. For Grafana, I also checked `/api/health` so I could see what the application said about its database.

## 05 / Building the first Grafana dashboard

Kuma could tell me that a service was reachable. I wanted to know what the machine was doing in the minutes before a failure. I installed Node Exporter as a systemd service in Ubuntu. It reports the VM's CPU, memory, disk and network activity. It can't see the entire Mac.

I used a systemd drop-in to bind the exporter to loopback. The empty first `ExecStart` resets the command inherited from the packaged unit before I supply its replacement.

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/prometheus-node-exporter --web.listen-address=127.0.0.1:9100
```

Prometheus collects those readings. Grafana queries Prometheus and draws the panels. I ran those two containers with host networking on Core, so `127.0.0.1` referred to Ubuntu's network namespace. In a normal bridge container the same address would refer to the container itself. That one detail explains why a URL can work in a terminal and fail in a Grafana data source.

**Core · final Prometheus scrape configuration**, including the container collector I added next.

```yaml
global:
  scrape_interval: 15s
scrape_configs:
  - job_name: lab-core
    static_configs:
      - targets: ["127.0.0.1:9100"]
  - job_name: cadvisor
    static_configs:
      - targets: ["127.0.0.1:8080"]
  - job_name: prometheus
    static_configs:
      - targets: ["127.0.0.1:9090"]
```

I mounted the file into Prometheus, kept its time series in a volume and passed Grafana its initial admin password through a local secret file. I checked the mounted configuration before asking Prometheus to reread it.

```sh
sudo docker exec prometheus promtool check config /etc/prometheus/prometheus.yml &&
  sudo docker kill --signal=SIGHUP prometheus
curl -fsS http://127.0.0.1:9090/-/ready
curl -fsS http://127.0.0.1:9090/api/v1/targets | python3 -m json.tool
```

The word `kill` looked alarming. Here it sends the reload signal, SIGHUP. I initially saw only two results for `up`. When I checked the targets again, all three jobs reported healthy. A successful configuration check only tells me the file parses. I still have to wait for a scrape.

![Grafana VM dashboard with CPU and network graphs, memory, disk, uptime and monitoring health](grafana.png)

**Grafana · CPU utilization in PromQL**

```promql
100 * (1 - avg(rate(node_cpu_seconds_total{job="lab-core",mode="idle"}[2m])))
```

The exporter counts seconds each virtual CPU spends idle. I take the rate over two minutes, average across CPUs and subtract the idle fraction from one. Multiplying by 100 gives the busy percentage. The two-minute window smooths short bursts even though Prometheus samples every 15 seconds.

## 06 / A healthy container with the wrong answer

I added cAdvisor to break resource use down by container. Docker reported it healthy. Its metrics endpoint responded. The memory output looked like this.

```text
container_memory_working_set_bytes{id="/"} 1.515241472e+09
```

The slash was the clue. I was looking at the root control group. If I wanted to know whether Grafana or Prometheus was using more memory, that one number was useless.

**Core · inspect the collector directly**

```sh
sudo docker logs cadvisor --tail 30
curl -fsS http://127.0.0.1:8080/metrics | grep "^container_memory_working_set_bytes"
sudo docker stats --no-stream
```

I checked the startup logs and the collector's mounts. On my installation, cAdvisor needed access to the containerd socket at `/run/containerd/containerd.sock`. After fixing the mount I checked the number of named series in Prometheus.

```promql
count(container_memory_working_set_bytes{job="cadvisor",name!=""})
```

I got **five**. That matched the five running containers at that stage. By the end Core ran eight. I checked the labels against `docker stats --no-stream` rather than treating five as a permanent target.

A runtime socket is a sensitive interface. I kept the collector with the management services. The research containers have no Docker or containerd socket mounts.

## 07 / Putting logs next to the graphs

A graph told me when to look. I still had to open a terminal and check each container's logs to find out what happened. I added Grafana Alloy to collect selected Docker logs and Loki to store them. The two shared a Compose network. Alloy could use the service name `loki` on that network. Grafana, on the host network, reached the same API on loopback.

| Signal | Collector | Storage | Query in Grafana |
|---|---|---|---|
| VM metrics | Node Exporter | Prometheus | PromQL |
| Container metrics | cAdvisor | Prometheus | PromQL |
| Selected Docker logs | Alloy | Loki | LogQL |
| Decoy logs | Manual export and Python | Loki | LogQL |

**Core · Alloy selection rule**. Docker discovery returns names with a leading slash. I filtered those names before turning them into a searchable `container` label.

```text
rule {
  source_labels = ["__meta_docker_container_name"]
  regex = "/(grafana|prometheus|cadvisor|uptime-kuma|caddy)"
  action = "keep"
}
rule {
  source_labels = ["__meta_docker_container_name"]
  regex = "/(.*)"
  target_label = "container"
}
```

The first time I asked Loki whether it was ready I got HTTP 503. The body said the ingester was waiting for 15 seconds after becoming ready. Using `curl -i` let me read that explanation. I saw a similar delay after a VM reboot, so I checked again before changing anything.

```sh
curl -i http://127.0.0.1:3100/ready
sudo docker logs alloy --tail 20
curl -fsS http://127.0.0.1:3100/loki/api/v1/label/container/values
```

Once I added the web proxy, Loki returned five container names. That made sense even with eight containers running. The list represented the streams I'd selected. In Grafana Explore I could narrow the time range around a spike and use `{job="docker",container="grafana"} |= "error"` to look for matching lines.

## 08 / Three names and two TLS connections

I was getting tired of remembering port numbers. I mapped three private names in the Mac's hosts file and put Caddy on TCP 443. The browser sent a hostname, and Caddy selected a backend. I enabled access logging so those requests appeared in Loki.

| Browser address | Caddy upstream | Purpose |
|---|---|---|
| grafana.home.arpa | HTTP 3000 | Dashboards |
| uptime.home.arpa | HTTP 3001 | Availability |
| portainer.home.arpa | HTTPS 9443 | Container management |

Caddy's internal certificate authority issued certificates for the browser-facing names. I copied only its public root certificate to my Macs. I kept the signing key in Caddy's data volume. The trust Caddy installed inside its own container didn't automatically extend to either browser.

Portainer made this more interesting. It already served HTTPS. Its certificate listed `localhost` and `0.0.0.0`, while Caddy connected to a private address. My first curl test failed with an issuer error. I didn't have enough evidence to blame that error on the hostname alone.

I exported Portainer's certificate from its own network namespace and checked it with OpenSSL. Then I tried the upstream settings in a temporary Caddy container published only on loopback. The response to `/api/status` was HTTP 200.

**Caddyfile · Portainer route**, with the private address parameterized. The certificate file must be mounted in Caddy and the variable supplied to its container.

```text
portainer.home.arpa {
    tls internal
    reverse_proxy https://{$CORE_IP}:9443 {
        transport http {
            tls_server_name localhost
            tls_trust_pool file /etc/caddy/portainer.crt
        }
    }
    log
}
```

The browser verifies `portainer.home.arpa`. Caddy verifies `localhost` against the certificate I supplied on the second connection. If Portainer replaces that certificate, I need to verify and update the trusted copy.

**Core · test a route before relying on DNS**

```sh
curl --cacert ./homelab-root.crt \
  --resolve "grafana.home.arpa:443:$CORE_IP" \
  https://grafana.home.arpa/api/health
```

Grafana reported its database was OK. Kuma returned a redirect to `/dashboard`. I then opened all three names in a browser. That was when I noticed I could still go straight to the old ports.

## 09 / Closing the routes around Caddy

I could type the original Grafana address into a browser and skip Caddy's TLS and access log. Portainer still had its own TLS, but direct requests skipped the proxy just as easily.

**Core · trace which process owns each listener**

```sh
sudo ss -lntup
sudo docker network ls
sudo nft list tables
sudo ufw status verbose
```

UFW was inactive. Docker already had NAT and filter tables. Grafana was a host listener, while Kuma and Portainer used Docker port publishing. I wanted one check that would see the original destination port in both cases.

I created my own nftables table. The prerouting chain runs at priority −110, before destination NAT at −100. The local-destination check limits the rule to traffic addressed to this machine. I added the Tailscale interface later. Here's the shape of the final rule, with three separate counters combined for readability.

```text
table inet homelab {
    chain protect_backends {
        type filter hook prerouting priority -110;
        policy accept;
        iifname { "eth0", "tailscale0" } fib daddr type local tcp dport { 3000, 3001, 9443 } counter drop
    }
}
```

I saved the existing rules, checked the new file with `nft -c` and scheduled a five-minute rollback with `systemd-run`. The timer deleted only my new table. I kept the existing shell open and tested from another terminal on the Mac. Running the same check inside Core would miss the incoming interface I was trying to filter.

**Mac · expected results on my management path**

| Service | TCP port | Before | After |
|---|---:|---|---|
| SSH | 22 | Open | Open |
| Caddy | 443 | Open | Open |
| Grafana | 3000 | Open | Timeout |
| Uptime Kuma | 3001 | Open | Timeout |
| Portainer | 9443 | Open | Timeout |

**Mac · repeat before and after the change**

```sh
for port in 22 443 3000 3001 9443; do
  nc -G 3 -zv "$CORE_IP" "$port"
done
```

The drop counters increased on all three rules. I could still open the HTTPS sites. I cancelled the timer, installed the file under `/etc/homelab` and used a systemd oneshot service to validate and load it at boot. After reboot I repeated the checks. The service showed `active (exited)` because the command had finished and the kernel was enforcing the rules.

## 10 / Reaching the lab from a second Mac

The hosts file on the Intel Mac pointed to the VM's local address. My second Mac needed another route. I joined Core to my private Tailscale network with incoming connections initially blocked and left the VM's DNS settings alone.

```sh
sudo tailscale up --shields-up --accept-dns=false
tailscale status
tailscale ip -4
ip -br addr
```

Tailscale picked up the hostname `lab-core`. After adding the second Mac, I extended the backend firewall rules to `tailscale0` and allowed incoming tailnet traffic. My first connection to SSH succeeded. HTTPS got an immediate connection refused. The three blocked ports timed out.

Those were useful differences. I had a working path to the VM, but Caddy was bound to the local VM address. Tailscale Serve forwarded TCP 443 to Caddy. I pointed the private hostnames on the second Mac to Core's Tailscale address and trusted the same public root certificate there. I used an Ed25519 key for SSH. Only the public key went to the VM.

I could now manage the lab through a private WireGuard-based network. The next job was to make sure a **different** machine on my own laptop couldn't do the same thing.

## 11 / A second VM is still a neighbour

**Mac · create the research VM**

```sh
multipass launch 24.04 --name lab-security --cpus 2 --memory 3G --disk 30G
multipass shell lab-security
```

After updating Ubuntu and restarting, I verified the new kernel with `uname -r`. I checked the routes, DNS resolvers, time service and listening sockets before installing any workloads.

**Security · inspect the path to Core**

```sh
ip -br addr
ip route
ip -6 route
ip route get "$CORE_IP"
resolvectl dns eth0
timedatectl timesync-status
sudo ss -lntup
```

The route to Core went directly through `eth0`. SSH and HTTPS both answered. The VMs had different kernels and shared a subnet. I'd separated the operating systems and left the management endpoints reachable.

I added a second table on Core. It runs at priority −115. On `eth0` I exempted the IPv4 source I had verified for the Mac's Multipass connection, then dropped other incoming connections to local TCP 22, TCP 443 and UDP 443. The earlier backend rules still applied. I didn't apply this management exception to the whole subnet.

My first rollback timer actually fired while I was working. The table disappeared, so I checked `journalctl -u segmentation-rollback.service`. It showed a successful delete. I reapplied the rules with a new timer, verified access from the Mac and checked the counters before cancelling it.

After reboot, all four TCP checks from Security to Core timed out across ports 22 and 443 over IPv4 and IPv6. Those results cover the management ports I tested. Other traffic needs its own policy.

## 12 / Restricting outbound traffic without breaking the VM

I wanted Security to start in a restricted mode and still be able to install updates during maintenance. Before changing anything I checked which DNS and time servers Ubuntu actually used. My first normal HTTPS request to example.com returned HTTP 200.

I wrote a Bash command called `lab-mode` to manage a dedicated `inet lab_egress` table. Its two chains cover different paths.

| Chain | What reaches it | Experiment policy |
|---|---|---|
| output | Locally generated traffic | Drop by default with limited exceptions |
| forward | Routed traffic, including traffic leaving Docker bridges | Drop and count |

**Security · the two operating modes**

```sh
# With research workloads stopped, for updates only
sudo lab-mode maintenance
# Restore restrictions before launching any workload
sudo lab-mode experiment
sudo lab-mode status
```

The output exceptions covered loopback, established reply traffic, DHCP, DNS to the configured resolvers, NTP to the selected time server and essential IPv6 discovery. Allowing reply traffic kept my SSH session usable. A pinned NTP address can change, so I checked for a fresh synchronization after restarting the time service.

**Security · verify the active mode**

```sh
sudo lab-mode status
resolvectl query --cache=no example.com
curl -I --max-time 5 https://example.com
timedatectl timesync-status
sudo nft list chain inet lab_egress forward
sudo systemctl show docker -p Requires -p After --no-pager
```

In experiment mode DNS answered in about 10 ms and HTTPS timed out after five seconds. The output drop counter rose. In maintenance mode the same URL returned 200 again. Maintenance removes the table, so I stop research workloads before using it. DNS and time traffic still leave the VM during experiments. I wouldn't describe the machine as air-gapped.

I enabled `lab-egress.service` at boot. A Docker systemd drop-in set both `Requires=lab-egress.service` and `After=lab-egress.service`. One creates the dependency, the other sets startup order. The dependency can't detect someone removing a live table later. That's why I check the actual rules before a run.

## 13 / Testing the container boundary

I still needed a small web server and a client. I pulled BusyBox 1.37 on Core, saved the image as a tar archive, transferred it through the Mac with Multipass and loaded it on Security. That let me leave the outbound restrictions in place.

**Mac · move the image between VMs**

```sh
multipass exec lab-core -- sudo docker pull busybox:1.37
multipass exec lab-core -- sudo docker save -o /home/ubuntu/busybox-lab.tar busybox:1.37
multipass exec lab-core -- sudo chown ubuntu:ubuntu /home/ubuntu/busybox-lab.tar
multipass transfer lab-core:/home/ubuntu/busybox-lab.tar ./busybox-lab.tar
multipass transfer ./busybox-lab.tar lab-security:/home/ubuntu/busybox-lab.tar
multipass exec lab-security -- sudo docker load -i /home/ubuntu/busybox-lab.tar
```

**Security · create the research bridge once**

```sh
sudo docker network create --driver bridge --internal \
  --opt com.docker.network.bridge.gateway_mode_ipv4=isolated \
  --opt com.docker.network.bridge.name=br-research \
  --subnet 172.30.0.0/24 research-net
sudo docker network inspect research-net
```

I used a private subnet that didn't overlap my other routes. The bridge showed `DOWN` before I attached any containers. Inside a container I saw only the local subnet route, with no default gateway. I tested three network configurations separately.

| Test | Observation | What I could conclude |
|---|---|---|
| No network | BusyBox printed a message | The offline image ran |
| Default Docker bridge | Five packets hit the forward drop rule | The host filtered forwarded traffic |
| research-net | A client fetched a page from test-server by name | Internal DNS and HTTP worked on that bridge |

A timeout alone would have been weak evidence. The default-bridge test used a documentation address with no expectation of a real reply. The increase from zero to five in the firewall counter was the useful observation.

I also tried writing to the test client's root filesystem. It failed with `Read-only file system`. A write to its temporary `/tmp` mount worked. The process ran as UID 65534 with zero effective capabilities, `NoNewPrivs: 1` and `Seccomp: 2`. I checked the runtime state because it's possible to put the right lines in a Compose file and still have yesterday's container running.

## 14 / The company with no employees

I made up a company called Northstar Operations. Its document centre had an employee handbook, an IT policy and an inventory listing a printer that needed maintenance. The files were deliberately synthetic. I wanted a known request with a known answer before trying anything more complex.

**Security · the decoy's Compose file**

```yaml
services:
  http-honeypot:
    image: busybox:1.37
    container_name: http-honeypot
    pull_policy: never
    user: "65534:65534"
    read_only: true
    restart: "no"
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    mem_limit: 64m
    cpus: 0.25
    pids_limit: 32
    volumes:
      - ./www:/www:ro
    command: ["httpd", "-f", "-vv", "-p", "8080", "-h", "/www"]
    networks: [research-net]
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
networks:
  research-net:
    external: true
```

The word `external` means Compose expects an existing network. The Docker network itself is internal. There's no `ports` entry. BusyBox listens on 8080 inside the bridge. The content lives under `www/index.html` and `www/documents/`. The server reads those files without being able to modify them.

**Security · from the decoy directory with the sample files in place**

```sh
sudo docker compose config -q && sudo docker compose up -d
sudo docker port http-honeypot
sudo docker exec http-honeypot ip route
sudo docker run --rm --network research-net --cap-drop ALL \
  --security-opt no-new-privileges:true --read-only --user 65534:65534 \
  --memory 32m --cpus 0.25 --pids-limit 16 busybox:1.37 \
  wget -T 5 -qO- http://http-honeypot:8080/documents/inventory.txt
sudo docker logs --timestamps http-honeypot
```

Docker printed no published ports. The disposable client still read the inventory. The server used about 3.4 MiB of its 64 MiB limit in that snapshot. That was one small request, so I still don't know how it will behave under sustained load.

## 15 / How one request became two lines

BusyBox wrote a line for the requested URL and another for the response. Here is the same pair with a documentation address substituted for the source.

```text
2026-12-25T09:42:28.319689931Z [::ffff:192.0.2.10]:56226: url:/documents/inventory.txt
2026-12-25T09:42:28.319720473Z [::ffff:192.0.2.10]:56226: response:200
```

I didn't open a new connection from Security to the management VM. I exported the timestamped logs, copied the batch through macOS and imported it on Core. My Python parser kept the event timestamp, source address, port, event type and value. The importer sent JSON records to Loki.

**From a checkout of the public repository** you can reproduce the parsing step locally. The [small Python example](https://github.com/mansahaj/macbook-homelab/blob/main/requests.py) uses [two sample lines](https://github.com/mansahaj/macbook-homelab/blob/main/sample.log). It prints JSON and a count without contacting a server.

```sh
python3 requests.py < sample.log
```

The result is two records and `Requests: 1`. The same distinction matters in the [Security Operations dashboard](https://github.com/mansahaj/macbook-homelab/blob/main/security-operations.json). I used this LogQL expression for its request count.

```text
sum(count_over_time(
  {job="honeypot",host="lab-security",service="http-honeypot"}
  | json | __error__="" | event_type="url" [$__range]
))
```

The labels select the service. The JSON stage exposes the fields. I discard parse errors and count URL events across the selected time range. Response records feed a separate status breakdown. A source address can be reused by multiple containers, so I wouldn't treat the number of addresses as a count of people or agents.

## 16 / What survived a reboot?

I took snapshots at points where I had a working configuration to return to. Core has `monitoring-baseline`, `pre-hardening` and `hardened-baseline`. Security has `egress-configured` and `security-baseline`. I resized Security before taking that last baseline. The guest reported four CPUs, 5.8 GiB of usable RAM and about 55 GiB of available disk.

**Mac · how I took the final research snapshot**. I stopped the VM first, which disconnects its shell. Snapshot names must be unique on that instance.

```sh
multipass stop lab-security &&
  multipass snapshot lab-security --name security-baseline &&
  multipass start lab-security
```

**Mac · checks after restarting the two VMs**

```sh
multipass list --snapshots
multipass exec lab-core -- sudo docker ps -a
multipass exec lab-core -- sudo nft list table inet segmentation
multipass exec lab-core -- curl -fsS http://127.0.0.1:9090/-/ready
multipass exec lab-core -- curl -i http://127.0.0.1:3100/ready
multipass exec lab-security -- sudo lab-mode status
multipass exec lab-security -- sudo docker network ls
multipass exec lab-security -- systemctl --failed --no-pager
```

Once, after a restart, Prometheus was missing from `docker ps`. The `-a` option showed it had exited with code zero. Its logs showed a clean shutdown. I started it again and checked all three targets. I never established why it stayed stopped that time. A later reboot brought all eight management containers back. The decoy deliberately uses `restart: "no"` so it stays off until I start a run.

I counted eight named Docker volumes. Caddy has two. Portainer, Kuma, Prometheus, Grafana, Alloy and Loki each have one. The Compose files alone wouldn't recover the dashboards, history or private certificate authority. All five snapshots live on the same SSD. Encrypted off-device backups and a restore test are still on my list, along with email alerts.

## 17 / What I can measure now

I started by wondering how much storage I'd need. The harder question turned out to be what a number on a dashboard actually counted. A healthy collector gave me one VM-wide number. One document request gave me two records. And the first time I measured an outage I had to reconcile two clocks.

I can now follow a known request through the lab. The transfer is manual. If I import a batch twice, I can count it twice. Before measuring detection latency, I need duplicate handling and a second timestamp for when an event becomes visible to the observer.

For the next experiment I want to compare an AI agent working through ordinary documents with the same task in a collection that includes a decoy. I'll keep the document count fixed. Otherwise, a slower run might just mean I gave it more reading.

### Technical references

[Multipass](https://documentation.ubuntu.com/multipass/) · [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/) · [Docker daemon access](https://docs.docker.com/engine/security/) · [Caddy upstream TLS](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) · [Prometheus queries](https://prometheus.io/docs/prometheus/latest/querying/basics/) · [LogQL](https://grafana.com/docs/loki/latest/query/)

