# ZELUX 1.1.0 — Debian 13 ARM64 / HD1910（预发布）

完整软件安装包，包含预编译 robotd/robotctl、ONNX Runtime、五个配套模型、
Studio 1.5.0、Agent 1.8.0、Drivers 1.6.0、风扇服务及板卡/HAT 配置。
robotd 与模型继续使用已锁定的 1.0.0 配套源版本，本次不更改运动控制逻辑。

下载 `zelux-duck-1.1.0-arm64.tar.gz` 和对应 `.sha256`，不要下载 GitHub 自动生成的
Source code 作为安装包。无需克隆组件仓库、编译或配置私钥；首次安装仍可能需要联网
安装基础系统依赖。目标系统为 Debian 13 ARM64 / Python 3.13。

## 本次改动

- Orange Pi Zero 3W CAM1 / IMX219 的隔离取帧支持。
- Studio 连续 MJPEG 预览，640×480，目标 10 FPS；不再逐张重启 ISP 拍照。
- 修复关闭预览后进程清理被断连取消、摄像头继续占用及随后拍照误切驱动的问题。
  清理期间保持设备锁，拍照短暂等待退出；补充满输出管道与重复预览的回归测试。
- 停止预览、页面隐藏、离开页面或连接丢失时关闭视频流；旧错误事件不干扰新预览。
- 摄像头独立进程可加载经 SHA256 校验的 ISP602 调色运行库，保留原有进程隔离。
  随包提供固定上游版本的构建工具；该可选调色运行库不随本安装包预装，已有安装保留。
- 修正新装模板中不受支持的 `ground_pick_end_phase` 字段，并提供已有配置的显式修复工具。

## 安装和升级

```bash
sha256sum -c zelux-duck-1.1.0-arm64.tar.gz.sha256
tar -xzf zelux-duck-1.1.0-arm64.tar.gz
cd zelux-duck-1.1.0
sudo bash install.sh
```

升级保留已有配置、标定、模型选择和可选 ISP 运行库。安装不会自动执行 robot.init、
上力或启用驾驶。已有 1.0.0 配置若包含无效策略键，按 `docs/full-release.md`
使用 `tools/repair-policy-config.py` 预览并显式修复，不以重装覆盖配置。

## 预发布验收边界

此版本用于测试，不是新的整机运动验收或板卡 supported 声明。IMX219 的基础取帧和
可选调色曾完成单板检查；本次连续预览关闭/拍照修复仍需设备验收，10 FPS 是目标而非
已测保证，其他摄像头驱动仍可拍照但暂不提供此连续预览。

在不初始化、不启用策略的条件下，重复“预览→停止→拍照→再预览”至少十轮，检查
无残留采集/编码进程，并核验实际帧率、延迟、CPU/温度及控制环影响。模型离线推理
与软件回归不代替实机动作许可。完整 CI、构建及容器冒烟验证结果以本版本 Actions
与随包 `component-ci-evidence.json`、`full-release.json` 为准。
