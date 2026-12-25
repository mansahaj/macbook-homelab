#!/bin/bash
# Run on the second Mac with bash. Requires age, SSH alias homelab and
# passwordless sudo on the Ubuntu VM. No changes to SSH or firewall rules.
set -euo pipefail
umask 077
base="$HOME/HomelabBackups"
key="$HOME/.config/age/lab-core.key"
mkdir -p "$base"
action=${1:-help}
case "$action" in
  setup|backup|fetch|daily|disable|status) ;;
  *) echo 'Usage: bash homelab-backup.sh setup|backup|fetch|daily|disable|status'; exit 2;;
esac
ssh homelab 'test "$(hostname -s)" = lab-core && test "$(id -un)" = ubuntu && sudo -n true' || {
  echo 'Expected SSH alias homelab, ubuntu@lab-core and passwordless sudo. Check before continuing.' >&2
  exit 1
}
if [[ $action == status ]]; then
  ssh homelab 'sudo systemctl list-timers --all homelab-backup.timer; sudo journalctl -u homelab-backup -n 15 --no-pager; sudo du -sh /var/backups/lab-core'
  exit
fi
if [[ $action == disable ]]; then
  ssh homelab 'sudo systemctl disable --now homelab-backup.timer && sudo rm -f /etc/homelab/backup-retention'
  exit
fi
command -v age >/dev/null && command -v age-keygen >/dev/null || { echo 'Install age on this Mac with brew install age'; exit 1; }
if [[ $action == setup ]]; then
  mkdir -p "$(dirname "$key")"
  if [[ ! -e $key ]]; then
    if ssh homelab 'sudo test -f /etc/homelab/backup.recipient'; then
      echo 'Restore the existing Mac key first. Refusing to replace the configured recipient.'; exit 1
    fi
    age-keygen -o "$key"
  fi
  chmod 600 "$key"
  pub=$(age-keygen -y "$key")
  [[ $pub =~ ^age1[a-z0-9]+$ ]] || exit 1
  ssh homelab 'sudo -n bash -s' -- "$pub" <<'INSTALL'
set -euo pipefail
umask 077
cd /root
if [[ -e /etc/homelab/backup.recipient && $(cat /etc/homelab/backup.recipient) != "$1" ]]; then
  echo 'Backup recipient mismatch. Stopping.' >&2; exit 1
fi
command -v age >/dev/null || { apt-get update </dev/null && apt-get install -y age </dev/null; }
install -d -m 700 /var/backups/lab-core
printf '%s\n' "$1" > /etc/homelab/backup.recipient
cat > /usr/local/sbin/lab-core-backup <<'SERVER'
#!/bin/bash
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
dest=/var/backups/lab-core
cd /
exec 9>/run/lock/lab-core-backup.lock
flock -n 9 || { echo 'Another backup is running'; exit 1; }
recipient=/etc/homelab/backup.recipient
age -R "$recipient" </dev/null >/dev/null
vols=(caddy_caddy_config caddy_caddy_data logging_alloy_data logging_loki_data metrics_grafana_data metrics_prometheus_data portainer_portainer_data uptime-kuma_kuma_data)
apps=(caddy alloy grafana uptime-kuma portainer prometheus loki)
paths=(home/ubuntu/homelab/{infrastructure,monitoring,security,scripts}
       etc/homelab etc/systemd/system/homelab-{firewall,segmentation,backup}.service
       etc/systemd/system/homelab-backup.timer usr/local/sbin/lab-core-backup
       etc/default/prometheus-node-exporter etc/systemd/system/prometheus-node-exporter.service.d/local.conf)
for v in "${vols[@]}"; do
  p=$(docker volume inspect -f '{{.Mountpoint}}' "$v")
  [[ "$p" == "/var/lib/docker/volumes/$v/_data" && -d "$p" ]] || { echo "Unexpected volume path: $v"; exit 1; }
  paths+=("${p#/}")
done
for f in "${paths[@]}"; do [[ -e $f ]] || { echo "Missing $f"; exit 1; }; done
for c in "${apps[@]}"; do
  [[ $(docker inspect -f '{{.State.Status}}' "$c") == running ]] || { echo "$c is not running, skipping backup"; exit 1; }
