# Orange Pi deployment 2026-12-01 r4

Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64. Installed at 22:24 UTC+08:00.
Current workspace reassembled on build host .110 in /home/qing/orangepi-pack-20261201-r4.
Changes since r3: Studio HAT page is standalone in the sidebar; fan page no longer embeds HAT panel.
Source SHA256: 13af9629390b8c75c213f367aca2cc8fc8fa3c2532a75743f93cbf54e4721cb9.
Board regression --require-dtc passed, then assemble-components.sh and install.sh --pack completed.
Package SHA256: 91305e75ea34bda05b30f41aab06737068138e38014a262523fc8db6c61ecfb6.
Builder, local and board hashes matched. Package/checksum/install.log/regression.log archived under dist/orangepi-zero3w-20261201-r4/.

Installed with --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot, exit 0.
System/config backup: /var/lib/zelux/backup/20261201-222416.
Complete old program backup: /opt/zelux/releases/1.0.0.before-20261201-r4.
Current remains /opt/zelux/releases/1.0.0 (VERSION unchanged).
Agent and robotd configuration hashes exactly matched backups.
Homepage, health API and hardware.js HTTP200; router.js/fan.js matched package hashes.
zeluxd, zelux-fand, zelux-pwm-setupd active. robotd inactive/disabled, unchanged r27/API44.
Initial installer HTTP probe preceded startup completion; independent later probes passed.
Browser WebSocket reconnects returned403: refresh/re-login required; no authentication bypass.
No firstboot, board reboot, HAT binding, PWM enable, strategy enable, motion, rollback or source commit/push.
Boot time remained 2026-12-01 16:02:01. Old board .117 untouched.
Orange Pi remains manual; software deployment is not physical hardware acceptance.
