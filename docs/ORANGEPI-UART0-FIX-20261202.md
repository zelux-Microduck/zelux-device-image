# Orange Pi Zero 3W UART0 修复与验收

## r2：实机 CCU 配置未改变运行频率后的修正

首版部署后的实机报告显示：PB9/PB10 配置和 pinmux 已通过；运行中 CCU 的
assigned-clocks=46、parent=5、rate=48000000 均存在，但 clk_summary 的 APB-UART
仍挂在 sys24M 下，UART0 仍为 24MHz。所采内核日志没有明确的 reparent/set-rate
失败记录。因此尚不能确定首次 assigned 配置在哪个阶段未生效或是否被随后覆盖。
首版离线测试不能证明实际时钟设置成功。

r2 在保留 CCU assigned 配置的同时，为 UART0 和 UART1 同时添加
`clock-frequency = <48000000>`。厂商 `sunxi-uart-ng-core.c` 明确读取该属性，
在读取实际 mclk 频率与缓存 port->uartclk 之前，必要时对 mclk 的父时钟发起 rate 请求。
这不是伪造驱动看到的频率：驱动最终仍调用 clk_get_rate，开机验收也仍读取 clk_summary。
两个 UART 请求同一个共享频率，不改变 UART1 的启用状态、蓝牙引脚或流控。
真实时钟、串口通讯、蓝牙仍需重启后验收；r2 是尚未实机确认的修复候选。

新 artifact 名为 `sun60i-a733-uart0-pb9-pb10-r2.dtbo`。工具会在启动引用中
用 r2 替换首版名称，保留首版文件供回退；不会覆盖不同内容的同名 r2 文件。
首版 verification_failed 事务升级时备份旧状态，保留其原始备份路径。
新检查还要求 UART0/UART1 的 clock-frequency 属性存在，实际频率仍必须为 48MHz。

部署仍按下面步骤进行，只需上传最新单文件工具，不要使用旧副本。
不要通过改低舵机波特率、放宽验收或 debugfs/devmem 热改共享时钟绕过失败。

## 范围与证据

2026-12-02 设备为 Armbian 26.11.3 / 6.6.98-vendor-sun60iw2，
`xunlong,orangepi-zero3w`，HAT 舵机串口连接物理脚 8/10（PB9/PB10）。
实机 UART0 的 active/sleep 引脚组 `pins` 均为空；内核报告无有效 pinctrl 映射。
设置 1Mbps 时，驱动报告 24MHz 小于其要求的 31MHz；robotd 读取 ID20 收到零字节。
这些证据确认板级配置需要修复，不证明供电、舵机 ID 或接线不存在其他问题。

## 实现

- 单文件 `tools/prepare-orangepi-uart.py` 内嵌与仓库 r2 DTS 完全一致的 UART overlay。
- 保持 `/dev/ttyS0`、飞特协议、模型、舵机方向/中位/限位和 IMU 标定不变。
- 显式配置 UART0 active/sleep 引脚为 PB9/PB10。
- 在 CCU 时钟提供者阶段配置 APB-UART 为 PLL_PERI0_480M / 10 = 48MHz，
  避免等到 UART0 消费者启动后才更改 UART1 已缓存的速率。
  48MHz / 16 / 3 = 1Mbps；48MHz / 16 / 2 = 1.5Mbps。
  该父时钟共享给 UART0～UART6，蓝牙属于实机回归范围，不保证未经测试的其他波特率。
- 仅在下次启动应用设备树；不热改引脚、寄存器或时钟。
- `dtc` 编译、`fdtoverlay` 离线合并、`fdtget` 校验在修改系统文件前完成。
  基础 DTB 不写回；缺失符号、未知 CCU、已有 CCU assigned-clock 配置均拒绝。
- 原子安装 overlay 后才在 `user_overlays` 追加名称；保留现有风扇 overlay。
  已存在但内容不同的同名文件拒绝覆盖。备份启动环境、原服务状态和旧成功记录。
- 新开机验证要求引脚组、实际 pinmux、实际时钟、console/getty/占用检查全部通过。
  debugfs 不可读、空 pins、24MHz 等情况不再误报 ready。

## 部署步骤（供部署 Agent 使用）

本修复不需要重新编译 robotd，也不需要修改 `/etc/robot/robotd.toml`。
部署最新版单文件工具，或重新打包 image 仓库后使用 `install.sh --prepare-board`。
仅上传旧安装包或重新启动 robotd 不会安装这项修复。

