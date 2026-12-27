#!/bin/sh
# askdisk.sh: runs inside the network installer to pick a target disk and ask before erasing data.
# Started by the preseed config; talks to pxe_http.py on the controller.
# Without it, an automated install could wipe a disk that still holds data.
B=$1
for m in nvme nvme_core vmd ahci sd_mod virtio_blk ext4 xfs; do modprobe "$m" 2>/dev/null; done
command -v udevadm >/dev/null && udevadm settle
i=0
while [ $i -lt 30 ]; do
  ls /sys/block | grep -qE '^(nvme[0-9]+n[0-9]+|sd[a-z]+|vd[a-z]+)$' && break
  sleep 2
  i=$((i + 1))
done
sleep 4
clean() { tr -c 'A-Za-z0-9._:=,-' '_' | sed 's/__*/_/g;s/^_//;s/_$//'; }
serial() {
  s=$(cat "/sys/block/$1/device/serial" "/sys/block/$1/serial" 2>/dev/null | head -n 1 | tr -d ' ')
  [ -n "$s" ] || s=$(udevadm info -q property -n "/dev/$1" 2>/dev/null | sed -n 's/^ID_SERIAL_SHORT=//p')
  echo "${s:-noserial}" | clean
}
on_it() {
  x=
  for p in "/dev/$1" $(ls /sys/block/"$1" | grep "^$1" | sed 's|^|/dev/|'); do
    t=$(blkid "$p" 2>/dev/null | sed 's/^[^:]*: *//' | tr -d '"' | tr ' ' '\n' | grep -E '^(TYPE|LABEL|PTTYPE|PARTLABEL)=' | tr '\n' ' ')
    [ "$p" = "/dev/$1" ] || x="$x ${p#/dev/}($(($(cat "/sys/class/block/${p#/dev/}/size") / 1953125))GB)"
    x="$x $t"
  done
  x=$(echo "$x" | clean)
  [ -n "$x" ] || [ "$(dd if="/dev/$1" bs=1M count=4 2>/dev/null | tr -d '\000' | wc -c)" = 0 ] || x=data_of_an_unknown_kind
  echo "$x"
}
q=
for d in /sys/block/*; do
  n=${d##*/}
  case $n in loop* | ram* | sr* | dm-* | md* | zram* | fd* | nbd* | mmcblk*boot*) continue ;; esac
  [ "$(cat "$d/removable")" = 0 ] || continue
  sz=$(cat "$d/size")
  [ "$sz" -gt 40000000 ] || continue
  k=ssd
  [ "$(cat "$d/queue/rotational")" = 0 ] || k=hdd
  case $n in nvme*) k=nvme ;; esac
  wget -qO- "$B/disk?name=$n&gb=$((sz / 1953125))&kind=$k&serial=$(serial "$n")&on=$(on_it "$n")" >/dev/null
  q="$q $n"
done
wget -qO- "$B/disks-done?n=$(echo "$q" | wc -w)" >/dev/null
while :; do
  a=$(wget -qO- "$B/answer" 2>/dev/null)
  case $a in "disk "*) break ;; esac
  sleep 3
done
n=$(echo "$a" | cut -d' ' -f2)
want=$(echo "$a" | cut -d' ' -f3)
if [ ! -b "/dev/$n" ] || [ "$(serial "$n")" != "$want" ]; then
  wget -qO- "$B/note?text=answer_is_for_another_disk" >/dev/null
  while :; do sleep 60; done
fi
for v in $(vgs --noheadings -o vg_name 2>/dev/null); do vgchange -an "$v" >/dev/null 2>&1; done
for p in $(ls "/sys/block/$n" | grep "^$n") "$n"; do
  dd if=/dev/zero of="/dev/$p" bs=1M count=8 2>/dev/null
  s=$(($(cat "/sys/class/block/$p/size") / 2048 - 8))
  [ "$s" -le 0 ] || dd if=/dev/zero of="/dev/$p" bs=1M seek="$s" count=8 2>/dev/null
done
sync
blockdev --rereadpt "/dev/$n" 2>/dev/null
command -v udevadm >/dev/null && udevadm settle
debconf-set partman-auto/disk "/dev/$n"
debconf-set grub-installer/bootdev "/dev/$n"
debconf-set partman-auto-lvm/new_vg_name "sys$(date +%s)"
mkdir -p /usr/lib/post-base-installer.d
cat >/usr/lib/post-base-installer.d/05retries <<'R'
#!/bin/sh
echo 'Acquire::Retries "10";' >/target/etc/apt/apt.conf.d/80retries
R
chmod +x /usr/lib/post-base-installer.d/05retries
wget -qO- "$B/note?text=writes_$n" >/dev/null
exit 0
