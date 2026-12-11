# 完整软件发行

当前 1.6.0-rc.1 用于普通脚 HD1910 / API 49 验收。[候选包安装、升级、验收与回滚](release-notes-1.6.0-rc.1.md)

## 普通用户

下载本仓库 Release 附件 `zelux-duck-<版本>-arm64.tar.gz` 和对应 `.sha256`。
不要下载自动生成的 Source code 包，不需要克隆其他仓库、安装 Rust 或编译模型。

本期产品范围是 **HD1910 / Feetech STS 机器人，Debian 13 ARM64 / 系统 Python 3.13**。
支持的主控接线通过 Board 档案识别；这不是其他舵机或任意 Linux 发行版的兼容声明。
软件包与可烧录 `.img` 不同，本期先交付前者。

```bash
sha256sum -c zelux-duck-<版本>-arm64.tar.gz.sha256
tar -xzf zelux-duck-<版本>-arm64.tar.gz
cd zelux-duck-<版本>
sudo bash install.sh
```

**Orange Pi Zero 3W 搭配 D1 HAT**　照上面步骤安装后，在 Studio 的 HAT 扩展板页面确认挂载 D1。主控使用随包提供的源码和当前内核的 headers 准备音频驱动和设备树。页面提示需要重启时，固定机器人、断开舵机电源并重启主控，然后在同一页面试音。当前支持 Armbian 内核 `6.6.98-vendor-sun60iw2`。[D1 扬声器安装与验证](hat-layer-implementation.md#d1-板载扬声器)

首次安装若缺少 Python venv/pip、rsync、binutils、psmisc 或设备树编译工具，
会列出清单并单独确认后通过系统包管理器安装。需要系统仓库网络，**不称为完全离线包**。
应用 Python wheels 和五个运动模型随包交付，安装时不访问 PyPI。离线语音模型与推理程序通过语音工具另行获取。
基础系统依赖已经准备好时可使用 `--offline <安装包路径>`，该模式不联网补系统包。

Studio 的主控重启和关机通过 logind 授权。安装器会为缺少授权服务的主控安装发行版提供的
`polkitd` 或旧版 `policykit-1`。两种整盘镜像首启时会在后台补装。离线缺包时仍可登录
Studio、配置网络和更新应用；主控联网后运行 `sudo /usr/local/sbin/zelux-power-deps install`
即可补齐电源授权。
制作无外网首启的镜像时，可将适配目标发行版及架构的该包和依赖放进
`overlay/usr/share/zelux/power-debs/`。已部署主控也可由管理员将这些包放进
`/usr/share/zelux/power-debs/`，再运行 `sudo /usr/local/sbin/zelux-power-deps offline`。
Orange Pi 第一次使用 UART0，仍须按[板卡初始化](board-initialization.md)断开舵机电源准备并重启。

包内含 robotd、robotctl、policy-preflight、ONNX Runtime 及许可，Agent、Studio、Drivers、
风扇服务、板卡/HAT 档案、行走/坐起/翻滚/拾取/左踢模型及模型说明。
不能提供的右踢、独立站立、轮式模型不会以空文件伪装支持。

全新安装的模板包含配套模型路径和 HD1910 执行配置，模型 `current` 只在不存在时建立。
`policy.enabled=true` 表示允许加载网络，不代表驾驶使能；安装不会启动 robotd、发送
robot.init、上力或启用策略执行。已有配置和模型选择不被覆盖；已有设备如仍引用旧的
缺失模型，必须走显式迁移，升级包不会猜测或重写其标定和策略配置。

## 发布者

### 1.0.0 已安装设备的配置修复

1.0.0 出厂模板误写了不受支持的 `policy.ground_pick_end_phase = 0.7`。
启动时该字段会被忽略，但严格配置编辑会拒绝保存 IMU 等设置。
将本仓库 `tools/repair-policy-config.py` 复制到设备后执行：

```bash
sudo python3 repair-policy-config.py
sudo python3 repair-policy-config.py --apply
```

第一条只预览；第二条先创建仅管理员可读的原文备份，再原子替换配置。
仅移除出厂值为 0.7 的无效键，不修改 IMU、标定、映射或其他策略参数；
若遇到自定义值或异常布局则拒绝修改。工具不重启服务、不发运动指令。
完成后返回 Studio 刷新并保存 IMU 型号，再按机械支撑和停止运动要求重启 robotd。
已发布的 1.0.0 附件尚含旧模板；升级保留已有配置，不能以重装代替此修复。

发布者负责构建，用户只负责安装。源代码和大体积产物分开：Git 保存代码与锁，
Release 附件保存完整安装包。

### 组件 CI 与集中发行

七个依赖仓库都以 `.github/workflows/ci.yml` 执行组件检查，支持 push、PR 和手动运行。
Fan 检查 fake-sysfs/socket/板卡映射；Policies 检查目录哈希、模型契约与五模型真实推理；
Agent 覆盖全部测试文件，并安装锁定提交的 Drivers 和 Fan 执行跨层测试；
Studio 执行全部 `tools/test-*.mjs`，而不只检查旧页面。
Drivers、Protocol 和 robotd 保留自身检查，robotd 已有的独立发行机制不受本流程修改。
本期不要求依赖先创建 Release，也不新增它们的独立发行；最终产品由 image 集中构建。

完整包工作流首先调用 `tools/check_component_ci.py`，查询每个锁定 SHA 的 `ci.yml`。
只接受原仓库 push 或手动运行的成功结果；不接受其他 SHA、fork/PR、缺失、跳过、失败、
取消或尚未完成的结果，也不会退回较旧的绿色结果。GitHub 查询失败同样停止发布。
`component-ci-evidence.json` 记录源提交和运行链接，随构建及发行附件保留；
它证明组件检查结果，不代替 image 集成测试、ARM64 构建或实机验收。

首次启用顺序：先提交并推送各依赖仓库的 CI 改动，等待这些提交的 CI 通过；
再把 image 的 `release/sources.lock.json` 更新为实际通过的提交，提交 image 后运行候选构建。
不要在依赖改动尚未推送时填造 SHA，也不要为绕过门禁关闭检查。
robotd 的纯文档提交若没有自动 CI，可对该提交所在分支手动运行 `ci` 后再锁定。
若依赖仓库为私有，image 仓库需配置 Actions secret `ZELUX_CI_READ_TOKEN`：fine-grained
凭据应覆盖所有依赖仓库并至少拥有 Actions: read；私有仓库还需 Contents: read。公开仓库
可使用默认 `GITHUB_TOKEN`。凭据不足会明确失败，不会跳过门禁。

Agent 独立 CI 的两个 companion checkout 也使用完整 SHA；升级 Drivers/Fan 时一并更新
其工作流中的测试基线。image 的最终装配仍以自己的 sources lock 为唯一版本来源。

1. 更新 `release/sources.lock.json`：所有组件使用完整 Git SHA，不用分支头或 latest。
2. 核对 `release/requirements-runtime.lock`、模型来源和许可证，更新 `VERSION` 及 image lock。
3. 手动运行 Full device installation package 工作流生成候选。私下交付时在 `candidate_certificate` 输入接收方的 base64 DER X.509 公钥证书，作业将安装包和验证报告作为加密附件交付。接收方使用 `openssl cms -decrypt -binary -inform DER -in candidate.tar.cms -recip recipient.pem -inkey recipient.key -out candidate.tar` 解包，再核对安装包的 SHA256。也可在 Linux ARM64 构建机执行
   `python3 tools/full_release.py`。工作目录默认 `components/release-build`，已有目录会拒绝覆盖。
   本地维护者需提前安装 Rust 1.100.0、C 工具链/libudev/OpenSSL 开发包、Git、Python，
   以及 onnx==1.20.0、onnxruntime==1.23.2、numpy==2.3.5；工作流会准备这些构建依赖。
   image 已跟踪改动必须先提交，不能把脏工作树假报为 HEAD 的发行产物。
4. 工作流从锁定提交编译 robotd，运行后端方向/映射测试，封装运行库，验证五个模型，
   收集二进制 wheels，进行真实 C API 模型推理，并在 Debian 13 容器验证依赖与可执行程序。
5. 缺少模型、能力不匹配、模型路径未覆盖、缺 wheels 或任何验证失败，停止，不上传发行包。
6. 推送与 VERSION 相同的 `image-v<版本>` 标签触发构建并创建 **Draft Release**。
   经过实机验收及发布审核后人工发布；代码测试不是硬件验收，不会自动升为 supported。

`full-release.json` 记录组件提交、目标平台及包内逐文件 SHA256。安装前检查清单；
外层 `.sha256` 应从可信 Release 获取，清单本身不是数字签名或来源认证。
`components.lock.yaml` 记录本次真正交付的 runtime/model 清单哈希，源仓库的开发锁
可以保持 `policies: none`，但标准发行不接受 none。

`install.sh --pack` 只接受完整装配，开发者测试旧候选时使用 `--pack-dev`，产物名称
包含 `-dev-` 且包内有 DEVELOPMENT-PACKAGE.txt，不能当作用户发行包。

本次实现不自动执行推送标签、发布公开 Release、烧录或设备部署。

## 音频组件升级与回滚

从 1.5 起，标准包需要配套的 Studio、设备 Agent 和 API 48 或以上的 robotd。
板载麦克风和扬声器由 `zeluxd` 统一打开，`robotd` 通过 Unix socket 订阅或播放。
全量构建会把 `sounds`、`pet-detect` 和 `models/pet_detect.onnx` 放进独立的 robotd 组件。

安装器读取已有 `/etc/robot/robotd.toml` 的 `[audio].bank`。缺失或为空的绝对路径才会生成音库。
有内容的用户音库、符号链接以及依赖自定义工作目录的相对路径会保留。抚摸监听沿用已有开关。
标准包附带语音包装载器；安装后可在 `/opt/zelux/voice-notices/` 离线查看模型来源与上游声明。
华燕音色的模型卡将数据集授权标为未知，预装或公开再分发离线模型介质时需要单独核对音色授权。

安装器记录旧参考 `zelux-wakeword.service` 的自启和运行状态，停止其录音，并禁用其启动项。
安装期间，systemd 的条件也会阻止其它服务重新拉起旧监听器。
如果机器已装参考版的本地 AI supervisor，安装器会收回它对同名推理服务的启动项。
新推理服务按所选模型启用。

按原维护流程固定机器人、停止 `robotd`，再使用 `sudo ./install.sh --rollback-last`。
回滚恢复之前的 Agent、robotd 与策略链接、服务文件，以及旧监听器原有的开机和运行状态。
本次生成且保持原样的音库会撤销；已有音库或升级后经用户编辑的音库会保留。
回滚不会主动给舵机上电。
