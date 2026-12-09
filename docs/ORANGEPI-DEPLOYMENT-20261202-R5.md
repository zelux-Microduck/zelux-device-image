# Orange Pi latest workspace deployment r5

Target: microduck@192.168.2.111, Orange Pi Zero 3W, aarch64.

## Build and delivery

Current local workspace sources (including uncommitted changes) were exported to Linux build host 192.168.2.110, /home/qing/latest-pack-20261202-r5. robotd and robotctl were built with locked dependencies, release, cargo zigbuild aarch64-unknown-linux-gnu.2.31. Rust selected-package tests and run-board-regression.py --require-dtc passed. Initial regression stopped on missing zelux-protocol; current protocol sources were added before rerunning successfully.

Latest Agent, Studio, Drivers, fanctl, image overlay/scripts/services were assembled and install.sh --pack completed. ORT and ancillary runtime artifacts were inherited from verified API46 r4; models were not downloaded or changed.

- Package: zelux-duck-20261202-r5.tar.gz
- SHA256: 41f252c67edbe5ca296042bd9b1d783edfdd05acb1bda1389c23806d63c3e54d
- Package verified on build host, local relay, and target.
- Runtime version: 0.15.0+api46.20261202.r5; robotctl reports api_version=46.
- robotd SHA256: fa31bf500e085560458abd31d2a5d5a626eaaf5eef4ec61b75c260d78e9654fc
- robotctl SHA256: 6a8ad396521934148427602d766e32d121f3ec639106215f71aa88cc1ccb7f94
- Rebuilt robotctl matches prior r4 bytes; not represented as a new functional change.
- Both installed binary hashes match the sealed component manifest.
- Lock and sealed manifest updated inside the build workspace/package; local repository lock not overwritten.

## Installation and backups

Installed using --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot.

- Target work/logs: /home/microduck/zelux-deploy-20261202-r5/
- System configuration backup: /var/lib/zelux/backup/20261202-234651
- Prior Agent/Studio backup: /opt/zelux/releases/1.0.0.before-20261202-r5
- Prior robotd retained: /opt/robot/daemon/releases/0.15.0+api46.20261202.r4
- Current robotd link: /opt/robot/daemon/current -> /opt/robot/daemon/releases/0.15.0+api46.20261202.r5
- Agent/Studio link: /opt/zelux/current -> /opt/zelux/releases/1.0.0

robotd was active on initial inspection and explicitly stopped before installation. It remains inactive. Its existing enable configuration was not changed. No board reboot was performed in this deployment. No rollback was needed.

## Verification

- robotd.toml, zelux.toml, board.json, armbianEnv.txt and installed zelux-board-init hashes unchanged before/after installation.
- servo-config command exists and read-only output reports saved=feetech-sts, daemon_running=false, runtime=null, pending_start=true. No protocol save was performed.
- Studio and Agent health HTTP 200; Agent version=1.7.0, mode=linux. Initial installer health check ran before readiness; follow-up checks succeeded.
- zeluxd, zelux-fand, zelux-pwm-setupd, zelux-robot-configd active.
- Installed Agent, selected Studio files, Drivers and helper scripts byte-match the package. Initial verification used the wrong software subdirectory; corrected path /opt/zelux/current/software passed.
- UART r2 retained: status=verified, ready_for_servo=true; PB9/PB10, pinmux, driver request and clock checks true; apb-uart/uart0=48000000 Hz.
- Existing browser WebSocket requests returned 403 after restart; re-login may be necessary. No authentication settings were changed.
- fanctl log reports zero configured fan channels; service activity alone does not prove physical fan operation.

No robotd initialization, policy enable, servo probe or motion test was executed. New daemon was installed but deliberately not started, so live robotd control-loop/servo communication remains untested. Existing autostart configuration may start robotd on a later reboot.

Local raw evidence: deployment-r5-20261202.txt, deployment-r5-check-20261202.txt, deployment-r5-files-20261202.txt at workspace root.
