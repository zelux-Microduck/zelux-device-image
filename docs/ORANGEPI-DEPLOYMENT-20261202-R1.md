# Orange Pi deployment 2026-12-02 r1

- Target: microduck@192.168.2.111, Orange Pi Zero 3W, aarch64.
- Current workspace source rebuilt on Linux host 192.168.2.110 in `/home/qing/orangepi-pack-20261202-r1`.
- `run-board-regression.py --require-dtc` passed. Complete components assembled and `install.sh --pack` succeeded.
- Package SHA256: `623fab9dd6d249477ba6bb0540c06b3894da7e2f6f6b0d80cb7780ef368c94a7`; target checksum passed.
- Program backup: `/opt/zelux/releases/1.0.0.before-20261202-r1`.
- Installer backup: `/var/lib/zelux/backup/20261202-011054`.
- Current: `/opt/zelux/releases/1.0.0`; installer completed with exit 0.
- Install flags: `--board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot`.
- robotd retained: `0.15.0+hd1910.walk.v2.20261201.r27`, inactive / disabled; current directory unchanged.
- robotd.toml, zelux.toml, board.json and /boot/armbianEnv.txt hashes unchanged.
- zeluxd, zelux-fand, zelux-pwm-setupd active. HTTP homepage, /api/health and /js/hardware-panel.js all 200 on port 8000.
- Installed hardware-panel.js and D1 connector profile hashes match package payload.
- Installer early HTTP check warned before application startup; subsequent independent HTTP checks passed. No rollback.
- Browser old WebSocket sessions return403; reload and log in again. Authentication was not bypassed.
- D1 catalog includes J5/J6/J7/J8; J5/J6/J8 binding executors remain incomplete, as documented in HAT-CONNECTORS-20261202.md. No physical acceptance claim.
- No firstboot, board reboot, HAT binding, PWM enable, strategy enable or motion commands. No commit/push.
- Initial preparation without sudo stopped at backup permission check; retry under sudo created backup. Extracted directory was `zelux-duck-1.0.0`, not the archive filename stem; corrected before running installer.
- Package/checksum, regression.log and install.log archived in `dist/orangepi-zero3w-20261202-r1/`.
