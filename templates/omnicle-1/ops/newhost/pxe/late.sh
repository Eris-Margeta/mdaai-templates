#!/bin/sh
# late.sh: finishes the Debian installer target with key-only SSH login and a static address.
# Run by the preseed config before first boot.
# Without it, the installed machine would boot without our key or expected address.
set -x
iface=$(ip -o -4 route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)
gw=$(ip -o -4 route show default | sed -n 's/.* via \([^ ]*\).*/\1/p' | head -n 1)
dns=$(sed -n 's/^nameserver //p' /etc/resolv.conf | head -n 1)
S=/target/root
S="$S/.ssh"
mkdir -p "$S" /target/etc/ssh/sshd_config.d
cat >"$S/authorized_keys" <<'KEYS'
@KEYS@
KEYS
chmod 700 "$S"
chmod 600 "$S/authorized_keys"
printf 'PermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >/target/etc/ssh/sshd_config.d/00-keyonly.conf
cat >/target/etc/network/interfaces <<NET
source /etc/network/interfaces.d/*
auto lo
iface lo inet loopback
auto $iface
iface $iface inet static
    address @ADDRESS@/@BITS@
    gateway $gw
NET
echo "nameserver ${dns:-$gw}" >/target/etc/resolv.conf
in-target passwd -l root || true
in-target systemctl enable ssh || true
wget -qO- "$1/installed?ip=@ADDRESS@&host=@NAME@" >/dev/null
exit 0
