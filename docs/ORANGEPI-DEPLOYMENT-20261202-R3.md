# Orange Pi deployment 2026-12-02 r3

- Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64.
- Current workspace rebuilt on .110 under `/home/qing/orangepi-pack-20261202-r3`; `run-board-regression.py --require-dtc`, assembly and `install.sh --pack` passed.
- Package SHA256: `87a82ffe35637e40aaf19ed3aa7587802ce84efc34b4f3e81f6aaf2f2d07c3c9`; target verification passed.
- Installer completed exit 0 on 2026-12-02 15:17 UTC+08, flags `--board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot`.
- Program backup: `/opt/zelux/releases/1.0.0.before-20261202-r3`.
- Configuration/system backup: `/var/lib/zelux/backup/20261202-151746` (39 files).
- Current: `/opt/zelux/releases/1.0.0`; robotd remains r27 at `/opt/robot/daemon/releases/0.15.0+hd1910.walk.v2.20261201.r27`.
- robotd inactive before and after installation; autostart remains enabled. No policy enable or movement commands, no board reboot.
- zeluxd, zelux-fand and zelux-pwm-setupd active. Homepage, health and hardware-panel.js HTTP200. Installed panel hash matches package.
- SHA256 unchanged for robotd.toml, zelux.toml, board.json, hardware-topology.json and armbianEnv.txt.
- Existing Feetech versus default Dynamixel configuration mismatch was not modified or fixed by this deployment.
- No rollback; package/checksum, regression.log and install.log archived in `dist/orangepi-zero3w-20261202-r3/`.
- No source commit/push. No new robotd/model build claimed; verified existing component used.
