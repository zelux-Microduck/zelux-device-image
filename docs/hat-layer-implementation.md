# D1 HAT 分层实现与使用

原 J7 实现记录日期：2026-12-01。下述“已实现”仅指原 J7 范围。
2026-12-02 扩充四接口档案，J5/J6/J8 的设备绑定尚未完成，详见文末补充。

## D1 板载扬声器

D1 v3 档案声明 AIC3104、PAM8406D、I²C 地址及固定 I²S 引脚。Orange Pi Zero 3W
在已应用 D1 标准挂载、系统已有 `aic3104` ALSA 声卡且 `amixer` /`aplay` 可用时，
可在 Studio 的「系统 → HAT 扩展板 → 板载扬声器」查看状态、设置音量、静音和播放测试音。
Agent 使用现有 `zelux` 用户的音频设备权限，控制仅针对运行时 ALSA 状态。音量 0 关闭
Line 输出，保留 PCM 音量。调高 PCM 音量保留当前静音状态。

试音、音乐技能和 Agent 的 TTS 都从已挂载 D1 的 J1 播放。挂载后若仍在准备驱动或声卡不可用，
播放会返回原因。卸下 HAT 并应用新的拓扑后，下一次音乐或 TTS 播放恢复系统默认输出。
镜像目录根据主控和 HAT 档案选择驱动，Agent 通过 HAL 使用该驱动，ALSA 卡名和混音控件由驱动包维护。

### 安装与试音

在 Orange Pi Zero 3W（Armbian `6.6.98-vendor-sun60iw2`）上进行常规安装。
完整 ARM64 安装包的入口是 `sudo bash install.sh`。

1. 断电时确认扬声器的两根线分别接到 D1 的 J1 两个端子。
2. 在 Studio 的「系统 → HAT 扩展板」预览 D1 的标准插接并确认挂载。Agent 保存拓扑后通知板上的部署服务。升级前已经挂载的 D1 也会由服务检查。
3. 在「板载扬声器」查看进度。若显示需要重启，固定机器人并断开舵机电源，再重启主控。若部署失败，按页面显示的原因处理后点击重试。
4. 在同一页面点击「播放测试音」，应从 J1 听到三个依次升高的音。板端也可运行 `aplay -l` 确认 `aic3104` 已枚举。

