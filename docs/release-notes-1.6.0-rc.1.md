# ZELUX 1.6.0-rc.1 候选包验收指南

适用设备为 Debian 13 / Armbian trixie、ARM64、系统 Python 3.13 的普通脚 HD1910 / Feetech STS 机器人。本轮整机验收使用 Orange Pi Zero 3W、D1 HAT 和青木 B1。交付文件为软件安装包，已有系统可直接安装。

## 本版内容

- robotd API 49、Protocol 1.14.0、Agent 1.13.3、Studio 1.9.1、Drivers 1.10.1、Fan 1.3.0。精确源码提交见包内 `full-release.json`，robotd 和策略组件清单摘要见 `components.lock.yaml`。
- Studio 的「站起来」跟踪本次起身请求，主控确认站立后才开放「开始走」。已验证的样机覆盖左侧卧、右侧卧、俯卧、仰卧。允许的方向按设备配置，右侧卧与仰卧的参考姿态由该样机测得。[样机配置与逐方向记录](https://github.com/zelux-Microduck/zelux-policies/blob/dc8b796841d2e8ce3095102bb196a230cdef3d34/docs/HD1910-GROUND-RECOVERY.md)
- 舵机调试的官方姿态按反馈分组到位。Orange Pi + D1 的风扇可选 J6、J7，使用 J6 时按 Studio 提示调整线序，使用 J7 时留意与摄像头主时钟的冲突。
- 包内提供五个运动模型和语音资源安装工具。离线识别、唤醒、合成及可选语言模型需另外准备，来源和条件见安装后的 `/opt/zelux/voice-notices/README.md`。随包运动模型的署名和分发条件见策略包内的 `docs/NOTICE`。本候选用于指定设备验收。

## 安装与升级

1. 将安装包和同名的 `.sha256` 文件放进主控同一空目录。退出驾驶和舵机调试，托稳机体、在 Studio 卸力，断开舵机电源，保持主控供电。
2. 在主控执行以下命令。安装器会保存现有配置和模型选择；首次安装缺少系统依赖时需要可用的软件源。

   ```bash
   sha256sum -c zelux-duck-1.6.0-rc.1-arm64.tar.gz.sha256
   tar -xzf zelux-duck-1.6.0-rc.1-arm64.tar.gz
   cd zelux-duck-1.6.0-rc.1
   python3 tools/full_release.py --verify-package .
   sudo systemctl stop robotd.service
   sudo bash install.sh
   ```

3. 核对 `cat /opt/zelux/VERSION` 显示 `1.6.0-rc.1`，`readlink /opt/robot/daemon/current` 指向 `0.15.0+api49.192d86d0a299`。打开安装器显示的 Studio 地址（默认端口 8000）。新板按[板卡初始化](board-initialization.md)准备 UART；已配置的设备先核对原有舵机标定、B1 型号及模型选择。

## 验收时记录

| 项目 | 应记录的结果 |
| --- | --- |
| 软件与升级 | 安装包 SHA256、升级前版本、安装器输出、上一步的两个版本值、Studio 登录结果。候选构建提供从 1.0.0 和 1.1.0 修订包升级的组件检查，以及回滚到 1.1.0 修订包的组件记录。 |
| 主控和 HAT | 确认板型和 D1，检查 J1 试音、MK1 录音、已绑定的风扇接口与已连接相机的预览。 |
| 运动 | 机体放稳后按现场流程恢复 robotd 和总线供电。先确认 B1 与关节反馈，再在已验收的设备配置上点一次「站起来」，记录起始姿态、站立反馈、开始走按钮和卸力结果。新机器按自己的校准和姿态配置验收。 |

## 回滚

退出驾驶与调试，托稳、卸力并断开舵机电源。进入本候选的解包目录后执行以下命令。回滚使用最近一次安装前的备份，多次安装后请先核对终端提示的备份目录。

```bash
sudo systemctl stop robotd.service
sudo bash install.sh --rollback-last
readlink /opt/zelux/current
readlink /opt/robot/daemon/current
readlink /opt/robot/policies/current
```

对照升级前的链接、配置和服务状态确认恢复结果。历史 1.1.0 测试和本次容器测试各自的覆盖范围见随候选交付的验证报告；实物表现填写在本次设备验收记录中。
