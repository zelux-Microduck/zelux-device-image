# Orange Pi Zero 3W + RPI Robot HAT 接入

## 当前状态

公共运行时已经在瑞莎 Zero 3W 上由用户实机确认正常。Orange Pi 当前为 manual UART 接入，
本页记录 HAT 已核实的连接以及继续适配需要的设备证据，不代表已完成 Orange Pi 验收。
不能只因排针外形相同，就假定电源、UART、PWM 和 GPIO 兼容。

## HAT 证据

本地硬件工程是 `elec_RPI_Robot_HAT`。README 列出了 A1/B1/C1/D1；当前工作
原理图的 IMU 为 LSM6DSV16XTR，与 README 的 D1 描述相符。实际焊接板版本仍需确认。
使用 KiCad 的 `sch export netlist --format kicadxml` 从顶层原理图导出网表，
核实以下连接。物理脚号从 J4 排针编号读取，不使用丝印上的 Raspberry Pi BCM 数字
作为 Orange Pi 的 GPIO 数字。

| 功能 | J4 物理脚 | HAT 路由 | 证据边界 |
| --- | --- | --- | --- |
| 舵机 UART TX | 8 | IO_14 → U7/U8 发送侧 | 需要目标板同一物理脚可输出 UART TX |
| 舵机 UART RX | 10 | IO_15 → U5 接收侧 | 需要与 TX 配对的同一个 UART |
| 现用风扇 PWM | 21 | IO_09 → J7.4 | 现用配置指定 PWM；原理图仅证明连线 |
| 现用风扇测速 | 24 | IO_08 → J7.3 | 现用配置指定测速；不是 GPIO150 的跨板保证 |
| J7 电源 | — | J7.2 = +3V3；J7.1 = GND | 不能把这里当作 5V 风扇电源 |
| J6 风扇调速 | 7 | J6.3 → PB4 | 与 J7.4 共用 PWM0 的第 0 通道 |
| J6 风扇测速 | 29 | J6.4 → PE12 | GPIO 输入，默认 10 kΩ 上拉到 3.3 V |
| 板卡 5V 电源 | 2、4 | HAT +5V | 必须核实目标板供电/反向供电约束 |
| 主控侧 3.3V | 1、17 | HAT +3V3 | 不得接入 5V 信号 |

J13/J14 是舵机 TTL 接口；其电池电源不等于 GPIO 的逻辑电压。
HAT 的收发电路不要求凭空新增主控方向控制 GPIO。
J7 原本是扩展连接器，不是原理图定义的完整风扇驱动电路；风扇的实际供电、
驱动/转接电路、测速上拉电压还需要与现场一致。
机器可读的连接约束保存在 `profiles/hats/rpi-robot-hat.json`，仅作接线依据，
不会启用硬件或授权任何设备树写入。

## 先收集目标板信息

2026-12-01 收到的现场采集确认：板卡 compatible 为
`xunlong,orangepi-zero3w` / `arm,sun60iw2p1`，系统为 Armbian 26.11.3
trixie，内核为 `6.6.98-vendor-sun60iw2`，启动 DTB 为
`allwinner/sun60i-a733-orangepi-zero3w.dtb`。目前仅注册 ttyS0/ttyS1，
其中 `console=ttyS0,115200` 已使用 ttyS0。后续用户提供的排针图和原理图确认
物理 8/10 脚为 PB9/PB10、UART0，配合 serial0 的实际设备节点可选择 `/dev/ttyS0`。
三个 PWM 控制器分别位于 2527000/2528000/7023000，每个暴露 10 个通道，
不代表物理 21 脚已配置 PWM。GPIO 的 sysfs base 也不能当成字符设备 line offset。
档案现为 manual，默认串口 `/dev/ttyS0`；不自动识别安装，不启用 PWM。

### 串口控制台释放

现已提供自动化准备与重启后验收，完整用法见[板卡初始化自动化](board-initialization.md)。
以下流程替代此前分别 mask getty、重启和四条检查命令的人工步骤。
先保持 SSH 可用，断开舵机电源，不通过待释放的串口操作。不要执行初始化、上力或运动测试。
从新版安装包的解压目录预览：

```bash
bash install.sh --prepare-board --dry-run
```

工具要求实际板卡身份、DTB 和 overlay_prefix 匹配；检查 boot.scr 的 U-Boot
头部/数据 CRC 及其脚本与 boot.cmd 一致，并确认脚本支持 console/earlycon 参数。
不识别的启动链、串口 extraargs 覆盖、重复配置键均拒绝猜测写入。
预览不写文件；通过后显式应用并允许必要的重启：

```bash
sudo bash install.sh --prepare-board --servo-power-disconnected --reboot
```

