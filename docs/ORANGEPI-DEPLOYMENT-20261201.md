# Orange Pi Zero 3W 首次部署记录（2026-12-01）

## 目标与结果

目标 `microduck@192.168.2.111`，实际 hostname 为 `orangepizero3w`，ARM64，Armbian 26.11.3 / Debian 13，设备树 compatible 为 `xunlong,orangepi-zero3w`、`arm,sun60iw2p1`。

按用户要求，在编译机重新装配当前仓库并运行 `bash install.sh --pack`，随后上传包与校验文件，在目标板校验解压，运行 `bash ./install.sh --board orangepi-zero3w --servo-port /dev/ttyS0`（root，确认输入 y）。没有借用旧板上的运行配置或标定，没有操作 192.168.2.117。未执行初始化、策略启用、速度、技能或舵机控制指令，未重启板卡。

安装完成，Studio/Agent 可访问；**这不等同于机器人驱动链路已完成验收**。robotd 已安装但 inactive、disabled；安装器本身不负责启动它，本轮没有额外启动。

## 组件准备和包

- 构建机：`qing@192.168.2.110`。
- 隔离工作区：`/home/qing/orangepi-pack-20261201.LzLmQU`。
- 源码包含当前 Device Image、Agent、Studio、Device Drivers、fanctl；robotd 使用 r27 ARM64 交付目录，其源文件摘要与本机当前 robotd 源码逐项一致。
- 通过 `tools/assemble-components.sh` 重新装配并生成组件锁，不修改本机仓库的默认锁文件。
- 板卡相关 29 项 unittest 通过。
- 执行 `bash install.sh --pack` 生成完整包，而非只传源码或补丁。
- 文件名：`zelux-duck-1.0.0-arm64.tar.gz`，版本名来自当前 Device Image VERSION=1.0.0，不代表使用旧源码。
- SHA256：`faabffbdf9e9741dec2287e2daa042467ebedc1bb4198e088e30cad53201c2fe`。
- robotd：`0.15.0+hd1910.walk.v2.20261201.r27` / API44；组件 manifest SHA256：`e7dff5e2dc2deaf870b5677ce4b56c1ef28bbd719a1f861056a56f9da6554d49`。
- 模型组件锁为 `policies: none`，未下载官方模型或选用旧机器模型。
- 新板上传包与本地包 SHA256 一致，安装后 robotd 全部文件通过组件摘要核对。

包和日志已保存到工作区 `zelux-device-image/dist/orangepi-zero3w-20261201/`。

## 目标路径及配置

- 上传文件：`/home/microduck/zelux-duck-1.0.0-arm64.tar.gz` 及 `.sha256`。
- 解压目录：`/home/microduck/zelux-install-20261201/zelux-duck-1.0.0`。
- 安装备份：`/var/lib/zelux/backup/20261201-162117`。
- Agent/Studio：`/opt/zelux/current -> /opt/zelux/releases/1.0.0`，Agent 自报1.7.0。
- robotd：`/opt/robot/daemon/current -> /opt/robot/daemon/releases/0.15.0+hd1910.walk.v2.20261201.r27`。
- `/etc/zelux/board.json`：id=orangepi-zero3w，status=manual，servo_port=/dev/ttyS0，i2c_bus=null，pwm_setup=null。
- 实际 Agent 环境：ZELUX_MODE=linux、ZELUX_BOARD_ID=orangepi-zero3w、ZELUX_SERVO_PORT=/dev/ttyS0、ZELUX_SERVO_BAUD=1000000、ZELUX_I2C_BUS=-1。
- robotd 配置 `[bus].port=/dev/ttyS0`；其他字段仍为组件默认模板，未导入旧机器人 Feetech/IMU/关节标定。

## 安装中遇到的问题和处理

1. 新系统缺 pip/venv，首次依赖安装退化为发行版包，但先前失败创建的 venv 仍被启动器优先选中，导致找不到 fastapi/uvicorn。
   - 安装 python3-pip、python3-venv。
   - 用 `/opt/zelux/venv/bin/python -m ensurepip --upgrade` 修复不完整 venv，再运行 `zelux-deps`。
   - 依赖检查通过，重启 zeluxd 后 HTTP 正常；没有修改业务源码。
2. firstboot.service 位于 zeluxd 前，同时脚本阻塞等待 `systemctl restart zeluxd`，造成启动等待。
   - 确认 `/var/lib/zelux/.initialized` 已落盘后停止这次 firstboot 服务，解除等待。
   - 未改 firstboot 源码；此启动依赖问题仍需后续代码修复。
3. 用户指定的默认安装包含 firstboot，它尝试扩容根分区。
   - 日志表明磁盘分区表已从原29.4GiB范围扩展到29.7GiB范围，但内核忙未重新读表，resize2fs 本轮未扩大文件系统，运行时仍显示原约29G。
   - 本轮未重启，不把扩容视为完成；备份和日志保留。
4. hostnamectl 尝试写主机名失败，主机名仍为 orangepizero3w；未强制覆盖。
5. 板上无 NetworkManager，安装器跳过其热点设置；原有 SSH/IP 连接保持可用。

## 最终只读检查

| 项目 | 结果 |
| --- | --- |
| Studio首页 | HTTP200，http://192.168.2.111:8000 |
| /api/health | `{"ok":true,"version":"1.7.0","mode":"linux"}` |
| zeluxd | active、enabled，PID11693，NRestarts=0 |
| zelux-fand | active、enabled，0个风扇实例，无实际PWM输出 |
| zelux-pwm-setupd | active、enabled，但 Orange Pi 没有受支持 PWM 档案 |
| robotd | 已安装，inactive、disabled，没有启动 |
| /dev/ttyS0 | 存在，getty 已 masked，fuser 无占用 |
| 系统控制台 | tty1，cmdline 无 ttyS0 console/earlycon |
| I²C / PWM | 默认不启用未验证板卡外设 |

机器人健康、IMU、舵机反馈和模型离线推理未验收：robotd 未运行且没有为新板选择/标定这些硬件与模型。配置中 `policy.enabled=true` 只是模板中的模型加载开关，不能据此声称实时策略正在运行。

## 后续范围

先确认本板连接的舵机协议/型号、实际 IMU 型号及安装方向，建立本机硬件配置；核对电气接线和支撑条件后再单独启动 robotd 做只读反馈检查。Orange Pi 风扇PWM、测速和真实动作模型测试仍未完成。本轮未做运动测试、未自动开启策略。