1. 保持 SSH 可用；由现场人员确认**舵机电源已经断开**。部署 Agent 不得代替现场确认。
2. 记录 robotd 原状态，停止 robotd；不初始化、不启用策略、不进入 Studio 舵机维护会话。
3. 检查 `dtc`、`fdtoverlay`、`fdtget` 均可用（来自 device-tree-compiler）；
   基础 DTB 位于 `/boot/dtb/allwinner/sun60i-a733-orangepi-zero3w.dtb`。
   工具不会隐式 apt 安装依赖；缺失时先由部署流程补齐，不跳过预检。
4. 将新工具上传到 `~/prepare-orangepi-uart.py` 后预览，再显式应用：

```bash
python3 ~/prepare-orangepi-uart.py
sudo python3 ~/prepare-orangepi-uart.py --apply --servo-power-disconnected --reboot
```

或者在新版完整安装包中执行：

```bash
bash install.sh --prepare-board --dry-run
sudo bash install.sh --prepare-board --servo-power-disconnected --reboot
```

两种入口只选一种。工具拒绝 robotd 仍在运行或 UART 被其他进程占用的状态。
预览只展示计划；真正离线编译/合并预检在 apply 中、写入系统文件之前执行。
不自动开始运动，也不自动修改 robotd 的 enable 状态；若它原已自启，重启时仍可能
按系统既有配置在开机验证之后启动，因此舵机电源必须保持断开。

## 重启后验收

```bash
sudo zelux-board-init --status
```

要求新的检查记录为 `status=verified`，`verification.ready_for_servo=true`，
且 `uart_pin_groups_configured`、`uart_pinmux_applied`、`uart_driver_clock_requested`、
`uart_clock_configured` 全部为 true。
记录中的 `uart_hardware.clock_rates` 应为 `apb-uart=48000000`、`uart0=48000000`。
这只是 Linux UART 准备验收，**不是舵机通讯或运动验收**。

若失败：保持舵机断电，不做 init，保存状态报告与开机验证服务 journal。
不要通过修改验证结果、去掉引脚/时钟检查或盲切 UART1 继续。
排查蓝牙是否正常，以及现有风扇 PWM 是否仍可工作；离线测试仅证明相关设备树节点未被改写。

板级检查通过后再开展单独的有电通讯验收：支撑机器人，确认无驾驶会话，
给舵机上电并查看 robotd 日志；先确认启动寄存器检查通过，再讨论初始化和运动。
启动寄存器检查可能进行配置写入，因此不能宣称该阶段为纯只读。

## 失败与回退边界

准备出错不申请重启；阶段和备份路径保存在 `/var/lib/zelux/board-init/state.json`。
启动环境的原文备份位于报告的 `backup` 路径，原 getty 状态位于 `getty_before`。
回退应在舵机断电、robotd 停止时比较当前配置与备份，保留后来新增的其他配置，
撤销本 overlay 的启动引用并重启；不能一律覆盖整份环境或 unmask/enable getty。
不改基础 DTB，因此无需刷写固件。未完成实机通讯、蓝牙和风扇验收前，板卡仍为 manual。

## 源码依据

固定厂商提交 `2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f`：

- `bsp/drivers/pinctrl/pinctrl-sun60iw2.c`：非 FPGA 表 PB9/PB10 的 uart0 复用。
- `bsp/include/dt-bindings/clock/sun60iw2-ccu.h`：APB_UART=46、PLL_PERI0_480M=5。
- `bsp/drivers/clk/sunxi-ng/ccu-sun60iw2.c`：APB-UART 父时钟和分频器、共享 UART 门控。
- `bsp/drivers/uart/sunxi-uart-ng-core.c`：波特率时钟范围校验和初始化时缓存 uartclk。
- `arch/arm64/boot/dts/allwinner/sun60i-a733-orangepi-zero3w.dts`：原空引脚组。

仓库测试包含真实 dtc/fdtoverlay/fdtget 在合成 DTB 上的编译与合并测试，
以及假 systemd/设备树/debugfs 的流程测试。它们不代替目标设备的实际重启和通讯验收。

2026-12-02 首版在编译机隔离目录执行镜像仓库完整测试：133 项全部通过、无跳过；
r2 增加失败事务升级和驱动请求检查后复跑：135 项全部通过、无跳过，
其中包含真实设备树工具测试。测试依赖仅解压在隔离目录，未安装到编译机系统，
未连接舵机、未操作目标板服务或启动环境。