工具会备份启动环境、保存服务原状态，停止并持久屏蔽串口登录服务，注册开机验证任务。
修改 console=display、earlycon=off，并追加独立的 UART0 PB9/PB10 用户 overlay；
保留现有 PWM overlay，不改 boot.cmd、boot.scr、基础 DTB、模型或标定。
只有明确给 --reboot 且确实需要重启时才重启。未通过准备检查则停止并保存失败阶段。
也可直接复制新版单文件工具，在尚未安装运行时时完成相同操作：

```bash
sudo python3 ~/prepare-orangepi-uart.py --apply --servo-power-disconnected --reboot
```

重启后系统会自动核对内核参数、活动控制台、getty mask、UART 占用、
PB9/PB10 的真实 pinmux 和 48MHz UART 时钟并保存结果。
重连 SSH 后只需查看报告，不需要逐条手工验证：

```bash
sudo zelux-board-init --status
```

验收条件：status=verified，verification.ready_for_servo=true。
这只能证明 Linux UART 准备完成，不能证明舵机通讯成功或 boot0/U-Boot 不再输出 UART 日志；
首次重启时必须断开舵机电源。永久抑制早期固件日志需要另行验证启动固件，不盲改固件。

释放并验收后，新装公共运行时可显式选择：

```bash
sudo ./install.sh --board orangepi-zero3w --servo-port /dev/ttyS0
```

安装包必须包含本次更新；该命令不是运动验收。已有 generic-linux/其他板卡标记或旧串口
配置时，安装器仍拒绝跨板/覆盖接线，不删除原有配置来绕过检查。
如需恢复启动环境，用工具实际输出的备份路径恢复 armbianEnv.txt；getty 的恢复应依据操作前
状态处理，不能一律 enable。工具不擅自恢复服务，默认也不申请重启。

### J6 风扇接线

D1 默认焊接 R18/R19、留空 R16/R17 时，J6 从 1 脚至 4 脚依次为 GND、3.3 V、PWM、FG。
从 J7 改接 J6 时对调线束的第 3、4 脚，核对风扇和转接板所需的供电电压。
J6.3 和 J7.4 共用同一硬件 PWM 通道，每次可启用其中一个接口。

在 Studio 的「风扇接口配置」选择 J6，预览并应用 J6 的设备树配置。
若已有 J7 风扇实例，先禁用、解绑并释放该实例占用的 PWM 通道，再进行切换。
重启后选中「使用所选接口的 FG 测速」，按风扇规格确认 PWM 极性和每转脉冲数，绑定并启用实例。
PE12 用作测速后可保留 PE0 供摄像头使用。

2026-12-09 在 Orange Pi Zero 3W、D1 和内核 `6.6.98-vendor-sun60iw2` 上实测。沿用该风扇的 25 kHz、反向调速和每转 2 脉冲设置，Studio 将目标从 80% 降到 40% 再升回 80%，FG 在稳定后分别报约 20,900、12,700、20,800 RPM。交回原温控曲线后，60% 档约 17,000 RPM。这些读数对应本次测试的风扇。

### J7 风扇接线的源码核对

用户图纸确认物理 21 脚是 PE3，物理 24 脚是 PE0。简图未列出 PE3 的 PWM，
但厂商内核 `bsp/drivers/pinctrl/pinctrl-sun60iw2.c` 的非 FPGA 引脚表中，PE3
包含 function `pwm0_0`；因此不能仅凭简图断言原接线不支持硬件 PWM。
默认板卡 DTS 的 pwm0_0 引脚组选择的是 PB4（物理 7 脚），且通道 disabled，
所以直接启用现成 pwm0_0 配置会落到错误排针。HAT 接线保持 21/24 时应验证独立的
PE3 引脚组及 channel 0 配置，而不是照搬 PB4 配置或瑞莎 overlay。
PE0 测速需要确认 gpiochip/line 编号和上拉电压；当前不下发固定 GPIO 数字。

新版采集器增加了 vendor 内核 `pwm0@…` / `s_pwm0@…` 通道节点的识别。
原输出只显示控制器、遗漏通道级 pinctrl，不能据此认为不存在引脚配置。
2026-12-02 实机证明，厂商 DTS 中 UART0 的空 pins 数组不能作为可用保证：
Linux 未建立 UART0 引脚映射，1Mbps 同时触发 24MHz 时钟超出驱动允许范围的告警。
因此自动初始化现在显式安装 `sun60i-a733-uart0-pb9-pb10-r2` 用户 overlay，
使用非 FPGA 引脚表中的 PB9/PB10 UART0 功能，并在 CCU 提供者初始化阶段
将共享 APB-UART 选择为 PLL_PERI0_480M / 10 = 48MHz，早于 UART 消费者读取时钟。
r1 实机仅引脚通过，CCU assigned 配置存在但运行频率仍为 24MHz。
r2 增加 UART0/UART1 的 clock-frequency 属性，使用厂商驱动的显式频率请求入口；
尚待实机验证，不宣称该入口已解决时钟问题。
48MHz 对 1Mbps 和蓝牙 1.5Mbps 有整数分频，但这不代替实机蓝牙回归。
UART1～UART6 共用该父时钟，不做运行时热切换；其他板卡不应用此配置。
旧版仅释放 console 的 verified 记录不能代表新验收通过，需重新执行准备和重启验证。
工具先用 dtc/fdtoverlay/fdtget 对已安装基础 DTB 做离线编译、合并和校验；
未知 CCU、已有 CCU assigned-clock 配置、不同的同名 overlay 或缺失符号均拒绝覆盖。
详细部署、检查和回退边界见 [UART0 修复验收](ORANGEPI-UART0-FIX-20261202.md)。

