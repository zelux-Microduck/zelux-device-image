# Orange Pi Zero 3W 适配收尾与验收

日期：2026-12-01。本文记录代码交付，不是设备已部署或实机已通过的声明。
Orange Pi 档案仍为 `manual`，不参与首次安装的自动选择。

## 实现范围

| 项目 | 代码行为 | 设备验证 |
| --- | --- | --- |
| 首启互相等待 | `Before=zeluxd` 的首启脚本只用 `systemctl --no-block restart` 排队，不在本单元内等待 Agent/HTTP | 待新镜像开机验收 |
| Python 环境 | 实际 import 与版本验证 FastAPI/Uvicorn/cryptography，并检查 WebSocket 后端；部分 venv 失败可选用通过验证的系统解释器；探测超时/非零退出不能视作成功 | 待新版安装包验证 |
| 增量/镜像分离 | 普通安装不执行扩容、hostname、系统口令、热点初始化；镜像构建写入授权标记，显式 `--image-firstboot` 才开放完整首启 | 待安装前后快照比对 |
| 风扇 | PE3 独立 overlay、板卡隔离的 setup helper、fanctl 动态控制器映射、Agent Linux HAL 和 Studio 接通 | 电气、PWM、FG、温控待验收 |
| 配置迁移 | 默认只预览；保留同一机器人的 robotd 配置/IMU 标定/软件方向/腿 ID 映射，策略强制关闭；不照搬旧风扇 GPIO | 待离线配置及实机只读核验 |
| 档案支持级别 | 保留 manual，无自动升 supported | 所有实机项目通过后另行提交 |

本次不修改 robotd 的策略、动作、舵机保护和控制算法。
风扇 driver ID `zelux.fan.radxa-pwm` 是历史兼容标识，仍用于公共 Linux sysfs/socket
实现；不代表在 Orange Pi 上使用 Radxa 的设备树或 GPIO。

## 普通安装与镜像首启

普通安装默认只安装运行时、依赖和服务，保留网络连接文件，不执行 `zelux-firstboot`。
`--no-firstboot` 保留为兼容参数；`--no-restart` 仍表示不重启 Agent。

完整镜像构建会创建 `/etc/zelux/image-firstboot.enabled`，首启 unit 和脚本均检查此标记。
只有明确需要把现有系统作为新镜像初始化时，才使用 `install.sh --image-firstboot`。
这会授权扩容、hostname、系统口令和热点兜底，**不是普通升级选项**。
依赖最后复检失败，不写 `.initialized` 完成标记。

UART 控制台准备是独立流程，见[初始化自动化](board-initialization.md)。普通安装和
配置迁移均不会隐式改 UART 控制台、重启板卡或开始运动。

## 风扇接线与启用

