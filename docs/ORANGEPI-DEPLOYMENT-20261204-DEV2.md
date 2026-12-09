# Orange Pi deployment 2026-12-04 dev2

Target: microduck@192.168.2.111, Orange Pi Zero 3W, ARM64.

Current fixed workspace sources were exported to /home/qing/latest-fixed-20261204.5aCSMD on build host 192.168.2.110. All Studio tools/test-*.mjs passed, including the previously failing camera preview test. Selected camera tests, Rust tests, and board regression with real dtc passed. robotd/robotctl were built using cargo zigbuild release aarch64-unknown-linux-gnu.2.31 and locked dependencies.

This is an explicitly marked --pack-dev incremental development delivery, not a new complete standard release. Existing full models, dependencies and isolated camera ISP runtime were retained. No model download or selection change occurred. ORT and ancillary runtime artifacts were inherited from the verified 20261203 component, not rebuilt.

- Installed runtime: 0.15.0+api46.20261204.dev2; robotctl reports API46.
- Package SHA256: c5209dc396f9891bee5f5f50f9540ec58840e73d4004827c58218f648f0dce74; verified on target.
- robotd SHA256: 9e9b0b6dc469fb77659ff49c99fc0a5c39e399bb50ebd34023028f2cfd0a06d6.
- robotctl SHA256: 8340c401df9974160b3167eebc32fc78c16e349e1264bd66edca311658eb74d0.
- Installed binary hashes match sealed component manifest; selected Agent/Studio/camera driver files match package bytes.
- Build/package component lock was regenerated; local repository lock not overwritten.

Installation used --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot --no-deps. Existing application dependencies were reused. Installation succeeded; initial HTTP readiness warning cleared on follow-up (page and /api/health HTTP200, Agent 1.7.0 linux).

## Backups and paths

- Prior runtime retained: /opt/robot/daemon/releases/0.15.0+api46.20261203.r1.
- Current runtime: /opt/robot/daemon/releases/0.15.0+api46.20261204.dev2 via /opt/robot/daemon/current.
- Agent/Studio backup: /opt/zelux/releases/1.0.0.before-20261204-dev2.
- System backup: /var/lib/zelux/backup/20261204-211312.
- Installation and pre-state: /home/microduck/zelux-deploy-20261204-dev2/.
- Model current unchanged: /opt/robot/policies/candidates/0.1.0-hd1910-skills-v1-650bbcb1e538.
- Camera ISP current unchanged: /opt/zelux/camera/isp602/radxa-516fd744-imx219-1080p-interval1.

robotd.toml, zelux.toml, board.json, armbianEnv.txt and zelux-board-init SHA256 values are unchanged. Existing feetech-sts and qingmu-a1/imu-dxl configuration preserved; prior policy-key repair remains intact. servo-config read-only reports daemon_running=false and pending_start=true. No configuration save was performed.

zeluxd, zelux-fand, zelux-pwm-setupd and zelux-robot-configd are active. robotd is inactive. UART board status remains verified and ready_for_servo=true; apb-uart and uart0 are 48000000 Hz. Existing browser sessions receive WebSocket403 and may require re-login.

No board reboot, robotd start, initialization, policy enable, servo probe, motion test or live camera capture was performed. Continuous-preview physical performance and new daemon live control loop are not accepted by this deployment. No rollback was needed. Existing boot autostart settings were not changed.

Raw local evidence at workspace root: deployment-20261204-dev2-install.txt, deployment-20261204-dev2-check.txt, deployment-20261204-dev2-regression.log.
