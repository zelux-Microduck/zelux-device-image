# ZELUX 1.1.0 修订预发布版部署与升级指南

更新日期：2026-12-04。本文可直接转发给部署人员；下载和安装命令在机器人主控的 SSH 终端执行。

> 本文用于 1.1.0 修订包（robotd 组件版本 `0.15.0+api46.20261204.r2`）。早期 1.1.0 附件存在组件版本冲突及修复脚本漏打包，请在新目录重新下载安装包和校验文件，不要复用旧包。不要删除旧运行目录、改写清单或绕过冲突保护。

本文用于指导安装完整软件包，以及从 1.0.0 预发布版升级。不是在 Windows PowerShell 执行。

## 本次修订与验证范围

- 修复 robotd 同版本内容冲突，组件使用 `0.15.0+api46.20261204.r2`；包内补齐配置修复工具和部署说明。
- 完整 ARM64 构建与 CI 已通过；实际打包产物的 **1.0.0 → 本修订版** 升级、重复安装、配置/模型保留及配置修复检查已通过。
- 早期 1.1.0 → 本修订版的额外验证因旧产物下载超时未完成，不列为已通过路径。已经安装早期 1.1.0 的设备先备份并保留完整安装输出，不能保证该路径已经验收。
- 软件检查不发送运动指令、不代替实机相机或动作验收。本修订不含尚在开发的 qingmu-b1 适配。
- 早期包内发布说明有“覆盖早期 1.1.0”表述，验收结论以本节和实际 `upgrade-verification.json` 为准。

## 1. 适用范围与准备

- 目标环境：Debian 13、ARM64（aarch64）、系统 Python 3.13、HD1910 / Feetech STS 机器人。不是任意系统、板卡或舵机的兼容声明。
- 本包是完整软件安装包，不是可刷写的系统镜像。不需要拉取源码、编译 robotd 或配置签名私钥。
- 保持稳定供电及 SSH；下载和补装基础系统依赖需要联网。
- 升级保留已有配置、标定、左右腿映射、模型选择及已安装的可选 ISP 调色运行库，不会自动修好所有历史配置。
- 1.1.0 仍为预发布版，主要更新相机与网页预览；robotd 和模型沿用 1.0.0 配套源版本，不代表新的整机运动验收。

