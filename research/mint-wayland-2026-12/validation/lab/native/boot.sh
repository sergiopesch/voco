#!/bin/bash
# boot.sh ROOT IMAGE SHARE: builds the disk if it isn't there and starts the computer, no KVM needed.
here=$(dirname "$(readlink -f "$0")") R=$1 image=$2 share=$3
[ -f $image ] || { truncate -s 9G $image; mke2fs -q -t ext4 -d $R $image; }
# The guest's drawing runs on this computer's Mesa, inside a hidden X display.
pgrep -f 'Xvfb :88' > /dev/null || { Xvfb :88 -screen 0 1024x768x24 & sleep 2; }
export DISPLAY=:88 LIBGL_ALWAYS_SOFTWARE=1
exec qemu-system-x86_64 -machine pc -accel tcg,thread=multi -cpu Haswell-noTSX -smp 4 -m 5G \
  -kernel $R/boot/vmlinuz -append "root=/dev/vda rw console=ttyS0 mitigations=off nokaslr" -initrd $R/boot/initrd.img \
  -drive file=$image,if=virtio,format=raw,cache=unsafe \
  -device virtio-vga-gl,xres=800,yres=600 -device virtio-tablet-pci -display gtk,gl=on,show-menubar=off -vga none \
  -netdev user,id=n,hostfwd=tcp:127.0.0.1:7000-:7000,hostfwd=tcp:127.0.0.1:7001-:7001 -device virtio-net-pci,netdev=n \
  -virtfs local,path=$share,mount_tag=lab,security_model=none \
  -qmp unix:$here/qmp,server,nowait -monitor unix:$here/hmp,server,nowait -serial file:$here/console.log
