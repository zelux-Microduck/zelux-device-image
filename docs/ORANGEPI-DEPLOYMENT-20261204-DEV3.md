# Orange Pi deployment 2026-12-04 dev3

Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64. Current workspace including uncommitted camera changes exported to build host 192.168.2.110 at /home/qing/latest-dev3-20261204.yNWAsF.

All Studio tools/test-*.mjs, 24 camera-related tests, selected Rust tests, and board source regression with real dtc passed. robotd/robotctl rebuilt with locked dependencies and cargo zigbuild release aarch64-unknown-linux-gnu.2.31. Runtime version 0.15.0+api46.20261204.dev3; API46 confirmed. Binary hashes equal dev2 (no runtime-source functional change), and match the new sealed manifest.

Explicit --pack-dev incremental development package, not a complete standard release. Package SHA256 verified on target: 2d0b1aa0cf111e3e77819baadee8c3d99cc325330077652a17525bde8cd36921. ORT/ancillary runtime retained, existing models, Python dependencies and isolated IMX219 runtime reused. No model selection or download occurred.

Installed using --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot --no-deps. Actual installed Agent app/camera_response, Studio camera page and camera driver files match package bytes. robotd.toml, zelux.toml, board.json, armbianEnv.txt and zelux-board-init hashes unchanged. feetech-sts, qingmu-a1/imu-dxl retained. Model and camera runtime symlink targets verified unchanged.

- Previous runtime retained: /opt/robot/daemon/releases/0.15.0+api46.20261204.dev2.
- Current runtime: /opt/robot/daemon/releases/0.15.0+api46.20261204.dev3.
- Agent/Studio backup: /opt/zelux/releases/1.0.0.before-20261204-dev3.
- System backup: /var/lib/zelux/backup/20261204-212724.
- Target logs/pre-state: /home/microduck/zelux-deploy-20261204-dev3/.

Studio and health endpoint HTTP200 after startup; initial installer readiness warning cleared. Agent 1.7.0 linux. zeluxd, zelux-fand, zelux-pwm-setupd and zelux-robot-configd active; robotd inactive. servo-config reports daemon_running=false, pending_start=true. UART status verified, ready_for_servo=true, apb-uart/uart0=48000000 Hz.

No board reboot, robotd start, initialization, policy enable, servo probe, live camera capture or motion test performed. Continuous-preview physical performance and new daemon live loop remain untested. No rollback required; existing autostart settings unchanged.

Local raw evidence: deployment-20261204-dev3-install.txt and deployment-20261204-dev3-check.txt at workspace root. Build/test logs retained on build host.
