# How I turned my old MacBook into a cybersecurity lab

*Mansahaj Singh Popli · December 2026*

The first visitor to Northstar Operations opened the equipment inventory, read about a printer that needed maintenance, and disappeared. The visitor was a disposable Docker container. I made up the printer.

I wanted to see if I could follow a single request from an isolated web server to a dashboard on a separate virtual machine. The catch was that the research machine couldn't have direct access to my management dashboards. I already had a six-core Intel MacBook Pro with 16 GB of RAM and a 500 GB SSD. I spent $0 on new hardware.

## Two Ubuntu machines on one Mac

I kept macOS and used Multipass to create two Ubuntu 24.04 VMs. I gave the management VM two virtual CPUs, 4 GB of RAM and 50 GB of disk. The research VM started with 2 CPUs and 3 GB of RAM. I eventually raised it to 4 CPUs, 6 GB and a 60 GB disk to leave room for additional workloads.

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

Both VMs share a physical host. If that Mac goes to sleep, I lose the research service and its monitoring together. The second VM gives me a separate Linux kernel and a place I can rebuild. It doesn't give me redundancy.

## The 40 seconds I spent waiting for a red light

I used Docker Compose to run Portainer, a browser interface for managing containers. I set up Uptime Kuma to check whether Portainer was reachable. Then I stopped Portainer and watched the clock. Roughly 40 seconds passed between issuing the stop command and Kuma reporting the outage.

Kuma kept running because Docker handles the running containers. Portainer is one of those containers. Losing its interface left Docker running underneath it.

I also learned to be precise about what the monitor checks. A successful TCP connection tells me the port accepted a connection. It tells me very little about whether I can log in. For Grafana, I added an HTTP check against the application's health endpoint.

## A healthy collector that couldn't see the containers

Node Exporter reports VM-level metrics. I added cAdvisor because I wanted to see how much memory each container used. Docker marked cAdvisor healthy, but the memory query returned just one series for the root control group.

The startup logs showed a missing containerd socket. My Docker installation used the containerd storage backend. After correcting the mount, I checked the exported series again. This time I could see all five named containers running at that point. I then checked that Prometheus could retrieve them too.

That fix has a cost. The collector has access to powerful runtime sockets. I keep it on the management VM, away from the research containers.

Prometheus collects metrics every 15 seconds. I use PromQL in Grafana for those measurements. For application logs, Alloy reads an explicit list of containers and sends their logs to Loki. I use LogQL to investigate an event in the same time window as a resource spike.

## Closing the side entrances

I configured Caddy to serve Grafana, Uptime Kuma and Portainer over HTTPS with a private certificate authority. Then I typed each original port into my browser. All three applications still answered directly, bypassing the proxy and its access logs.

I used nftables to filter incoming connections before Docker rewrote their destinations. From the Mac, SSH and HTTPS stayed reachable while all three direct backend connections timed out. The packet counters increased on the corresponding drop rules. I used a timed rollback while testing so a mistake wouldn't leave me locked out.

For remote access, I connected my second MacBook over Tailscale, which uses WireGuard. I set up SSH with an Ed25519 key and used Tailscale Serve to forward encrypted TCP traffic to Caddy. The private dashboard names resolve to different addresses on the two laptops.

## A research environment I can switch off

I checked whether the research VM could connect to SSH and HTTPS on the management VM. Both initially worked. I restricted those paths on the management side, then repeated the checks over IPv4 and IPv6 after a reboot. All four attempts timed out.

On the research VM I wrote a Bash command called `lab-mode`. In experiment mode, nftables drops forwarded traffic and denies outbound connections by default, with narrow exceptions for services including DNS and time synchronization. In maintenance mode I can install updates. I keep experimental workloads stopped during maintenance because that mode removes the outbound restrictions.

I used systemd to load experiment mode on boot and made Docker startup depend on the firewall service. A separate internal Docker bridge has no default gateway. I tested those layers separately. A disposable container on Docker’s default bridge generated five drops in the forwarding chain. A container on the research network had only a local subnet route. Two containers on that network could still communicate by name.

## Northstar Operations

The company has an employee handbook, an equipment inventory and an IT policy. All three documents are synthetic. I used BusyBox httpd to serve them inside the research network. Docker Compose sets a read-only filesystem, a non-root user, no published ports, a 64 MiB memory limit, a quarter of a CPU and a limit of 32 processes. I dropped all Linux capabilities and enabled no-new-privileges. My initial test container also reported seccomp filtering.

A controlled client requested the inventory. The server wrote two lines to Docker logs, one for the URL and another for the HTTP 200 response. I exported the logs through the Intel Mac and transferred them to the management VM. A Python script preserved the event timestamps, converted the records to JSON and submitted them to Loki.

The Security Operations dashboard counts URL events separately from response events. Otherwise, my first visitor would have appeared to make two requests.

## Where the build ends

I can trace a known request through this setup. The import is still manual, and importing the same batch again could duplicate records. Before I use these logs to measure detection latency, I want automated collection with duplicate handling and an independent timestamp for when each event becomes visible.

I also have five Multipass snapshots, all on the same SSD. Independent encrypted backups are still on my list.

The question I want to explore next is whether adding a decoy changes the way an AI agent completes a synthetic task. I’ll need a control with the same number of ordinary documents to tell whether any extra work came from the decoy or simply from having more things to read.
