# ZELUX Device Image

当前跨仓库完成状态、未完成内容和恢复开发入口见 [项目阶段状态](docs/PROJECT_STATUS.md)。

ZELUX 设备镜像、增量安装、首启服务和烧写工具。本仓库不再拥有 Studio、Agent
或驱动源代码；正式构建应按 `components.lock.yaml` 下载并校验各组件 Release。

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

HD1910 walk v2 r1 交付可直接生成上述组件格式；可选独立模型包的版本锁定、能力检查及仅候选安装见 [模型候选集成](docs/model-candidates.md)。模型加入镜像不等于选择或启用策略。

当前锁定以 components.lock.yaml 为准：HD1910 v2 r1 ARM64 候选（API42、ONNX Runtime 1.23.2），尚非已验收的正式发布。默认打包/安装拒绝缺失或未锁定的 robotd，不生成不完整交付；更新源码后须重新装配二进制组件及 lock 副本。此前 [2026-11-23 合入交付](docs/servo-merge-delivery-20261123.md) 与 [2026-11-21 构建记录](docs/robotd-build-20261121.md) 是历史记录，不代替当前锁定。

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

# 打离线包
./install.sh --pack

# 离线安装
sudo ./install.sh --offline zelux-duck-<ver>-arm64.tar.gz

# 回滚
sudo ./install.sh --rollback-last
```