J7 的 PWM 接物理 21（PE3），FG 接物理 24（PE0）。J6 使用物理 7（PB4）调速、物理 29（PE12）测速。
两口使用同一 PWM 通道。换口须按目标接口接线并切换设备树。详见[J6 风扇接线](orangepi-zero3w-hat.md#j6-风扇接线)。
厂商 pinctrl 的非 FPGA PE3 表包含 mux4 `pwm0_0`，但默认 DTS 的引脚组是 PB4，
不能仅启用默认 PWM0 通道。`sun60i-a733-pwm0-pe3.dts` 只把 channel0 的 active/sleep
组映射到 PE3，不改变其他 PWM 通道，不自动创建风扇实例。

源码依据为 Orange Pi vendor Linux 提交 `2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f`：

- `bsp/drivers/pinctrl/pinctrl-sun60iw2.c`：PE3 的 `pwm0_0` 功能。
- `arch/arm64/boot/dts/allwinner/sun60iw2p1.dtsi`：PWM0 控制器 `0x02527000`、channel0 `0x02527010`。
- `arch/arm64/boot/dts/allwinner/sun60i-a733-orangepi-zero3w.dts`：默认 PB4 active/sleep 组。

这不是目标内核二进制与上游提交完全相同的保证。helper 还要求实际板卡 compatible、
6.6 vendor-sun60iw2 内核、Armbian 标记、准确 DTB/prefix、CRC 匹配的 boot.cmd/boot.scr，
以及存在匹配的设备树符号；不满足则拒绝自动改启动配置。

更新并重新装配 Agent/Studio/fan/image 后，在 Studio 风扇页：

1. 刷新引脚状态。选择 J6 对应的 `pin 7 · PWM0_PB4` 或 J7 对应的 `pin 21 · PWM0_PE3`。
2. 预览 overlay 改动，确认备份，再保存；此操作只写启动环境，不自动重启。
3. 舵机断电后按维护流程重启。刷新应为 `runtime_available`。
4. 添加风扇实例，选择该引脚；chip 由实际 PWM0 的 OF node 解析，不能假设永远 pwmchip0。
5. 根据风扇实测设置调速方向。原机器的反向设置不能自动套到未知实例。
6. 勾选 FG 后，系统根据 `2000000.pinctrl` 的 gpiochip base 加 PE12 的偏移 140（J6）或 PE0 的偏移 128（J7）解析测速资源。先确认 FG 电平和每转脉冲数。

`ready=true` 代表运行 DT/pinmux/controller 检查通过，不代表风扇转速、电气或散热已验收。
没有测速输入时不能把空 RPM 当作 0 RPM 或自检通过。

## 同一台机器人的配置迁移

先在旧控制器停用运动并保存一致的 rootfs 形状备份，至少包含：

```text
old-root/etc/robot/robotd.toml
old-root/etc/zelux/zelux.toml
old-root/var/lib/zelux/servo_calib.json  # 存在时
```

工具不通过 SSH 导出，也不复制登录口令、网络配置、模型二进制、风扇实例、
舵机调试草稿或中位撤销备份。硬件 EEPROM 中位属于舵机本身，不由迁移工具重写。
非默认 Agent state_dir 需显式导出/导入标定，工具拒绝静默漏迁移。
非串口 IMU 的迁移需另行明确目标板映射，本工具不会照搬旧板 I²C 接线。

在新主控已安装运行时、UART 控制台准备通过后，先预览：

```bash
sudo zelux-config-migrate --source-root /mnt/old-root --board orangepi-zero3w
```

确认是**同一台机器人更换主控**、保存当前配置、断开舵机电源，停止相关服务后才能应用：

```bash
sudo systemctl stop robotd zeluxd zelux-fand
sudo zelux-config-migrate --source-root /mnt/old-root --board orangepi-zero3w \
  --apply --same-robot --servo-power-disconnected
```

工具要求服务已停止，不会替你关闭正在运动的机器人。预览只输出文件摘要，不输出配置内口令。
原文件备份与 receipt 位于 `/var/lib/zelux/backup/board-migration-<时间>/`。
写失败尝试恢复本次已写文件，预览后被修改的目标拒绝覆盖。
target 现有风扇清单必须为空，不能在切换主控时继续使用旧 GPIO。

保留源 robotd 的策略路径不等于模型已安装。应用后必须核验目标模型、驱动版本、
离线配置兼容性与硬件反馈，再由部署流程显式恢复服务；工具不自动启动任何服务。
配置中的 `policy.enabled` 强制 false，运行中驾驶权限不迁移。

## 自动回归

Linux 上将六个仓库放在同一父目录，在 Device Image 仓库运行：

```bash
python3 tools/run-board-regression.py --require-dtc
```

需要 Python 测试依赖、Node、bash、dtc/fdtoverlay/fdtget。运行 fake systemd、临时
rootfs、DT/sysfs 和 socket 适配测试；真实 dtc 编译全部 overlay，并将 Orange Pi
overlay 应用到 vendor 结构夹具，验证 PE3 生效且其他通道不变。
不安装系统包、不控制服务、不写真实 PWM/舵机，不代替实机验收。

## supported 的实机验收门槛

以下均须在设备上有记录，任何一项缺失都保留 manual：

- 记录 PCB/HAT 版本、OS/内核/DTB、运行程序与模型哈希、配置备份。
- 新安装与增量升级各验证一次：无首启死锁；增量前后分区/hostname/网络/已有认证未变。
- UART0 在冷启动及重启后无 Linux console/getty/未知占用；记录固件阶段串口输出的限制。
- 舵机总线只读扫描、IMU 新鲜度/方向、全舵机卸力、维护交还后不自动上力通过。
- 风扇冷启动、0/30/60/100% 实测方向、FG、自动温控、配置持久化通过；无不明 pinmux 冲突。
- 同一机器人迁移后舵机 ID/镜像/方向/中位/IMU 标定核验通过，默认策略未启用。
- 在可靠供电、可急停和安全场地按阶段完成站立、停车、遥控与异常恢复；不在悬空情况下
  以闭环行走是否稳定作为唯一依据，不因单次能走就判整机通过。
- Radxa 原有安装/重启/风扇/手柄流程回归通过。

把原始日志、实测结果和验收人写入新验收报告，再单独提交档案的 `manual → supported`。
自动化测试结果、截图或本文件本身都不构成实机通过证明。
