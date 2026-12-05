# Orange Pi Zero 3W / IMX219 红紫色偏色修复

更新：2026-12-05。本附件是独立的 ARM64 相机 ISP 运行库，不是新的整机安装包，不改变 1.1.0 版本号。

## 适用范围与原因

仅针对 Orange Pi Zero 3W、IMX219 接 CAM1、`6.6.98-vendor-sun60iw2` 内核，以及具备独立 ISP 加载支持的 ZELUX Drivers（1.1.0 修订包已包含）。其他板卡、内核、摄像头不得直接套用。

此前验证的系统自带 ISP 缺少匹配的 IMX219 配置，会回退到 OV13850 配置，导致红紫色偏色。本运行库使用 IMX219 1080p 配置，并将匹配用的 frame-interval 字段由 30 修为 1；不是把摄像头帧率设为 1 FPS，也不是网页颜色滤镜。

来源：`radxa/allwinner-isp6xx`，提交 `516fd7443810e0807b289829dbae1ae5a62e0cb5`，源归档 SHA256：`f02c6b51b3943566e4f7a1705c66fd8c08739c4588f7900ac933ec531aa50f0b`。三份二进制只作用于相机采集子进程，不覆盖 `/usr/lib`，不设置系统级 `LD_LIBRARY_PATH`，不修改 UART、设备树、IMU、模型或舵机配置。

## 1. 传输并校验

把以下两个文件放到目标板的新空目录，在该目录的 SSH 终端操作：

- `zelux-imx219-isp602-arm64-20261205.tar.gz`
- `zelux-imx219-isp602-arm64-20261205.tar.gz.sha256`

```bash
sha256sum -c zelux-imx219-isp602-arm64-20261205.tar.gz.sha256
tar -xzf zelux-imx219-isp602-arm64-20261205.tar.gz
cd zelux-imx219-isp602-arm64-20261205
python3 tools/install-imx219-isp.py --source runtime --verify-only
```

校验必须成功。不要把 Windows 解压后的文件手工复制进系统库目录。

## 2. 安全停止与预览

先退出驾驶、关闭相机预览并结束舵机调试，支撑好机器人。robotd 正在运行时，通过原流程卸力并确认硬件卸力；已经停止时不必为执行卸力命令而启动它。

```bash
# 仅 robotd 正在运行且需要卸力时执行：
sudo /opt/robot/daemon/current/bin/robotctl robot relax --yes
```

确认安全后断开舵机电源，保留主控供电和 SSH，再执行：

```bash
sudo systemctl stop robotd.service
sudo systemctl stop zeluxd.service
systemctl is-active robotd.service zeluxd.service
sudo fuser -v /dev/video0 /dev/media0
sudo python3 tools/install-imx219-isp.py --source runtime
```

两个服务都应为 `inactive`（查询返回非零是正常的），摄像头不应仍有占用；存在其他采集程序先确认归属并正常退出，不要批量杀进程。预览只检查，不修改文件。缺少节点时先解决驱动加载，偏色修复不能替代传感器初始化。

## 3. 安装与验收

```bash
sudo python3 tools/install-imx219-isp.py --source runtime --apply
readlink -f /opt/zelux/camera/isp602/current
sudo systemctl start zeluxd.service
```

安装器验证库清单、逐文件 SHA256、ARM64 ELF、板卡和内核；相同版本不同内容会拒绝覆盖。原 current 链接记录在输出的 `before-install-*.json`，务必保存该路径。新链接应指向：

```text
/opt/zelux/camera/isp602/radxa-516fd744-imx219-1080p-interval1
```

这一步只启动 Agent，不启动 robotd、不初始化、不上力、不驾驶，无需重启主控。

打开 Studio，在正常白光下拍摄白墙/白纸及彩色物体；避免彩灯作为判断依据。确认红紫色明显改善，然后重复“预览→关闭→拍照→再预览”至少 10 轮。软件哈希正确不等于色彩标定完成，效果仍需这台设备实拍确认。

如仍偏色或无画面，保留当前链接、工具错误和 `journalctl -u zeluxd --since "5 minutes ago" --no-pager -l`。正确选用配置时，底层 ISP 输出应有以下匹配行；成功日志未必会被 Agent 保留，单纯搜不到这一行不能证明加载失败：

```text
find imx219_1920_1080_1_0 [imx219_1080p_isp_cfg] isp config
```

## 4. 回滚

关闭预览，停止 `zeluxd`，robotd 继续保持停止。读取本次安装输出的**准确**回滚记录路径，不要随意选其他安装记录：

```bash
sudo cat /opt/zelux/camera/isp602/before-install-具体时间戳.json
```

若 `previous_link` 为 `null`，确认 `current` 仍是本次安装的软链接后，仅删除该链接：

```bash
readlink /opt/zelux/camera/isp602/current
sudo unlink /opt/zelux/camera/isp602/current
```

若 `previous_link` 非空，先核实它对应的旧运行库仍存在，再用原链接目标替换 current：

```bash
# 将下方占位文字替换成记录中的 previous_link；不要原样执行。
sudo ln -sfn -- '记录中的原链接目标' /opt/zelux/camera/isp602/current
```

```bash
sudo systemctl start zeluxd.service
```

无需删除版本目录。无旧运行库时回滚将恢复系统 ISP，已知红紫色可能随之恢复。回滚不更改任何运动配置。

## 5. 导出范围与许可

本附件从原已使用的设备只读导出，保留原 `manifest.json`，另附 `export-evidence.json`、构建脚本和文件校验清单。导出会核对原清单哈希及 ARM64 格式，但不代表在接收设备上完成验收。

源代码含厂商算法库；上游许可与再分发条件仍适用。本次供现有设备迁移修复，不构成已完成公共二进制再分发许可审查的声明。未向 GitHub 公开上传该二进制；对外随正式包发布前须另行确认许可。
