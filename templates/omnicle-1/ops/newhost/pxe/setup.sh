#!/usr/bin/env bash
# The network installer of add-machine. Called by it, not by hand.
#   setup.sh render <run folder>   the files for this machine (values: PXE_* in the environment, set by add-machine)
#   setup.sh up <run folder>       render, fetch Debian's installer (checked against its SHA256SUMS), start both servers
#   setup.sh down <run folder>     stop them
# Files fetched once stay in PXE_CACHE. Needs on the controller: Docker, python3, curl, apt-get.
# setup.sh: prepares and runs the temporary PXE boot server for one new machine.
# Called by ops/newhost/add-machine during the install step.
# Without it, installing a new machine requires manual media and on-site setup.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
RUN=${2:?run folder}
PORT=${PXE_PORT:-8872}
DNS_NAME=add-machine-dnsmasq IMAGE=add-machine-pxe:1
render() {
  local f
  mkdir -p "$RUN/www" "$RUN/tftp"
  for f in menu.ipxe:tftp/menu.ipxe menu.ipxe:tftp/autoexec.ipxe boot.ipxe.tmpl:boot.ipxe preseed.cfg.tmpl:www/preseed.cfg \
    askdisk.sh:www/askdisk.sh late.sh:www/late.sh dnsmasq.conf.tmpl:dnsmasq.conf; do
    PXE_HTTP=http://$PXE_CONTROLLER_ADDRESS:$PORT python3 -I "$HERE/fill.py" "$HERE/${f%%:*}" "$RUN/${f#*:}"
  done
}
sha() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }
fetch() {
  local c=$PXE_CACHE d=https://$PXE_MIRROR/debian/dists/trixie want f exp
  mkdir -p "$c/ipxe"
  curl -fsSL -o "$c/Release" "$d/Release"
  curl -fsSL -o "$c/SHA256SUMS" "$d/main/installer-amd64/current/images/SHA256SUMS"
  want=$(awk '/main\/installer-amd64\/current\/images\/SHA256SUMS$/ && length($1)==64 {print $1}' "$c/Release" | tail -n 1)
  [ "$(sha "$c/SHA256SUMS")" = "$want" ] || {
    echo "SHA256SUMS does not fit Release" >&2
    return 1
  }
  for f in linux initrd.gz; do
    exp=$(awk -v p="./netboot/debian-installer/amd64/$f" '$2==p{print $1}' "$c/SHA256SUMS")
    [ "$(sha "$c/$f")" = "$exp" ] || curl -fsSL -o "$c/$f" "$d/main/installer-amd64/current/images/netboot/debian-installer/amd64/$f"
    [ "$(sha "$c/$f")" = "$exp" ] || {
      echo "$f: wrong checksum" >&2
      return 1
    }
    ln -sf "$c/$f" "$RUN/www/$f"
  done
  d=https://cdimage.debian.org/cdimage/firmware/trixie/current
  exp=none
  if curl -fsSL -o "$c/fw.sums" "$d/SHA256SUMS"; then
    exp=$(awk '{sub(/^\.\//,"",$2)} $2=="firmware.cpio.gz"{print $1}' "$c/fw.sums")
    [ "$(sha "$c/firmware.cpio.gz")" = "$exp" ] || curl -fsSL -o "$c/firmware.cpio.gz" "$d/firmware.cpio.gz" || true
  fi
  if [ "$(sha "$c/firmware.cpio.gz")" = "$exp" ]; then
    ln -sf "$c/firmware.cpio.gz" "$RUN/www/"
  else
    echo "no archive with drivers of network cards, going on without"
  fi
  [ -s "$c/ipxe/usr/lib/ipxe/snponly.efi" ] || (
    cd "$c"
    apt-get download -q ipxe >/dev/null
    dpkg-deb -x "$(ls -t ipxe_*.deb | head -n 1)" ipxe
  )
  cp "$c"/ipxe/usr/lib/ipxe/{undionly.kpxe,snponly.efi} "$RUN/tftp/"
}
down() {
  local p
  sudo docker rm -f "$DNS_NAME" >/dev/null 2>&1 || true
  p=$(cat "$RUN/http.pid" 2>/dev/null) || return 0
  [ -d "/proc/$p" ] || return 0
  ! tr '\0' ' ' <"/proc/$p/cmdline" 2>/dev/null | grep -qF "pxe_http.py $RUN " || kill "$p"
}
case ${1:-} in
render) render ;;
up)
  render
  fetch
  down
  sudo docker image inspect $IMAGE >/dev/null 2>&1 || sudo docker build -q -t $IMAGE "$HERE" >/dev/null
  python3 -I "$HERE/pxe_http.py" "$RUN" "$PXE_CONTROLLER_ADDRESS" "$PORT" >>"$RUN/http.log" 2>&1 </dev/null 9>&- &
  echo $! >"$RUN/http.pid"
  sudo docker run -d --name $DNS_NAME --net=host --cap-add=NET_ADMIN --cap-add=NET_RAW -v "$RUN/tftp:/tftp:ro" \
    -v "$RUN/dnsmasq.conf:/etc/dnsmasq.conf:ro" $IMAGE dnsmasq -k -C /etc/dnsmasq.conf --log-facility=- >/dev/null
  sleep 1
  if ! kill -0 "$(cat "$RUN/http.pid")" || [ "$(sudo docker inspect -f '{{.State.Running}}' $DNS_NAME)" != true ]; then
    tail -n 3 "$RUN/http.log" >&2
    sudo docker logs --tail 3 $DNS_NAME >&2
    exit 1
  fi
  ;;
down) down ;;
*)
  sed -n '2,6s/^# \{0,1\}//p' "$0" >&2
  exit 64
  ;;
esac
