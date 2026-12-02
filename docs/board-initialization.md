# 板卡初始化自动化

## 范围

当前实现 Orange Pi Zero 3W / sun60iw2 Armbian 的 UART0 控制台释放闭环。
不是 robot.init，不初始化舵机、不启动/enable robotd、不启用模型，也不修改分区、
主机名、网络、PWM、I²C 或机器人标定。公共运行时的首启、依赖环境及风扇适配仍属独立任务。

不能由软件验证“舵机电源已经物理断开”。操作者必须确认这一事实，使用
`--servo-power-disconnected` 明确确认；脚本不会以串口无应答代替断电确认。
SSH 或本机 HDMI 终端应保持可用，不通过 UART0 串口终端执行准备。

## 新板的一条准备命令

解压包含本次代码的安装包，进入解压目录；预览无需 root、无需组件安装：

```bash
bash install.sh --prepare-board --dry-run
```

确认舵机电源已断开后执行：

```bash
sudo bash install.sh --prepare-board --servo-power-disconnected --reboot
```

这一模式在普通安装预检之前独立执行，无需 Agent/robotd 已安装。
工具也可以单文件复制运行，不需要手工复制 unit、mask getty 或输入多条检查命令：

```bash
sudo python3 ~/prepare-orangepi-uart.py --apply --servo-power-disconnected --reboot
```

两者为同一实现，选择其中一个即可。必须使用新版脚本，旧版的 --apply 只改启动环境，
不包含完整自动化。未给 --reboot 时只准备、不重启；给出后也只有 pending_reboot 状态才会
申请重启，当前已通过检查的设备不重复重启。重启会断开 SSH，脚本不负责远程客户端重连。

## 自动执行的步骤

1. 核验板卡身份、启动 DTB、boot.scr CRC 与 boot.cmd 一致性及 console 参数支持。
2. 确认 robotd 已停止，UART0 没有 getty 之外的占用者；不自动停止 robotd、不杀其他进程。
3. 保存启动环境原文、两个 getty 的原状态，以及将覆盖的本工具/验证单元版本。
4. 安装 root 管理的 `/usr/local/sbin/zelux-board-init` 与开机验证服务。
   不从用户 home 目录以 root 身份执行开机脚本。
5. 使用 dtc/fdtoverlay/fdtget 在临时目录对已安装基础 DTB 做 UART overlay 离线校验。
   在更新启动环境之前安装 `sun60i-a733-uart0-pb9-pb10-r2.dtbo`，补上 PB9/PB10 引脚，
   在 CCU 阶段配置共享 APB-UART 为 48MHz（兼顾 1Mbps 舵机与 1.5Mbps 蓝牙整数分频）。
   同时为 UART0/UART1 设置同一 clock-frequency=48000000，交由厂商 UART 驱动请求实际时钟。
   备份并原子写入 console=display、earlycon=off 和 user_overlays，保留风扇等现有 overlay。
   旧 UART r1 引用替换为 r2，旧文件保留，不覆盖不同内容的同名 r2 文件。
6. 停止并持久屏蔽 serial-getty@ttyS0.service、getty@ttyS0.service，再查询状态确认。
7. 检查当前运行状态，写入 verified 或 pending_reboot。明确给 --reboot 且需要重启时才申请。
8. 重启后，验证服务在 robotd/Agent 的启动顺序之前进行只读检查，自动保存最终结果。
   该服务本身不会启动或启用 robotd，也不会触发“验证失败就自动再重启”。

验证包含启动环境、内核 console/earlycon/earlyprintk、活动控制台、getty mask 与进程状态、
ttyS0 存在性及 fuser 占用检查，以及设备树引脚组、PB9/PB10 的实际 UART0 占用、
共享 APB-UART 和 UART0 的实际 48MHz 时钟。缺少命令、debugfs 数据不可读、
读取失败、不完整返回均不能当作通过。
目标系统需具备 Python3、systemd、fuser（psmisc）以及 device-tree-compiler
提供的 dtc/fdtoverlay/fdtget；脚本不隐式联网安装软件。

只确认 Linux 阶段 UART 准备完成；不会声称已关闭 boot0/U-Boot 日志，也不会改写启动固件。
`ready_for_servo=true` 仅代表这些 UART 检查通过，不代表真实舵机、IMU、散热或运动验收通过。

## 查看结果

重连 SSH 后不需要再逐项手工检查：

```bash
sudo zelux-board-init --status
```

正常结果为 `status=verified`，其中 `verification.ready_for_servo=true`。
也可以随时执行一条只读复检：

```bash
sudo zelux-board-init --verify
```

这会检查当前串口是否空闲。若 robotd 此时已经正常占用串口，uart_unoccupied=false
是当前占用事实，不应据此认为控制台重新出现；准备验收应在 robotd 尚未启动时完成。
已手工释放 console 的设备仍需补做 UART 引脚/时钟适配。更新工具后，
在 robotd 停止且舵机断电的前提下执行一次 --apply --servo-power-disconnected --reboot。
旧版 console-only 的 verified 状态会备份，不会免除新的硬件检查。

检查通过后再单独运行普通安装。准备命令不会在重启后隐式继续安装或执行运动。

## 持久状态与失败处理

- `/var/lib/zelux/board-init/state.json`：阶段、原始服务状态、备份路径、boot ID 和验证结果。
- `/var/lib/zelux/board-init/backups/<时间戳>/`：原启动环境及被更新的初始化工具/服务备份。
- `/boot/armbianEnv.txt.zelux-uart0-*.bak`：启动环境原子更新前的额外备份（确有改动时生成）。
- `zelux-board-init-verify.service` 的 journal：开机验证错误与结果。

状态流转为 preparing → pending_reboot → verified；无需重启时直接 verified。
准备出错写 failed，开机检查失败写 verification_failed；失败不会保留旧的“检查通过”结果。
有进程锁防止重复并发执行，默认预览不创建状态或锁文件。

失败立即停止，不申请重启。已完成的部分改动保留并记录，不盲目自动重新启用串口登录服务。
重复执行可继续未完成流程，但保留第一份备份与原服务状态；若发现流程外修改了启动环境，
则拒绝覆盖，要求先检查冲突。自定义 getty unit 或未知初始化文件也不强制覆盖。
这不是全系统事务回滚工具；恢复需依据备份和原服务状态操作，不一律 unmask/enable。

## 验证约束

本地测试通过假 systemd/fuser 验证完整流程，不执行真实 systemctl、reboot 或舵机操作。
测试覆盖确认缺失、活跃 robotd、未知占用、缺失服务、失败重试、重复备份保护、
重启后检查、旧成功结果失效、外部配置冲突和显式重启条件。
真实板卡上的开机验证服务仍须在更新部署后验收，不能将主机测试当作已完成设备重启验收。
