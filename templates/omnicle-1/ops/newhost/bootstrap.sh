#!/bin/bash
# bootstrap.sh: sets up a new Proxmox host: SSH key, repositories, KVM, storage pools and the job VM.
# Called on the new host by ops/newhost/add-machine; every step can be repeated safely.
# Without it, a half-configured hypervisor can leave broken pools or an unverified VM image.
set -uo pipefail
: "${TAG:?settings: tag}"
STEPS=("$@")
[ ${#STEPS[@]} -gt 0 ] || STEPS=(key repos kvm storage)
log() { echo "[newhost $(date +%H:%M:%S)] $*"; }
die() {
  echo "FAIL: $*" >&2; exit 1
}

step_key() {
  local pub=${FLEET_PUB:-/root/add-machine.pub}
  [ -s "$pub" ] || die "our public key is missing: $pub"
  local r=/root sshd
  sshd="$r/.ssh"
  install -d -m 700 "$sshd"
  grep -qxF "$(cat "$pub")" "$sshd/authorized_keys" 2>/dev/null || cat "$pub" >>"$sshd/authorized_keys"
  chmod 600 "$sshd/authorized_keys"
  log "our key is present. Key login must be tested from the controller (ssh -o BatchMode=yes -i <key> root@<host> true)"
  if [ "${KEY_TESTED:-0}" = 1 ]; then
    install -d /etc/ssh/sshd_config.d
    printf 'PasswordAuthentication no\nPermitRootLogin prohibit-password\n' >/etc/ssh/sshd_config.d/10-$TAG-keyonly.conf
    sshd -t && systemctl reload ssh && log "password ssh disabled"
  else
    log "password ssh left ON (re-run with KEY_TESTED=1 key after the key test passed)"
  fi
}
step_repos() {
  for f in /etc/apt/sources.list.d/pve-enterprise.sources /etc/apt/sources.list.d/ceph.sources; do
    [ ! -f "$f" ] || sed -i -e '/^Enabled:/d' -e 's/^Types:.*/&\nEnabled: no/' "$f"
  done
  cat >/etc/apt/sources.list.d/pve-no-subscription.sources <<'R'
Types: deb
URIs: http://download.proxmox.com/debian/pve
Suites: trixie
Components: pve-no-subscription
Signed-By: /usr/share/keyrings/proxmox-archive-keyring.gpg
R
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get -y -qq dist-upgrade && log "repos + update done (reboot if kernel changed)"
}
step_kvm() {
  local f
  f=$(grep -m1 -o -E '\b(vmx|svm)\b' /proc/cpuinfo || true)
  [ -n "$f" ] || die "no vmx/svm flag: CPU virtualization is OFF in BIOS (Intel Virtualization Technology / SVM Mode)"
  [ -c /dev/kvm ] || modprobe kvm_intel 2>/dev/null || modprobe kvm_amd 2>/dev/null
  [ -c /dev/kvm ] || die "/dev/kvm missing although $f flag present"
  if dmesg 2>/dev/null | grep -qiE 'DMAR: IOMMU enabled|AMD-Vi: .*enabled' || [ -d /sys/kernel/iommu_groups ] && [ -n "$(ls /sys/kernel/iommu_groups 2>/dev/null)" ]; then log "IOMMU groups present"; else log "WARN: no IOMMU groups (VT-d off, or add intel_iommu=on)"; fi
  log "kvm OK ($f)"
}
step_storage() {
  local d why
  [ -n "${CI_DISKS:-}" ] || {
    log "no CI_DISKS: the VM's disks go to the pool of the installation"
    return 0
  }
  if ! vgs ${TAG}work >/dev/null 2>&1; then
    for d in $CI_DISKS; do
      why=$(disk_used "$d")
      [ -z "$why" ] || die "$d is not empty ($why): refused, nothing written"
    done
    vgcreate -qq ${TAG}work $CI_DISKS || die "vgcreate on $CI_DISKS"
  fi
  lvs ${TAG}work/data >/dev/null 2>&1 || lvcreate -qq -y --type thin-pool -l 95%FREE -n data ${TAG}work || die "thin pool"
  pvesm status --storage work >/dev/null 2>&1 ||
    pvesm add lvmthin work --vgname ${TAG}work --thinpool data --content images,rootdir || die "pvesm add"
  log "storage work ready: $(lvs --noheadings -o lv_size ${TAG}work/data | tr -d ' ')"
}
disk_used() {
  local x
  [ -b "$1" ] || {
    echo "not a disk"
    return
  }
  x=$(lsblk -nro TYPE "$1" | tail -n +2 | sort | uniq -c | xargs)
  [ -z "$x" ] || {
    echo "$x"
    return
  }
  x=$(wipefs -n --noheadings -O TYPE "$1" 2>&1 | xargs)
  [ -z "$x" ] || {
    echo "$x"
    return
  }
  x=$(head -c 4194304 "$1" | tr -d '\0' | head -c 1 | wc -c)
  [ "$x" = 0 ] || echo "data of an unknown kind"
}
step_vm() {
  : "${VMID:?}" "${CORES:?}" "${RAM_MB:?}" "${VM_STORAGE:?PVE storage name}" "${VM_NAME:?}" "${VM_IP:?address/24}"
  qm status "$VMID" >/dev/null 2>&1 && {
    log "VM $VMID exists, nothing to do"; return 0
  }
  local name=debian-13-genericcloud-amd64.qcow2
  local base=${IMG_BASE_URL:-https://cloud.debian.org/images/cloud/trixie/latest}
  local dir=${IMG_DIR:-/var/lib/vz/template}
  local img=$dir/$name sums want got
  mkdir -p "$dir" || die "cannot create $dir"
  sums=$(mktemp "$dir/SHA512SUMS.XXXXXX") || die "mktemp in $dir"
  curl -fsSL -o "$sums" "${base%/}/SHA512SUMS" || {
    rm -f "$sums"
    die "SHA512SUMS download"
  }
  want=$(awk -v n="$name" '$2 == n || $2 == "*" n { print $1; exit }' "$sums")
  rm -f "$sums"
  [[ "$want" =~ ^[0-9a-f]{128}$ ]] || die "no valid SHA512SUMS line for $name"
  if [ -e "$img" ]; then
    got=$(sha512sum "$img" | cut -d' ' -f1)
    if [ "$got" = "$want" ]; then
      log "image $img verified, reusing"
    else
      log "image $img does not match SHA512SUMS, removing"
      rm -f "$img"
    fi
  fi
  if [ ! -e "$img" ]; then
    rm -f "$img.part"
    curl -fL -o "$img.part" "${base%/}/$name" || {
      rm -f "$img.part"
      die "image download"
    }
    got=$(sha512sum "$img.part" | cut -d' ' -f1)
    [ "$got" = "$want" ] || {
      rm -f "$img.part"
      die "image sha512 mismatch (got $got, want $want)"
    }
    mv -f "$img.part" "$img" || die "mv image"
  fi
  qm create "$VMID" --name "$VM_NAME" --memory "$RAM_MB" --cores "$CORES" --cpu host --machine q35 --serial0 socket --ostype l26 \
    --net0 virtio,bridge=vmbr0 --scsihw virtio-scsi-single --onboot 1 --agent enabled=1 \
    --watchdog model=i6300esb,action=reset || die "qm create"
  trap 'qm destroy "$VMID" --purge 1 >/dev/null 2>&1; echo "FAIL: VM $VMID not finished, removed again" >&2' EXIT
  qm importdisk "$VMID" "$img" "$VM_STORAGE" >/dev/null || die "importdisk"
  local r=/root auth
  auth="$r/.ssh/authorized_keys"
  qm set "$VMID" --scsi0 "$VM_STORAGE:vm-$VMID-disk-0,discard=on,ssd=1" --boot order=scsi0 \
    --ide2 "$VM_STORAGE:cloudinit" --ciuser "${USR:-debian}" --sshkeys "$auth" \
    --ipconfig0 "ip=$VM_IP,gw=${VM_GW:?}" --nameserver "${VM_DNS:-$VM_GW}" >/dev/null || die "qm set"
  qm resize "$VMID" scsi0 "${VM_DISK:-80G}" || die "qm resize"
  if [ -n "${CACHE_GB:-}" ]; then
    qm set "$VMID" --scsi2 "${CACHE_STORAGE:-$VM_STORAGE}:$CACHE_GB,discard=on,ssd=1,iothread=1,serial=${TAG}work" >/dev/null || die "work disk"
  fi
  [ -z "${VM_OPTIONS:-}" ] || qm set "$VMID" $VM_OPTIONS >/dev/null || die "vm_options"
  trap - EXIT
  qm start "$VMID" || die "VM $VMID is made but does not start"
  log "VM $VMID started"
}
for s in "${STEPS[@]}"; do
  declare -F "step_$s" >/dev/null || die "unknown step $s"
  log "== $s"
  "step_$s" || exit 1
done
log "done: ${STEPS[*]}"