上游核对来源（非目标板运行内核源码的同版本保证）：

- `https://github.com/armbian/build/blob/283b6cd90446bda4a21c069ebbd8e459d5463a19/config/bootscripts/boot-sun60iw2.cmd`
- `https://github.com/orangepi-xunlong/linux-orangepi/blob/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/bsp/drivers/pinctrl/pinctrl-sun60iw2.c`
- `https://github.com/orangepi-xunlong/linux-orangepi/blob/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/arch/arm64/boot/dts/allwinner/sun60i-a733-orangepi-zero3w.dts`

在 Orange Pi 的原生系统上执行（脚本可单独复制，不需要安装整个运行时）：

```bash
python3 tools/collect-board-info.py
```

把输出提供给适配人员。脚本只读取 model/compatible、内核和系统版本、设备树
aliases、已注册 UART/PWM/GPIO/I²C 元数据及启动配置中的白名单字段。
不打开串口，不扫描 I²C，不请求 GPIO，不 export PWM，不写启动文件，不启动服务，
不调用初始化、上力或策略接口。通常无需 sudo；不可读字段会留空。
输出只能说明当前内核暴露了什么，不能单独证明排针复用和电气兼容。

新版脚本还输出 `device_tree_pinmux`，包括 UART/PWM 节点 status、
pinctrl 状态引用解析后的 pins/function，以及是否存在 Bluetooth 子节点。
无法解析的 phandle 和损坏的 cell 会显式保留，不猜测引脚。
请用新版脚本重新采集；这些 SoC 引脚仍需与板卡物理排针图核对。

还需要目标板的准确版本、当前系统镜像来源及对应 40 针引脚图，确认 8/10、21/24
实际接到哪些 SoC 引脚。如果 21 脚不支持硬件 PWM，必须选择经验证的替代接线或
独立控制器，不能通过套用瑞莎 overlay 解决。

## 有证据后完成的软件适配

2026-12-01 收尾实现已加入 PE3 overlay、板卡隔离的服务/Agent/Studio 风扇链路和
配置迁移工具。以下为硬件核验清单；当前代码使用方法见
[适配收尾与验收](orangepi-closeout.md)，不能将源码核对当作实机通过。

1. 依据设备树 compatible 和排针对照确定 UART 设备、启用方式；排除串口控制台占用。
2. 核实 HAT 供电和电平后，只读检查舵机反馈；保持 robotd 独占串口和现有协议。
3. 确定 PWM 控制器地址、channel、物理脚 pinmux 与所需 overlay；不固定 pwmchip 序号。
4. 确定测速对应 gpiochip 与 line offset、驱动 API 和上拉电压，不能沿用瑞莎全局 GPIO150。
5. 为已核实内核/启动链新增独立受限 PWM 实现和测试，不扩大现有瑞莎助手的权限。
6. 填入 Orange Pi 档案，增加匹配与拒绝用例；保留瑞莎回归测试。
7. 先验收维护接管/交还/卸力和散热，再做初始化与运动测试。

未完成整机验证前不升级 `orangepi-zero3w` 为 supported，不自动加载瑞莎 WiFi/DTB/PWM 配置。
如果使用 generic-linux 做串口接入，也必须先完成接线和设备节点确认；该入口目前没有
Orange Pi 风扇自动配置，不能当成完整适配交付。

## 本次验证边界

2026-12-01 在 Linux 编译机的隔离目录 `/tmp/zelux-opi-tests.H8T9Qh` 执行本仓库
unittest discover：62 项中 60 项通过，2 项真实 dtc 编译测试因未安装 dtc 跳过。
包括板卡选择、UART 控制台预检、启动环境备份/拒绝路径、离线包和原瑞莎 PWM 回归。
Windows 上板卡测试 29 项及离线包测试 1 项通过；Linux payload 编码、bash 语法和
diff 空白检查通过。这些是软件回归，不等于 Orange Pi 上真实 UART/PWM/测速验收。
未在 Orange Pi 上禁用服务、改启动配置、重启或执行任何运动。