done
size=$(du -skc "${paths[@]}" | tail -1 | cut -f1)
free=$(df -Pk "$dest" | awk 'NR==2 {print $4}')
(( free > size * 2 + 2097152 )) || { echo 'Low space. Copy backups off the VM and review retention.'; exit 1; }
stamp=$(date -u +%Y%m%dT%H%M%SZ)
final="$dest/lab-core-$stamp.tar.gz.age"
tmp=$(mktemp -d "$dest/.work.XXXXXXXX")
pending=()
resume() {
  local c bad=0
  for c in "${pending[@]}"; do
    if [[ $(docker inspect -f '{{.State.Running}}' "$c") != true ]]; then
      docker start "$c" || { echo "Restart failed: $c" >&2; bad=1; }
    fi
  done
  if (( bad == 0 )); then pending=(); fi
  return "$bad"
}
cleanup() {
  rc=$?
  trap - EXIT
  resume || rc=1
  rm -rf -- "$tmp"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
docker ps --format '{{.Names}} {{.Image}}' > "$tmp/images.txt"
for c in "${apps[@]}"; do
  pending=("$c" "${pending[@]}")
  docker stop -t 60 "$c"
  [[ $(docker inspect -f '{{.State.ExitCode}}' "$c") != 137 ]] || { echo "Forced shutdown of $c. Discarding run."; exit 1; }
done
tar --numeric-owner --xattrs --acls -czf - "${paths[@]}" -C "$tmp" images.txt |
  age -R "$recipient" -o "$tmp/archive.age"
resume
mv "$tmp/archive.age" "$final"
echo "Created $final"
# Only daily mode opts into deletion. Keep at least the newest seven successful
# archives and never remove one less than seven days old.
if [[ -f /etc/homelab/backup-retention ]]; then
  shopt -s nullglob
  files=("$dest"/lab-core-????????T??????Z.tar.gz.age)
  for ((i=0;i<${#files[@]}-7;i++)); do
    find "${files[i]}" -maxdepth 0 -type f -mmin +10080 -delete
  done
fi
SERVER
chmod 700 /usr/local/sbin/lab-core-backup
cat >/etc/systemd/system/homelab-backup.service <<'UNIT'
[Unit]
Description=Encrypted lab-core backup with planned dashboard downtime
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/lab-core-backup
TimeoutStartSec=infinity
UNIT
cat >/etc/systemd/system/homelab-backup.timer <<'UNIT'
[Unit]
Description=Daily lab-core backup at 03:30 Pacific
[Timer]
OnCalendar=*-*-* 03:30:00 America/Vancouver
Persistent=false
[Install]
WantedBy=timers.target
UNIT
chmod 644 /etc/systemd/system/homelab-backup.{service,timer}
systemctl daemon-reload
echo 'Installed. No timer enabled by setup.'
INSTALL
  echo "Keep a protected independent copy of $key. Losing it means losing access to these backups."
  exit
fi
[[ -f $key ]] || { echo "Missing $key"; exit 1; }
pub=$(age-keygen -y "$key")
[[ $(ssh homelab 'sudo cat /etc/homelab/backup.recipient') == "$pub" ]] || { echo 'Key mismatch'; exit 1; }
if [[ $action == daily ]]; then
  [[ -f $base/.verified && $(cat "$base/.verified") == "$pub" ]] || { echo 'Verify a backup before scheduling.'; exit 1; }
  ssh homelab 'sudo touch /etc/homelab/backup-retention && sudo systemctl enable --now homelab-backup.timer && systemctl list-timers homelab-backup.timer'
  exit
fi
if [[ $action == backup ]]; then
  echo 'Starting backup. Web services will be briefly unavailable. SSH stays up.'
  ssh homelab 'sudo systemctl start homelab-backup.service' || { echo 'Check status before retrying.'; exit 1; }
fi
name=$(ssh homelab "sudo find /var/backups/lab-core -maxdepth 1 -type f -name 'lab-core-*.tar.gz.age' -printf '%f\\n' | sort | tail -1")
[[ $name =~ ^lab-core-[0-9]{8}T[0-9]{6}Z\.tar\.gz\.age$ ]] || { echo 'No backup found'; exit 1; }
work=$(mktemp -d "$base/.check.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
ssh -T homelab "sudo -n cat /var/backups/lab-core/$name" > "$work/archive"
age -d -i "$key" "$work/archive" | tar -tzf - > "$work/list"
for v in caddy_caddy_config caddy_caddy_data logging_alloy_data logging_loki_data metrics_grafana_data metrics_prometheus_data portainer_portainer_data uptime-kuma_kuma_data; do
  grep -Fxq "var/lib/docker/volumes/$v/_data/" "$work/list" || { echo "Missing volume: $v"; exit 1; }
done
cfg=home/ubuntu/homelab/infrastructure/caddy/Caddyfile
age -d -i "$key" "$work/archive" | tar -xOzf - "$cfg" > "$work/restored"
test -s "$work/restored"
mv "$work/archive" "$base/$name"
echo "Verified $base/$name. Decrypted, listed eight volumes and extracted Caddyfile."
if ssh homelab "cat /$cfg" | cmp -s - "$work/restored"; then
  echo "$pub" > "$base/.verified"
  echo 'Restored Caddyfile matches the live file byte for byte.'
else
  rm -f "$base/.verified"
  echo 'Current Caddyfile differs or could not be read. Investigate before scheduling.'
fi
