# 公共机器人运行时与板卡配置

## 边界与当前交付

2026-12-01 的首启修复、Orange Pi 风扇实现、迁移工具与验收入口见
[适配收尾与验收](orangepi-closeout.md)。Orange Pi 继续保留 manual，尚未完成实机验收。
本轮 D1/J7 分层、主控自动识别和新 Studio 入口见[HAT 实现与使用](hat-layer-implementation.md)。

Agent、Studio、robotd/robotctl、风扇服务和策略包属于公共运行时。板卡档案只决定
本机串口、可选 I²C、板卡身份和允许使用的板级实现。robotd 始终独占舵机总线，
网页控制权、运动策略、卸力和维护会话不因更换主控而改变。

板卡档案由 Device Image 仓库维护，源文件位于 `profiles/boards/*.json`：

| ID | 状态 | 默认配置与限制 |
| --- | --- | --- |
| `radxa-zero3w` | supported | 保留现有 UART/I²C 默认值；PWM 设置仍受原有内核、启动链和物理板卡检查限制 |
| `generic-linux` | manual | ARM64 Linux；必须明确串口；默认禁用本地 I²C 探测；没有自动 PWM/设备树配置 |
| `orangepi-zero3w` | manual | HAT 8/10 脚使用 UART0 `/dev/ttyS0`；必须先释放控制台；I²C 默认禁用，风扇配置待实机验证 |

`generic-linux` 仅保留历史兼容与离线档案开发用途，不再作为未知真机的安装回退。
Orange Pi 已核对板卡身份和 HAT UART 引脚，但尚需完成串口、散热和电气连接实机验证，
才能升级为 supported。自动检测可以识别 Orange Pi；manual 表示验收未完成，不是让用户选择型号。

## 配置与优先级

- `/usr/share/zelux/boards/`：安装的板卡档案目录。
- `/etc/zelux/board.json`：实际选择及解析后的默认接线设置；归 root 管理。
- `/etc/zelux/zelux.toml`：现有 Agent、网络、风扇配置；升级不覆盖。
- `/etc/robot/robotd.toml`：现有策略、舵机映射、方向、限位和 IMU 标定；升级不覆盖。
- `/usr/local/lib/zelux/board_profile.py`：校验、只读预检、首次生成与启动环境转换。

真机安装从实际设备树自动识别主控，并核对既有 board.json；身份不一致则拒绝新配置。
未知板卡、读取失败或歧义均拒绝安装硬件配置，不能通过 generic-linux 或手选型号放行。
旧 `--board` 仅兼容为预期身份断言；不能从主机名推断板卡。
凡配置了 compatible 的档案，真机安装均校验设备树身份，并拒绝已知的不兼容变体。
安装预检和已选板卡的 Agent 启动还会读取内核命令行及活动控制台；所选串口被用作
系统控制台时拒绝接入。UART0 同时检查 earlycon/earlyprintk；不自动修改启动文件。
该检查不能替代人工确认 getty、Bluetooth 或其他串口占用进程已退出。

已存在的串口和 I²C 配置优先保留；Agent 与 robotd 串口不一致、要求覆盖本机接线、
或试图更换已选择的板卡，均预检拒绝。此功能不是跨板自动迁移工具。
新装时只改模板的串口和 I²C 字段，不改舵机协议、方向、左右腿映射、标定或模型。
生成的 udev 规则只授予所选串口与已配置 I²C 权限，不携带固定 ttyS2/i2c-3 规则。
稳定的 `/dev/serial/by-id/…` 路径也可使用；这类设备的原生权限应由目标系统核实。

## 使用

查看档案（无需 root，无需准备二进制组件）：

```bash
./install.sh --list-boards
```

已有瑞莎设备升级：

```bash
sudo ./install.sh --board auto
```

在已提供档案的主控原生 ARM64 Linux 上接入公共运行时：

```bash
# 主控自动识别；下面仅是经现场核实后覆盖默认接线的示例，不是型号选择。
sudo ./install.sh --servo-port /dev/ttyUSB0 \
  --no-firstboot --no-restart

# 确认确实连接了本地 I²C 外设时，首次安装可显式增加：
# --i2c-bus 1
```

安装前仍须通过原有流程安全停机、停止 robotd；安装器不会替用户做卸力或运动操作。
`--no-restart` 不会启动此次安装的服务，但安装器仍会执行原有服务 enable 流程。
`--no-firstboot` 仅跳过此次手动首启执行；如需禁止后续开机首启，必须另外管理对应单元。
预检通过并不意味着可以直接测试行走。先核实 UART 无串口控制台占用、权限、电平和
半双工转换电路；再做依赖、只读反馈、维护卸力和模型离线预检。

