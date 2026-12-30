#!/bin/bash
# prepare.sh ROOT: turns a root folder with Cinnamon, a kernel, systemd and the lab's files into a
# computer that signs a user in to Cinnamon's own Wayland session on tty1.
set -e
R=$1 here=$(dirname "$(readlink -f "$0")")
cp "$here/agent.py" "$here/agent.sh" $R/lab/
chroot $R id mint > /dev/null 2>&1 || chroot $R useradd -m -s /bin/bash -G sudo mint
chroot $R passwd -d mint > /dev/null
echo vm > $R/etc/hostname; echo '127.0.0.1 localhost vm' > $R/etc/hosts
echo '/dev/vda / ext4 defaults 0 1
lab /share 9p trans=virtio,version=9p2000.L,nofail,x-systemd.device-timeout=20 0 0' > $R/etc/fstab
mkdir -p $R/share $R/etc/systemd/system/getty@tty1.service.d $R/home/mint/.config/autostart
cp "$here"/../../../../../packaging/udev/70-voco-uinput.rules $R/etc/udev/rules.d/
cat > $R/etc/systemd/system/getty@tty1.service.d/auto.conf <<U
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin mint --noclear %I linux
U
cat > $R/etc/systemd/system/lab-agent.service <<U
[Unit]
After=systemd-udevd.service
[Service]
ExecStart=/lab/agent.sh
Restart=always
[Install]
WantedBy=multi-user.target
U
ln -sf /etc/systemd/system/lab-agent.service $R/etc/systemd/system/multi-user.target.wants/lab-agent.service
cat > $R/home/mint/.bash_profile <<'U'
# As a display manager starts it, from cinnamon-wayland.desktop. The session starts this shell again.
if [ "$(tty)" = /dev/tty1 ] && [ -z "$XDG_SESSION_DESKTOP" ]; then
  export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=X-Cinnamon XDG_SESSION_DESKTOP=cinnamon-wayland DESKTOP_SESSION=cinnamon-wayland LANG=C.UTF-8
  exec cinnamon-session-cinnamon --wayland > ~/session.log 2>&1
fi
U
cat > $R/home/mint/.config/autostart/agent.desktop <<U
[Desktop Entry]
Type=Application
Name=Lab agent
Exec=python3 /lab/agent.py 7001
U
chroot $R chown -R mint:mint /home/mint
for u in networkd-dispatcher NetworkManager NetworkManager-wait-online systemd-networkd-wait-online ModemManager cups cups-browsed colord avahi-daemon apt-daily.timer apt-daily-upgrade.timer dhcpcd fwupd keyd input-remapper-daemon input-remapper snapd bluetooth; do
  ln -sf /dev/null $R/etc/systemd/system/${u%.timer}$(case $u in *.timer) echo .timer;; *) echo .service;; esac)
done
rm -f $R/etc/systemd/system/display-manager.service
ln -sf /lib/systemd/system/multi-user.target $R/etc/systemd/system/default.target
# No file manager in this lab: the session needs only the desktop itself.
sed -i 's/nemo-autostart;//' $R/usr/share/cinnamon-session/sessions/cinnamon-wayland.session
