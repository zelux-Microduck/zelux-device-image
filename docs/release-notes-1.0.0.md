# ZELUX 1.0.0 — Debian 13 ARM64 / HD1910 (预发布)

这是面向 Debian 13 ARM64、Feetech STS / HD1910 机器人的完整软件安装包，包含预编译 robotd/robotctl、Studio、Agent、驱动、策略模型、运行库和安装脚本。

普通用户下载 `zelux-duck-1.0.0-arm64.tar.gz` 和对应 `.sha256`，按[完整软件发行说明](https://github.com/zelux-MicroDuck/zelux-device-image/blob/main/docs/full-release.md)安装。无需克隆组件仓库、安装编译工具链或配置私钥。GitHub 自动生成的 Source code 压缩包不是安装包。初次安装可能联网安装基础系统依赖。

## 已验证范围

- 所有锁定组件 CI 通过。
- 完整 ARM64 包构建和清单校验通过。
- 五个策略模型通过离线合成推理检查。
- Debian 13 ARM64 用户态安装冒烟测试通过。

模型检查不连接电机，不代表动作许可或实机运动验收。

## 硬件验收边界

Orange Pi Zero 3W 的 UART0 板级准备已单独验收，但此软件版本尚未完成该板的整机运动验收；Orange Pi 档案仍为 manual。请在安全架空并完成设备文档要求的接线与协议确认后，再进行硬件测试。安装不会自动初始化机器人、上力或启用驾驶。

## 签名密钥

安装完整软件包不需要 robotd OTA 私钥。该私钥仅供维护者对 robotd 独立在线更新发行物签名，最终用户不应获取或配置。