离线包为公共包，不绑定某一张板：

```bash
./install.sh --pack
sudo ./install.sh --offline zelux-duck-<version>-arm64.tar.gz \
  --servo-port /dev/ttyUSB0 --no-firstboot --no-restart
```

开发者只在临时 rootfs 中生成静态目标配置、不安装软件或启动服务（不是识别真机）：

```bash
python3 overlay/usr/local/lib/zelux/board_profile.py \
  --profiles profiles/boards --root /path/to/staged-root \
  --board generic-linux --servo-port /dev/ttyUSB0

# 上述命令只输出预检结果。需要首次生成时增加：
# --apply --agent-template overlay/etc/zelux/zelux.toml \
# --robot-template /path/to/verified-component/config/robotd.toml
```

工具不会开启 UART、修改 pinmux、安装驱动、执行 sudo、启动服务或调用运动接口。
初装模板必须来自已验证的运行时组件。单独运行工具不具备安装器的文件备份回滚事务。

## 运行与硬件能力

有板卡选择文件时，启动器生成 `ZELUX_MODE=linux`、板卡身份及接线环境变量。
无选择文件的历史安装保留旧 radxa 模式；已有模拟模式不变。Linux HAL 复用现有
Linux 设备适配器和 robotd IPC，不复制整套业务逻辑；历史 Radxa 类名和驱动 ID
暂作为兼容接口保留，不能据此推断真实板卡或修改引脚。

未配置 I²C 时使用 -1 表示禁用，不构造、扫描本地 IMU/ToF 驱动；总线上的 qingmu-a1
仍由 robotd 管理，不受本地 I²C 禁用影响。通用模式不预设风扇实例，缺失设备显示不可用，
硬件模式构造失败不会伪装成模拟成功。硬件页及系统信息报告实际检测的板卡；
HAL 的历史板卡环境字段是兼容信息，不能用来授权引脚变更。

PWM 配置助手只允许档案明确选择的板级实现，并继续验证物理设备树和内核。
generic/pending 档案不能借用瑞莎 PWM 映射；首启的瑞莎 WiFi 模块加载和 DTB 切换
也被板卡能力隔离。通用模式目前不提供新主控的自动 PWM 接入。

## 整盘镜像边界

现有 `build-image.sh` 和 `build-from-armbian.sh` 仍是瑞莎分区/启动链构建器。
它们会写入瑞莎板卡选择并携带公共档案，且拒绝其他 `ZELUX_BOARD` 值。
这次没有把瑞莎 bootloader、DTB、分区布局或 WiFi 固件当作跨板通用组件。
其他主控先采用其原生镜像和通用增量安装；后续再单独实现该板的镜像构建入口。

## 新增 supported 板卡

1. 使用新的板卡 ID，验证原生系统启动链与 ARM64 运行库。
2. 填写准确的 compatible、已核实的串口/I²C 默认值，不复制其他板的值。
3. 如需 PWM 自动设置，先新增独立、受限的实现和测试，再增加 schema 允许的 backend。
4. 完成只读总线、维护接管/交还/卸力、50Hz 控制、温度和反馈恢复测试。
5. 最后做动作验收；通过后修改档案状态并记录硬件/内核版本。

板卡切换不等于机器人配置重置，也不等于模型或舵机 EEPROM 迁移。

## 本次验证

- Device Image：Linux 编译机独立临时目录执行 49 项单元测试，47 项通过；
  2 项需要真实 dtc 的测试因编译机未安装该工具而跳过。包含离线包、档案生成、
  升级不覆盖、配置矛盾拒绝、启动环境和受限 PWM 助手测试。
- Device Agent：302 项测试，300 项通过、2 项跳过；另有通用 Linux 模式的
  禁止模拟回退、未配置设备不探测、摇杆不隐式启用策略、控制权隔离回归测试。
- Studio：12 个测试脚本全部通过，包含手柄、舵机、IMU 和风扇页面。
- 安装器、两个整盘构建脚本和首启脚本通过 `bash -n`；三个仓库通过 `git diff --check`。

以上是代码、临时 rootfs 与打包验证，不是新板卡实机验收。未在机器人上执行安装、
服务重启、初始化、上力、策略启用或运动测试，也未生成新的正式发布包。
