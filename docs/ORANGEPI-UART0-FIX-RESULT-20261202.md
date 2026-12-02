# UART0 修复执行记录：等待设备恢复网络

目标：microduck@192.168.2.111，Orange Pi Zero 3W。日期：2026-12-02，UTC+08。

## 执行依据与现场确认

按 ORANGEPI-UART0-FIX-20261202.md 的单文件工具入口执行，不另用安装器重复准备。
用户已明确确认现场舵机电源断开；已提醒其保持断电直至重启验收完成。

## 已完成与已发起

- 已核实 ARM64 和 Orange Pi Zero 3W 身份。
- dtc、fdtoverlay、fdtget 均位于 /usr/bin，基础 DTB 存在。
- 上传最新版 `~/prepare-orangepi-uart.py`，本机/目标 SHA256 均为 `97fb0c81c65222b9c60d5c62fcd90b03aed7794969d530ee6996395a21ded0b3`。
- 旧脚本保留为 `~/prepare-orangepi-uart.py.before-20261202-uartfix`。
- 现场确认前仅运行预览，无系统变更。
- 确认后记录服务/boot ID，并执行 `sudo systemctl stop robotd.service`；随后预览成功。
- 已发起 `sudo python3 ~/prepare-orangepi-uart.py --apply --servo-power-disconnected --reboot`，输出重定向 `~/uart0-fix-20261202/apply.log`。
- SSH 随后被远端关闭，之后多次重连超时。不能仅凭断连宣称 apply 完整成功或新系统已启动。

## 当前未通过/未完成的验收

- 从开发电脑和 Linux 构建机 .110 均无法 ping/SSH 到 .111；.110 邻居表由旧 MAC `90:21:4a:98:07:e5` 的缓存转为 FAILED。
- 截至 16:14 后的重试，尚未读回 `sudo zelux-board-init --status`。
- 因而 status=verified、ready_for_servo=true、三项引脚/时钟检查和 48MHz 时钟均 **未确认**。
- 蓝牙、原风扇 PWM、启动服务及实际主控 IP 尚未完成重启后检查。
- 没有初始化、策略启用、运动测试、验证绕过、UART1 切换或回退操作。

## 日志与备份位置

远端 `~/uart0-fix-20261202/` 已用于记录 robotd-before.txt、boot-before.txt 和 apply.log。
首次非特权读取 /etc/robot/robotd.toml 的摘要被权限拒绝，config-before.sha256 不可作为有效配置备份；修复工具本身不修改该配置。
启动环境事务备份的确切路径须待重连后从 `/var/lib/zelux/board-init/state.json` 或 apply.log 读取，不猜造时间戳。

## 恢复访问后的下一步

1. 保持舵机电源断开，确认主控启动状态与路由器中的实际 IP；必要时请现场提供 HDMI/调试控制台启动输出。
2. 重连后读取 apply.log、board-init 状态和验证服务 journal，再判断失败阶段。
3. 如验收失败，保留证据，不删检查、不强行标记 verified；按原文档比较备份后决定定向回退。
4. UART 准备验收不等同舵机通信验收。未获新的上电测试安排前不恢复舵机电源、不初始化。
