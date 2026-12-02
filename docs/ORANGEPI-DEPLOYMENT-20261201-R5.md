# Orange Pi deployment 2026-12-01 r5

Target: microduck@192.168.2.111, Orange Pi Zero 3W ARM64, installed at 22:57 UTC+08:00.
Changes: HAT management/fan interface UI separation and Agent hardware-backups directory fix.
Current source rebuilt in /home/qing/orangepi-pack-20261201-r5 on build host .110.
Source SHA256: 1cbcbdf493a34a482b5bede53a02853e19667b7d5972adfd21310e86dfb30383.
run-board-regression.py --require-dtc passed; assembly and install.sh --pack completed.
Package SHA256: bd6998e4fc21e1f867b4452f8b5a02050d3896e528e2c5f2701f90addae13b00.
Builder/local/target hashes matched. Package, checksum, install.log, regression.log archived in dist/orangepi-zero3w-20261201-r5/.
Install flags: --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot; exit 0.
Full old program backup: /opt/zelux/releases/1.0.0.before-20261201-r5.
Installer config/system backup: /var/lib/zelux/backup/20261201-225719.
Current remains /opt/zelux/releases/1.0.0. Config hashes equal pre-install backups.
Homepage, health and hardware panel JS HTTP200; hardware.py/fan.js match package hashes.
zeluxd, zelux-fand, zelux-pwm-setupd active; robotd unchanged r27/API44, inactive/disabled.
Initial installer HTTP probe preceded startup completion; independent checks later passed.
Browser /ws reconnects returned403: refresh and log in again; authentication not bypassed.
No firstboot, board reboot, HAT binding, PWM enable, strategy enable, motion or rollback.
No source commit/push or changes to old board .117. Physical acceptance remains outstanding.
