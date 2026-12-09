# Orange Pi deployment 2026-12-04 dev4

Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64. Current workspace sources exported to Linux build host 192.168.2.110 at /home/qing/latest-dev4-20261204.QNHjGj.

Studio full test suite passed; robotd IMU-management Agent test 22 passed; image board regression with real dtc passed; selected Rust tests passed and ARM64 cargo zigbuild release completed. A first targeted test invocation used the wrong Agent test path and was stopped; corrected invocation passed before packaging.

Built with --pack-dev as an incremental development package, not a complete standard release. Package SHA256: 4069808ae848644af20c4d235247f39b6250b03844e653116097bd1860c9d566; verified on target. Runtime installed as 0.15.0+api46.20261204.dev4, protocol API46. Current workspace adds qingmu-b1 registry support and IMU management changes. ORT/ancillary runtime artifacts were inherited from verified dev3, not rebuilt.

Installation used --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot --no-deps. robotd.toml, zelux.toml, board.json, armbianEnv.txt and zelux-board-init hashes were checked unchanged before/after. The existing qingmu-a1 model, imu-dxl source and mount correction quaternion [0.011913969,-0.029513904,0.009655914,0.999446722] remain present. New robotctl reports qingmu-b1 supported/compatible, but it was not selected. Existing feetech-sts preserved.

- Previous runtime retained: /opt/robot/daemon/releases/0.15.0+api46.20261204.dev3.
- Current runtime: /opt/robot/daemon/releases/0.15.0+api46.20261204.dev4.
- Prior Agent/Studio release retained at /opt/zelux/releases/1.1.0.before-20261204-dev4.
- System backup: /var/lib/zelux/backup/20261204-224247.
- Target pre-state and install log: /home/microduck/zelux-deploy-20261204-dev4/.
- Model current unchanged: /opt/robot/policies/candidates/0.1.0-hd1910-skills-v1-650bbcb1e538.
- Camera ISP current unchanged: /opt/zelux/camera/isp602/radxa-516fd744-imx219-1080p-interval1.

Studio page HTTP200; health reports Agent 1.8.0 linux. zeluxd, zelux-fand, zelux-pwm-setupd and zelux-robot-configd active. robotd inactive; servo-config reports daemon_running=false and pending_start=true. UART remains status=verified, ready_for_servo=true, apb-uart/uart0=48000000 Hz.

No robotd start, configuration save, IMU model selection, initialization, policy enable, servo probe, board reboot or motion test. No live IMU runtime verification was done. No rollback required. Existing service autostart settings unchanged.

Raw evidence at workspace root: deployment-20261204-dev4-install.txt and deployment-20261204-dev4-check.txt. Build/test logs remain on build host.