新板可选用 Orange Pi Zero 3W 的 Armbian 26.11.3 Trixie minimal（vendor 6.6.98）。
该版本的原始镜像包含匹配的内核头文件、`Module.symvers`、编译器和 ALSA 工具。
[下载对应镜像](https://dl.armbian.com/orangepizero3w/archive/Armbian_26.11.3_Orangepizero3w_trixie_vendor_6.6.98_minimal.img.xz) · [核对压缩包 SHA-256](https://dl.armbian.com/orangepizero3w/archive/Armbian_26.11.3_Orangepizero3w_trixie_vendor_6.6.98_minimal.img.xz.sha)

安装器校验随附的 codec 源码，使用当前内核对应的 headers 编译模块，并将音频
overlay 加入现有启动配置。首次安装缺少系统依赖时需要可用的 Armbian 软件源，或预先
安装与运行内核软件包版本一致的 headers、编译工具、设备树工具和 alsa-utils。以实测的
Armbian `26.11.3` 为例，如软件源已下架该版本且设备也没有对应 headers，需要先从原镜像
配套的软件包补装 `linux-headers-vendor-sun60iw2=26.11.3`，随后在 Studio 重试。

维护时仍可用 `sudo bash install.sh --prepare-audio --dry-run` 单独预检。
如需从启动配置移除本项目安装的音频驱动和 overlay，先在 Studio 解除 D1 挂载，
再运行 `sudo bash install.sh --rollback-audio` 并安全重启主控。

部署日志可用 `journalctl -b -u zelux-hat-audio.service` 查看。普通安装允许服务在缺少依赖时
向系统软件源请求对应的软件包。以 `--offline` 或 `--no-deps` 安装时，音频服务也只使用板上已有的依赖。

### 实机记录

另外用上述官方原版镜像完成了离板检查。压缩包 SHA-256 为
`29a1cef22a0ccee24bfe1e466c7f1aef4b29e1910e99d32b35359ea27c230756`。
音频 overlay 与其中的 Zero 3W 设备树合并后，出现 `aic3104` 声卡和 I²C `codec@18`，
I²S0 已启用，UART0 状态与合并前一致。

2026-12-06 已在一台 Orange Pi Zero 3W 上完成配套部署。内核与 headers 均为 Armbian
软件包 26.11.3，两个模块在板上构建并加载。主控重新上电后，ALSA 同时枚举 HDMI 和
`aic3104`，后者的播放设备为 `tlv320aic3x-hifi`。以 Agent 用户运行扬声器后端，
PCM 音量回读 30%，Line 输出已开启，半秒测试音播放调用成功。Studio 和 Agent 健康端点
均返回 HTTP 200，启动环境保留 UART0 r2。以上回读记录对应本次开机。

同日完成实体 J1 扬声器听音验证。原半秒低幅提示音在现场未听到；保持当前 mixer
设置，换用三音信号后现场确认出声。Agent 更新为 1.36 秒渐强三音后，再次以 Agent
用户调用 Studio 使用的试音处理函数，音量回读 89%、未静音，现场确认能听清。

## 入口与行为

从 1.4.0 起，Studio 按已安装的 HAT 档案列出接口。风扇绑定引用 HAT 实例、接口和用途；
主控档案提供排针映射，设备上的只读探测模块核对正在运行的设备树和 PWM 控制器。
设备树准备服务和风扇服务使用安装包内的同一个 `pwm_runtime.py`。风扇服务负责执行
温控曲线、占空比和测速，镜像中的 `fanctl` 命令连接该服务。既有实例继续使用原驱动 ID。
在当前 D1 档案上，J7 支持绑定 PWM 风扇，J5、J6、J8 展示接线及用途。

Studio 左栏提供独立的“系统 → HAT 扩展板”页面，仅管理 HAT 品牌、型号、显示名称和挂载/移除。
J7 接口选择、风扇关联、接线参数和设备树预检统一在风扇页完成，不在 HAT 页重复展示。
风扇页原有 PWM 物理引脚下拉框、手填测速 GPIO 和直接引脚创建入口已替换为 HAT 接口流程。
主控只读，由后端设备树 compatible 与已列出的 model 别名识别，不使用主机名或手动选择。
未知、冲突、身份读取失败或既有 board.json 与实物不一致时，拒绝新硬件配置应用。
Orange Pi 能被自动识别，但仍展示 manual/验收待完成，不自动升级为 supported。

1. 确认页面检测到的主控正确；确认实际 PCB 为 D1 并核对插接方向。
2. 选择品牌/系列 `elec_RPI_Robot_HAT`、型号 D1，预览后添加 HAT。
3. 切换到“风扇”页，在“风扇接口配置”中选择 J7，关联已有风扇，或填写新风扇 ID、名称、已确认的 PWM 极性、周期及每转脉冲。
4. FG 可不接；选择使用 FG 时由设备端解析对应 GPIO，网页不填旧板编号。
5. 核实 J7 电气条件：J7.2 是 3.3V，不是标准 5V 风扇电源；确认供电/转接电路、信号电平和 FG 上拉。
6. 若 PWM 未就绪，先预览 J7 设备树变更，再确认应用。系统不自动重启；按提示安全重启后刷新验证。
7. 预览并绑定 J7。新实例保存为禁用，不导出或启用 PWM；之后在风扇页显式“启用实例”。
8. 已有风扇只有 PWM、测速接法完全一致才能关联；保留所有原有调速参数和运行状态。

解绑或移除 HAT 之前必须先显式禁用相关风扇并确认散热保障；解绑不删除风扇实例。
已有直连实例不会因升级被推定为 D1，也不会自动改变极性、曲线、接口或输出。
旧实例仍可调速、启用/禁用和修改非接线参数，但不再通过网页手改 PWM/GPIO 接线；关联 HAT 必须经过接口预检。
已绑定实例的接线参数和删除按钮受保护：先禁用、在接口配置中解绑，再进行调整或删除；名称仍可修改。
自定义飞线、第二块 HAT、C1 和 UART 切换不在首期可执行范围内，接口会明确拒绝。

## 实现位置与真值

| 内容 | 所属 |
| --- | --- |
| 自动身份检测、固定接线解析、动态资源解析、FG pinctrl 冲突检查 | Image `overlay/usr/local/lib/zelux/hardware_catalog.py` |
| 已适配的扬声器驱动和部署方案 | Image `overlay/usr/local/lib/zelux/speaker-routes.json`，与目录解析器一起安装 |
| D1 只读目录 | Image `profiles/hats/elec-rpi-robot-hat-d1.json`，安装至 `/usr/share/zelux/hats/` |
| 主控物理引脚能力 | Image `profiles/boards/`，安装至 `/usr/share/zelux/boards/` |
| 拓扑事务与命令 | Agent `software/zeluxd/modules/hardware.py`，已有鉴权通道 `hardware.op` |
| 唯一调速参数真值、PWM 输出 | 原有 fan inventory / fanctl；不新建第二套控制器 |
| HAT 管理 UI | Studio `js/hardware-panel.js` 的 hats 视图、独立页面 `js/pages/hardware.js` |
| 风扇接口 UI | Studio `js/hardware-panel.js` 的 fan 视图、`js/pages/fan.js`，不包含 HAT 型号管理 |
| 协议 | Protocol 的 hat-profile / hardware-topology / hardware-api schema 及 API 文档 |

扬声器适配表先按实际主控 ID 和已挂载的 HAT 档案 ID 查找，再把档案中 `speaker` 的规范化 JSON 摘要与 `speaker_sha256` 比对。新增经过验证的组合时可用 `hardware_catalog.fingerprint(profile["speaker"])` 生成此值。每个条目选择已注册的 `driver_id` 和 `deployment_id`，已由系统提供运行资源的硬件可将后者设为 `null`。D1 条目中的 `legacy_status_fingerprint` 标记曾产生旧版部署状态的确切路由，便于升级时继续使用已有的试音和音量控制。

默认状态文件：

- `/var/lib/zelux/hardware-topology.json`：已应用逻辑拓扑、后端主控引用与档案指纹。
- `/var/lib/zelux/hardware-draft.json`：不可执行草稿；未知主控也可保存，不代表通过预检。
- `/var/lib/zelux/hardware-operation.json`：跨服务操作记录，包含预期创建的禁用实例和备份位置。
- `/var/lib/zelux/hardware-backups/hardware-*.json`：Agent 专用的修改前拓扑备份；迁移工具另有完整配置备份。

`/var/lib/zelux/backup` 是 root 安装器的系统备份目录，不供 Agent 写入，不应通过递归 chown
或放宽权限处理 HAT 写入失败。旧版误用该路径导致的添加失败，在更新 Agent 后重新预览即可；
新目录在首次保存时由 Agent 创建。备份或操作记录无法写入时，不进行风扇创建或拓扑提交。

Agent 与 Fan 都从 `[system].state_dir` 得到状态目录；自定义 Fan 的 `topology_file` 时必须保持
与 Agent 的拓扑路径一致。默认不覆盖旧 `hardware.json`，也不要求赋予 Agent 写 `/etc` 的权限。
服务端保存的 board_id、指纹等字段不是客户端输入，不能拿保存视图直接覆盖检测结果。

## 校验、并发与故障处理

预览不写硬件。确认令牌只用一次，有效期 120 秒，绑定实际主控/档案、拓扑 revision、
风扇清单和解析资源。任一变化或超时都要求重新预览。Agent 的 HAT 配置和风扇配置共用互斥锁。
预检检查接口/物理资源占用（含禁用实例）、PWM 当前就绪状态、可选 FG 的控制器与设备树复用；
内核实际 GPIO/PWM 请求仍可能失败，预检不冒充电气或实物验证。

跨服务创建不是原子事务：先备份和记录，再创建禁用风扇，最后保存拓扑。
失败时只尝试补偿已确认创建且参数未被改变的禁用实例；不重放未确认的写请求。
如果结果不明，保留操作记录并阻止再次应用。点击“只读核对前次操作”：

- 若提交记录已落盘，或候选创建的实例均不存在，可清除待核对记录。
- 若仍有残留实例，先核对风扇页并显式删除确认不需要的禁用实例，再重新核对。
- 不要通过反复点击“绑定”重试不明写请求，也不要直接删除操作记录来掩盖未核实结果。

Fan 在重启及启用绑定实例时再次检查主控指纹、逻辑接口和当前资源映射。
失败时保留 inventory、报告 `topology_blocked`，不为受影响绑定创建或写新输出；
不把“未创建输出”说成“已确认硬件关闭”，已有内核输出状态仍须核对。
没有绑定的原有实例继续沿用原有控制路径。已显式启用的绑定风扇只有重启验证通过，
才恢复原有自动温控；不会自动启用新建或迁移草稿中的禁用实例。
重启相关设备树修改继续使用原受限服务的备份/回滚/待重启验证，不在线回滚正在运行的 PWM。

## 安装与跨板迁移

需要重新装配 Image、Agent、Drivers、Fan、Studio、Protocol；旧 dist 不含新功能。
不需要因本功能更改 robotd 运动算法、舵机参数或模型，沿用已核验的交付物。
真机安装默认自动识别主控；旧 `--board` 仅是检测身份断言，不可覆盖未知或冲突的型号。
离线整盘镜像仍是原有板卡构建器，不因此获得 Orange Pi 整盘镜像能力。

`zelux-config-migrate` 也自动识别目标主控。遵循原有同一机器人确认、断舵机电源、
停止服务、备份和 UART 占用检查，不执行运动。若源备份有 HAT 拓扑：

- 只迁移 HAT/接口的逻辑关系与风扇参数到目标 `hardware-draft.json`。
- 不复制旧板的 PWM/GPIO 编号、身份指纹、enabled 或正在运行状态。
- 目标有非空拓扑或风扇清单时拒绝覆盖，先显式协调。
- 在 Studio 风扇页勾选电气确认后，可预览迁移草稿；需要 overlay 时先用“预览草稿 J7 设备树”。
- 新板资源重新解析，应用后新风扇仍禁用，再进行单独验收与显式启用。

所有操作均不启用策略、不修改舵机 EEPROM，也不改变 UART。

## 回归与实机边界

本次通过结果见 [D1 HAT 分层代码回归记录](HAT-LAYER-REGRESSION-20261201.md)。

在 Linux 相邻源码仓库运行：

```bash
python3 zelux-device-image/tools/run-board-regression.py --require-dtc
```

测试需要 Node、bash、dtc/fdtoverlay/fdtget 和 JSON Schema 校验器（开发依赖见 Protocol）。
覆盖 D1 路由、C1/伪造主控拒绝、型号冲突、动态编号、FG 复用冲突、旧配置关联、过期令牌、
并发编辑、模糊写结果、失败补偿、重启校验、迁移草稿，以及真实 Agent/Drivers/Fan 的禁用创建
和显式启用调速路径。Studio 有独立 HAT 面板和原风扇页面回归。

软件测试不证明实物接线、电平、风扇转速和散热有效；需分别在两款主控上按
[设计验收清单](hat-layer-design.md)和[板卡验收流程](orangepi-closeout.md)完成实机验证。
Orange Pi 继续 manual；C1 后续另行核对和补档。

## 2026-12-02 接口范围补充

J5/J6/J8 接线档案、界面和拒绝错误用途的保护已纳入；设备绑定与实机验收尚未完成。
完整接线、焊接条件、测试范围和未完成项见 [四接口进展](HAT-CONNECTORS-20261202.md)。
上述原 J7 实现说明不代表其他三个接口已具备同等 PWM 能力。
