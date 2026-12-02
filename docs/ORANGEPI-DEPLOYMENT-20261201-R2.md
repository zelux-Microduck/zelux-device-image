# Orange Pi Zero 3W 部署记录（2026-12-01，r2）

本记录对应 2026-12-01 的第二次 Orange Pi Zero 3W 部署。它补充
[首次部署记录](ORANGEPI-DEPLOYMENT-20261201.md)，不表示该板卡已完成机器人硬件验收。

## 部署包

- 目标：`microduck@192.168.2.111`，Orange Pi Zero 3W，Armbian 26.11.3，Linux
  `6.6.98-vendor-sun60iw2`，`aarch64` / Debian `arm64`。
- Linux 编译机：`qing@192.168.2.110`；使用新隔离目录
  `/home/qing/orangepi-pack-20261201-r2`。
- 打包源码快照 SHA256：
  `c3a29c570ea4e7030687f77d04ab156ad93ca26db721a815330cf98cc6d76a92`。
- 完整离线包：`zelux-duck-1.0.0-arm64.tar.gz`。
- 包 SHA256（编译机、本机和目标板相同）：
  `636cefbada977d6bfe3f0020ddba1219ac9adecc5e11643d46b6e1a4b95bd1a7`。
- robotd 组件 manifest SHA256：
  `e7dff5e2dc2deaf870b5677ce4b56c1ef28bbd719a1f861056a56f9da6554d49`。
  robotd 源码没有本轮改动，包内沿用已安装的
  `0.15.0+hd1910.walk.v2.20261201.r27` / API 44；没有安装策略模型或启用 robotd。
- 打包前 Orange Pi 适配代码回归记录为
  [ORANGEPI-CODE-REGRESSION-20261201.md](ORANGEPI-CODE-REGRESSION-20261201.md)。
  本轮另完成 `install.sh --pack` 组件完整性校验、包 SHA256 校验和板端安装后文件
  摘要比对。

工作树当时包含未提交修改；本次打包包含其当前文件内容，而非仅使用 Git 提交快照。
相关仓库 HEAD：Image `c6c7a1f`、Agent `5a56c31`、Drivers `eba59a6`、Studio
`43d3188`、Fan `b0e9693`。这些哈希仅标记 HEAD；完整交付以源码包和离线包摘要为准。

## 安装及备份

- 板端上传目录：`/home/microduck/zelux-deploy-20261201-r2/`。
- 安装命令：
  `sudo bash ./install.sh --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot`。
- 安装器配置/系统文件备份：`/var/lib/zelux/backup/20261201-174908`。
- 日志副本：同目录下 `dist/orangepi-zero3w-20261201-r2/install.log`。
- Device Image `VERSION` 仍为 `1.0.0`，所以 Agent release 软链仍指向
  `/opt/zelux/releases/1.0.0`，本轮是对同名 release 内容进行 rsync 更新，而非新增
  不同版本号目录。不要把这个路径变化描述为创建了新版本号。
- robotd 软链继续指向
  `/opt/robot/daemon/releases/0.15.0+hd1910.walk.v2.20261201.r27`。
- `/etc/zelux/zelux.toml` 和 `/etc/robot/robotd.toml` 的安装前备份与安装后文件
  SHA256 分别完全相同：
  - Agent 配置：`16a90a3c00d645fa289c44592e3d261245d02f3d0c286d2679f0723eb4a6ac2d`
  - robotd 配置：`b40ef52171ba0597df35f1ac3a93876796fc36cc2e538d4529aeb86fa2007306`

## 部署后检查

- `/api/health`：`{"ok":true,"version":"1.7.0","mode":"linux"}`；Studio 首页 HTTP
  200。
- `zeluxd`、`zelux-fand`、`zelux-pwm-setupd`：`active`。
- `robotd`：`inactive`、`disabled`，未启动。
- Orange Pi profile 仍为 `status=manual`，舵机端口 `/dev/ttyS0`、I2C `null`。
  PWM helper profile 已随新版代码出现，但 `/boot/armbianEnv.txt` 未启用 overlay；
  风扇实例数为 0，未输出 PWM，也未做风扇电气/温控验收。
- `zelux-firstboot.service` 保持 enabled，但新 unit 同时要求
  `/etc/zelux/image-firstboot.enabled` 存在；该授权标记不存在，且
  `/var/lib/zelux/.initialized` 也不存在。因此没有执行扩容、改 hostname、网络初始化
  或 firstboot。首次部署留下的旧 failed 状态仍可在 journal 中看到。
- `/dev/ttyS0` 存在且 serial getty 已 masked（部署前只读检查）；未运行板卡 UART
  初始化流程。
- 系统启动时间仍是 `2026-12-01 16:02:01`，本轮没有重启主板；没有发送舵机、手柄、
  策略或运动指令。
- 安装后首次短间隔检查遇到 HTTP 尚未就绪；稍后只读复检返回 HTTP 200，
  `zeluxd` 日志无 error 级条目。
- 调用 `fanctl --status` 检查时，程序生成了空的初始风扇 inventory；返回 `items=[]`，
  没有实际风扇实例或硬件输出。

仍待单独完成：舵机总线协议与反馈、qingmu/实际 IMU 型号及安装方向、硬件标定、
风扇接线/PWM/FG/散热以及任何运动策略验收。Orange Pi profile 继续保持 `manual`。
