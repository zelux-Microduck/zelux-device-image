# Orange Pi deployment 2026-12-01 r3

Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64.
Current working trees assembled on build host .110 in /home/qing/orangepi-pack-20261201-r3.
Board regression --require-dtc passed. Logs and full package: dist/orangepi-zero3w-20261201-r3/.
Package SHA256: 6ba43f5f9ce857b0f3693206c5c14e7ed798c09b1668387d19076867bda8a247.
Builder, local and target hashes matched. install.sh --pack completed.
Installed with --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot.
Config backup: /var/lib/zelux/backup/20261201-221430.
Full old program copy: /opt/zelux/releases/1.0.0.before-20261201-r3.
Current remains /opt/zelux/releases/1.0.0. Agent/robotd config hashes match backups.
Homepage, health and hardware page JS: HTTP200. Hardware module loaded and installed files match package.
zeluxd, zelux-fand, zelux-pwm-setupd active; robotd inactive/disabled, r27/API44 unchanged.
Browser WebSocket reconnects returned403: refresh and log in again.
No firstboot, board reboot, HAT binding, PWM enable, motion, rollback or source commit/push.
Orange Pi remains manual; physical hardware acceptance remains outstanding.