[发布页面](https://github.com/zelux-Microduck/zelux-device-image/releases/tag/image-v1.1.0)

必须下载 Release 附件，不要用自动生成的 Source code 代替安装包。

## 2. 已有设备：安全停止并备份

退出 Studio 驾驶、关闭摄像头预览，结束舵机调试并交还主程序。支撑好机器人，避免卸力后跌落：

```bash
sudo /opt/robot/daemon/current/bin/robotctl robot relax --yes
sudo systemctl stop robotd.service
systemctl is-active robotd.service
```

最后应显示 `inactive`，此时查询命令返回非零退出码是正常的。若仍运行或无法确认实际卸力，停止后续操作，先排查。软件显示成功不能代替硬件确认。

确认卸力后断开舵机电源，保留主控供电和 SSH。建议另存配置备份：

```bash
sudo tar -czf "/var/backups/zelux-before-1.1.0-$(date +%Y%m%d-%H%M%S).tar.gz" /etc/zelux /etc/robot
```

备份报错时不能视为成功。安装器也会生成备份，请保存安装输出中的备份位置。

全新系统没有 robotd 时跳过本节命令，从一开始保持舵机断电。

## 3. 下载并校验

```bash
mkdir -p ~/zelux-update
UPDATE_DIR=$(mktemp -d "$HOME/zelux-update/1.1.0-r2-XXXXXXXX")
cd "$UPDATE_DIR"
pwd

wget https://github.com/zelux-Microduck/zelux-device-image/releases/download/image-v1.1.0/zelux-duck-1.1.0-arm64.tar.gz
wget https://github.com/zelux-Microduck/zelux-device-image/releases/download/image-v1.1.0/zelux-duck-1.1.0-arm64.tar.gz.sha256

sha256sum -c zelux-duck-1.1.0-arm64.tar.gz.sha256
printf '%s  %s\n' '08d278dc12e0086a83e3e551f7664ca63bc67610b4fc7708577ef99456b55e5f' 'zelux-duck-1.1.0-arm64.tar.gz' | sha256sum -c -
```

两次校验都必须显示 `zelux-duck-1.1.0-arm64.tar.gz: OK` 才继续。第一条核对附件配套校验文件，第二条核对本次修订固定摘要，避免把旧包与旧校验文件配对后误当新版。任一步失败都不要安装。

记下 `pwd` 输出的目录，重连 SSH 后需要回到这里。每次执行上面的命令都会新建空目录，避免混用旧包和 `.1` 文件。旧包摘要为 `cbb2ba57b355e79e9821aa2c548514aa1137576c49dc8f35aeb869b3028495eb`，不能用于本次安装。

```bash
tar -xzf zelux-duck-1.1.0-arm64.tar.gz
cd zelux-duck-1.1.0
```

以下相对路径命令均在这个解压目录执行。

## 4. 仅新 Orange Pi 板卡：准备 UART0

已经正常运行 1.0.0、完成 PB9/PB10 及 48MHz 验证的设备跳过本节。仅关闭 console 的旧准备不等于完成 UART 验证。

本节仅适用于配套 Orange Pi Zero 3W / sun60iw2 Armbian 档案，其他板卡不要照搬。保持舵机断电、robotd 停止，通过 SSH 操作，不使用 UART0 终端：

```bash
bash install.sh --prepare-board --dry-run
```

预览无误后：

```bash
sudo bash install.sh --prepare-board --servo-power-disconnected --reboot
```

工具需要 Python 3、systemd、psmisc 的 fuser，以及 device-tree-compiler 的 dtc/fdtoverlay/fdtget。缺失时先按提示补齐，不要忽略错误。

需要重启时 SSH 会断开。重连后仍保持舵机断电：

```bash
sudo zelux-board-init --status
sudo zelux-board-init --verify
```

确认 `status=verified`，验证结果 `ready_for_servo=true` 后继续；失败或等待重启时不能直接给舵机上电。

重连后，进入第 3 节记下的下载目录，再进入其中的 `zelux-duck-1.1.0` 子目录。不要直接复用旧版本的解压目录。

准备命令不会自动继续安装。详细说明见 [板卡初始化自动化](board-initialization.md)。

## 5. 安装或升级

```bash
sudo bash install.sh
```

缺少基础系统依赖时可能请求确认联网安装，按实际提示处理。普通安装和升级不要加 `--image-firstboot`，不需要重复初始化网络、主机名或已验证的 UART。

安装会更新软件并重启 Agent、风扇等相关服务，网页会短暂断连；不会自动启动 robotd、执行 robot.init、上力或启用驾驶。若提示 robotd 运行中，按第 2 节安全停止，不能绕过检查。

安装完成后记录版本、软件目录、备份路径及网页地址，保留解压目录用于诊断和回滚。

## 6. 检查 1.0.0 的旧配置问题

1.0.0 模板可能含不受支持的 `policy.ground_pick_end_phase = 0.7`，导致 Studio 保存 IMU 等配置时报错。升级保留原配置，因此需要显式检查：

```bash
sudo python3 tools/repair-policy-config.py
```

- 输出 `unchanged: unsupported key absent`：无需修改。
- 输出预览并提示 `use --apply`：执行下面的修复。
- 报自定义值或异常布局：停止并保留输出，不要批量删除策略参数。

```bash
sudo python3 tools/repair-policy-config.py --apply
```

工具先备份原文，只移除上述出厂值为 0.7 的无效字段，不改 IMU、标定或其他策略参数，不重启服务。

## 7. 先验收网页和相机

```bash
sudo systemctl status zeluxd.service zelux-fand.service --no-pager -l
readlink -f /opt/zelux/current
readlink -f /opt/robot/daemon/current
```

确认服务正常、安装输出版本为 1.1.0，robotd 当前链接应指向 `/opt/robot/daemon/releases/0.15.0+api46.20261204.r2`。如果仍是 `.20261203.r1`，先检查安装输出，不能仅凭网页版本判断已升级。打开安装输出的网页地址，默认端口 8000；Windows 浏览器可按 Ctrl+F5 强制刷新，避免旧网页缓存。已有设备沿用原口令，新装默认口令为 `zelux`，登录后应修改。

保持 robotd 停止，不初始化、不驾驶，验证 IMX219：

如果没有 `/dev/video0`，先按 [摄像头板级准备说明](orangepi-camera.md) 检查驱动模块。新版安装器源码已增加显式参数 `--camera imx219-cam1`，用于检查模块、加载驱动并配置开机加载；**当前已发布的 1.1.0 r2 安装包尚不包含这个新参数**，不要混淆源码更新和已发布附件。已有设备上手动配置并验证成功的开机加载文件无需重复修改。

1. 开启预览，确认有画面。
2. 关闭预览，点击“拍一张”，确认能拍照。
3. 再开启预览，确认不报设备占用。
4. 重复以上流程至少 10 轮，并检查离开页面后视频流停止。

640×480、10 FPS 是目标，不是实测保证；连续预览关闭修复仍需设备验收。可选 ISP 调色运行库不随包预装，已有安装保留，其他摄像头驱动不保证支持本连续预览。

## 8. 恢复 robotd 与通信验收

确认 Studio 已退出舵机调试，无其他程序并行访问串口，机器人机械支撑可靠，再接通舵机电源：

```bash
sudo systemctl start robotd.service
sudo /opt/robot/daemon/current/bin/robotctl health
sudo /opt/robot/daemon/current/bin/robotctl imu-status
```

检查总线正常、IMU `ready=true`、执行无故障，未主动初始化时应保持卸力。单独 `healthy=true` 不能代替 IMU 和执行状态检查。

新装设备应先在 Studio 配置实际舵机协议与 IMU 型号。使用舵机总线 qingmu-a1 时应选择对应型号，不应把默认 IPC 模式当作已配置完成；保存后按页面提示应用并重新读取核实。

robotd 仍可能显示 `0.15.0`，不代表升级失败；1.1.0 是完整安装包版本，不要求各组件版本一致。

通过通信检查不代表动作已验收。先做有支撑的初始化，再按独立运动测试流程操作，不要直接启用无人看护驾驶或开机运动。

## 9. 常见问题与回滚

| 问题 | 处理 |
| --- | --- |
| 下载或校验失败 | 停止安装，在空目录重新下载两个附件并校验。 |
| 安装提示 robotd 运行 | 先安全卸力并停止服务，再重试。 |
| 同版本 robotd 内容冲突 | 确认使用本页固定 SHA256 对应的新包；不要删除旧运行目录、改清单或关闭校验。新包仍冲突时停止并保留完整输出。 |
| 找不到 repair-policy-config.py | 确认当前目录为新包解压目录，且存在 `tools/repair-policy-config.py`；不要继续使用旧附件。 |
| 网页仍像旧版 | 强制刷新，核对安装是否完成及当前软件路径。 |
| 保存 IMU 报无效策略字段 | 按第 6 节预览并修复，不能靠覆盖配置解决。 |
| IMU 不就绪 | 核对型号与数据源，不反复初始化或绕过检查。 |
| 相机仍报设备忙 | 停止重复点击，不启动额外采集程序，收集日志。 |
| 安装失败 | 保存完整输出和备份位置；健康检查失败会尝试回滚，仍须核对实际状态。 |

收集最近日志，不发送运动指令：

```bash
sudo journalctl -u zeluxd -u robotd -u zelux-fand --since "15 minutes ago" --no-pager -l
```

确需回滚时，先安全停止 robotd，在保留的 1.1.0 安装目录执行：

```bash
sudo bash install.sh --rollback-last
```

这针对安装器最近备份，不是整盘恢复，也不保证撤销安装后另行修复或人工修改的配置。回滚后重新核对配置、服务、舵机和 IMU，不要直接驾驶。

## 10. 交付检查表

- [ ] 系统与硬件符合范围，供电稳定。
- [ ] 升级前已安全停止、舵机断电、配置备份成功。
- [ ] Release 附件 SHA256 校验 OK。
- [ ] 固定摘要核对通过，robotd 当前链接为 `.20261204.r2`。
- [ ] 新板 UART 验证通过，或原设备已完成相同验证。
- [ ] 安装完成，已保存安装输出与备份位置。
- [ ] 无效策略字段无需修复或已修复成功。
- [ ] 网页刷新，相机预览/停止/拍照循环通过。
- [ ] 总线和 IMU 正常，未自动启用驾驶。

参考：[完整软件发行说明](full-release.md) · [1.1.0 发布说明](release-notes-1.1.0.md)
