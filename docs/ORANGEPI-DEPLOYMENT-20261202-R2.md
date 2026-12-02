# Orange Pi deployment 2026-12-02 r2

- Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64. Installed 2026-12-02 14:46–14:47 UTC+08.
- User confirmed stopping robotd for deployment. Pre-state and logs recorded in `/home/microduck/zelux-deploy-20261202-r2/pre-state`.
- Current workspace rebuilt on .110 under `/home/qing/orangepi-pack-20261202-r2`; board regression with real dtc passed; components assembled and `install.sh --pack` completed.
- Package SHA256 `ef6fac8364aec96ae6dc8ab6e3c2debf38f16c1b9e171d5cd9e83c04564fa47d`; target checksum passed.
- Full previous Studio/Agent program backup `/opt/zelux/releases/1.0.0.before-20261202-r2`.
- Installer backup `/var/lib/zelux/backup/20261202-144652`, 39 files.
- Installation completed exit 0 using `--board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot`. No rollback.
- Runtime current `/opt/zelux/releases/1.0.0`. robotd component remains `0.15.0+hd1910.walk.v2.20261201.r27`; no new robotd binary or model build claimed.
- robotd stopped for deployment and remains inactive. Existing enabled/autostart setting preserved: it may start on a subsequent board reboot. No restart, initialization or policy enable requested.
- Studio/Agent, fan and PWM setup services active; homepage, health and hardware-panel JS HTTP200.
- hardware-panel.js and D1 profile SHA256 match package. These two files are unchanged from r1 despite fresh package assembly.
- Config checksums unchanged for `/etc/robot/robotd.toml`, `/etc/zelux/zelux.toml`, `/etc/zelux/board.json`, `/var/lib/zelux/hardware-topology.json`, `/boot/armbianEnv.txt`. Protected topology checksum verified with sudo after unprivileged read was denied.
- Previously diagnosed default Dynamixel protocol / IPC IMU configuration is preserved. Deploying does not fix Feetech/qingmu-a1 mismatch; explicit hardware configuration work remains required.
- No movement commands, policy enable, HAT binding, PWM configuration or board reboot.
- Old browser WebSocket sessions return403; refresh and log in again.
- Build-host disk filled during initial source upload. Removed only failed r2 upload and our completed r1 source transport archive (~0.9GB), kept installed packages/backups; retried lean source archive excluding `out` build products. No user repository deletion.
- Package/checksum, regression.log and install.log archived in `dist/orangepi-zero3w-20261202-r2/`. No source commit/push.
