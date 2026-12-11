# ZELUX Device Image

## 普通用户安装

当前验收版本为 **1.6.0-rc.1（robotd API 49）**。收到候选包后请按[本版安装、升级与回滚指南](docs/release-notes-1.6.0-rc.1.md)操作。公开发行附件见 [Releases](https://github.com/zelux-Microduck/zelux-device-image/releases)。

用户应下载本仓库 **Release 的完整 ARM64 安装包**，不需要克隆其他组件仓库或手动编译。
GitHub 自动生成的 Source code 压缩包不是安装包。完整发行包含预编译 robotd/robotctl、
运行库、Studio、Agent、驱动、配套模型和 Python wheels；发布流程、目标系统及安装步骤见
[完整软件发行](docs/full-release.md)。若尚无经过验收的正式附件，不要把源码或开发包当作成品。

**Orange Pi Zero 3W + D1 扬声器**　正常安装完整包（`sudo bash install.sh`）后，在 Studio 的「系统 → HAT 扩展板」选择 D1 并确认挂载。主控会自动准备 J1 扬声器，页面显示部署进度。如果提示重启，固定机器人、断开舵机电源，再重启主控并点击「播放测试音」。当前支持 Armbian 内核 `6.6.98-vendor-sun60iw2`。[新板初始化](docs/board-initialization.md) · [扬声器安装与试音](docs/hat-layer-implementation.md#d1-板载扬声器)

以下装配/构建章节仅面向维护者。标准包缺少模型或运行依赖时拒绝生成；
`--pack-dev` 才允许维护者生成明确标记的不完整开发包。

当前跨仓库完成状态、未完成内容和恢复开发入口见 [项目阶段状态](docs/PROJECT_STATUS.md)。

ZELUX 设备镜像、增量安装、首启服务和烧写工具。本仓库不再拥有 Studio、Agent
或驱动源代码。完整包从 `release/sources.lock.json` 锁定的源码构建，随包生成实际组件清单和哈希。

公共运行时支持通过板卡档案选择接线和板级能力：`radxa-zero3w` 保留现有支持，
`generic-linux` 提供显式接线入口，`orangepi-zero3w` 提供显式选择的 UART0 接入档案，
要求先释放串口控制台；Orange Pi 风扇链路已有实现，硬件和整机验收仍待完成。
使用方法与镜像边界见 [公共运行时与板卡配置](docs/board-runtime.md)。

同一块 RPI Robot HAT 的连接证据、只读信息采集和待核实项见
[Orange Pi Zero 3W + HAT 接入](docs/orangepi-zero3w-hat.md)。
串口释放、getty 管理及重启后自动检查见[板卡初始化自动化](docs/board-initialization.md)。
首启/增量边界、风扇启用、配置迁移和跨板回归见[Orange Pi 适配收尾与验收](docs/orangepi-closeout.md)。
D1 HAT 选择、J7 外设绑定与自动主控识别见
[Board / HAT / 外设分层设计](docs/hat-layer-design.md)和
[实现与使用说明](docs/hat-layer-implementation.md)（代码已实现，实机验收待完成）。

## 组件装配

### 开发环境组件

先装配独立 Agent、Studio 和 Drivers 组件：

```powershell
powershell -ExecutionPolicy Bypass -File tools/assemble-components.ps1 -RobotdReleaseDir C:/artifacts/robotd -RobotdManifestSha256 <可信清单哈希>
```

Linux/WSL：

```bash
ROBOTD_RELEASE_DIR=/artifacts/robotd ROBOTD_MANIFEST_SHA256=<可信清单哈希> bash tools/assemble-components.sh
```

### Robotd 运动服务

装配独立 zelux-robotd 发布产物（robotd + robotctl + service + 运行依赖）：

```bash
# 单独装配已解包、包含依赖及清单的发布交付目录（不能是源码目录）
python tools/robotd_component.py assemble --source /artifacts/robotd --manifest-sha256 <可信清单哈希> --output components/robotd --lock components.lock.yaml
```

详见 [Robotd 集成指南](docs/robotd-integration.md)。

旧 walk-only 开发候选的版本锁定、能力检查及仅候选安装见 [模型候选集成](docs/model-candidates.md)。标准发行则必须包含完整模型和首次安装的模型路径配置，详见[完整软件发行](docs/full-release.md)。安装模型不等于启用驾驶。

源码树 `components.lock.yaml` 是开发装配参考；正式发行以包内锁定清单和 `full-release.json` 为准。发布构建从 `release/sources.lock.json` 固定的提交生成 robotd 和完整模型组件，不使用源码树的 `policies: none` 作为正式交付。此前 [2026-11-23 合入交付](docs/servo-merge-delivery-20261123.md) 与 [2026-11-21 构建记录](docs/robotd-build-20261121.md) 是历史记录，不代替当前锁定。

## 镜像构建

```bash
# 完整镜像构建
sudo ./build-image.sh --base /path/base.img.xz

# 基于 Armbian 构建
sudo ./build-from-armbian.sh
```

构建脚本默认只读取本仓库的 `components/software`；CI 可通过
`ZELUX_COMPONENT_ROOT` 指向下载并校验后的 Release 解包目录。

## 增量安装

```bash
# 从当前仓库安装/升级（幂等，可以反复跑）
sudo ./install.sh

# 从完整装配生成用户安装包（维护者）
./install.sh --pack

# 开发候选，不作为用户发行包
./install.sh --pack-dev

# 离线安装
sudo ./install.sh --offline zelux-duck-<ver>-arm64.tar.gz

# 回滚
sudo ./install.sh --rollback-last
```
