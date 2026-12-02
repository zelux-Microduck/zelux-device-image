# API46 源码编译与离线协议配置部署验收

时间：2026-12-02 15:28（UTC+08）安装；目标：microduck@192.168.2.111，Orange Pi Zero 3W，ARM64。

## 编译、组件锁和校验

从本机当前 `zelux-robotd` 工作区源码导出，包含未提交的 servo-config/API46 修改，在 Linux 构建机 192.168.2.110 的 `/home/qing/api46-pack-20261202-r4/zelux-robotd` 编译。
使用 cargo zigbuild、locked dependencies、release、`aarch64-unknown-linux-gnu.2.31`，重新生成 robotd 和 robotctl；不是重新打包旧 r27 二进制。

- 新组件版本：`0.15.0+api46.20261202.r4`。
- 新组件 manifest SHA256：`f4c42b1d02f082d8edbec16ef4ed0ad17c01b68bdf7548acac4a3953f42e695d`。
- robotd SHA256：`7a613b798b945a34b6239112e244512be17de3c4e09a4a2fea8ef3369974acb8`。
- robotctl SHA256：`6a8ad396521934148427602d766e32d121f3ec639106215f71aa88cc1ccb7f94`。
- 完整包 SHA256：`0894b6b9b9a30d9fcad8e5fe6653a892488764cb19c8bfbdd21c18e70a1ba6bf`。

组件 source_revision 为本轮源码导出包 SHA256，覆盖当前脏工作区，非仅 Git HEAD。
ORT、padd、policy-preflight 等辅助产物从已校验 r27 组件保留，未声称它们已重编；没有下载或替换模型。
组件总 manifest 已重新生成并验证。原 r27 的辅助 runtime-manifest/source-provenance 文件保留，仅描述继承产物，不能作为新 robotd/robotctl 的出处；新二进制以新组件 manifest/source_revision 为准。

已用新产物和最新 Agent、Studio 重新装配，安装包包含 `/usr/local/sbin/zelux-robot-configd` 及 `zelux-robot-configd.service`。
已更新仓库 `components.lock.yaml` 的 robotd 版本及摘要；包内解析锁另存 `components.lock.resolved.yaml`。

## 测试

- Rust：robotctl、robotd-params、duck-ipc-proto、robotd 的测试通过，日志已归档。
- 板卡/协议/前端完整选定回归 `run-board-regression.py --require-dtc` 通过，使用真实 dtc。
- Agent 舵机协议和 robotd proxy 测试：26 项，9 项因现有测试条件跳过，其余通过。
- 目标执行新 `robotctl servo-config --help`：存在该子命令。
- 目标执行新 `robotctl imu-config --file /etc/robot/robotd.toml`：实际返回 `api_version=46`。
- 目标新 `robotctl servo-config`：返回 daemon_running=false、runtime=null、pending_start=true、pending_restart=false。

初次测试命令匹配 `test_servos*.py` 未发现测试，流程停止；随后改为显式运行真实的 test_servo_protocol 和 test_servo_robotd_proxy，通过后才继续装配。

## 安装与备份

- 运行目录：`/opt/robot/daemon/current` → `/opt/robot/daemon/releases/0.15.0+api46.20261202.r4`。
- 原版本 r27 保留在 `/opt/robot/daemon/releases/0.15.0+hd1910.walk.v2.20261201.r27`。
- 原 Studio/Agent 程序完整备份：`/opt/zelux/releases/1.0.0.before-20261202-r4-api46`。
- 安装器系统配置备份：`/var/lib/zelux/backup/20261202-152828`，41 个文件。
- 安装日志和操作前状态：`/home/microduck/zelux-deploy-20261202-r4-api46/`，含 pre-state/robotd.toml、服务状态及日志。
- `install.sh --board orangepi-zero3w --servo-port /dev/ttyS0 --yes --no-firstboot` 成功，退出 0；没有回退。
- 安装前 robotd 已被外部启动，按本轮部署授权停止；安装后未重新启动。

已核对安装后二进制与安装包及组件 manifest 的 SHA256 完全一致。由于要求保持 robotd 停止，未启动新 robotd 来探测 hello 或实机控制环，不将“安装路径已切换”冒充“新 daemon 已运行”。

## Studio 离线协议完整链路

读取目标实际提供的 `/js/pages/servos.js`，在 Node VM 中执行其原始 configureProtocol 流程，用 DOM 桩选择选项、确认弹窗并断言提示文字；命令端不是 mock，而是正常登录目标 Studio 后通过真实 WebSocket 请求。

真实链路：已部署 Studio 选择逻辑 → 认证 WebSocket → Agent servo.protocol → `/run/zelux/robot-config.sock` → zelux-robot-configd → 新 robotctl → `/etc/robot/robotd.toml`。

已实测：

1. robotd 停止时读取，saved=dynamixel2、runtime=null、pending_start=true。
2. 选择 feetech-sts、显式确认并保存，再读取确认 saved=feetech-sts。
3. 页面逻辑生成“协议已保存；robotd 未运行，下次启动生效。未启动服务、未发送舵机指令”。
4. 再选择 dynamixel2 保存，恢复操作前协议；再次读取确认。
5. 两次保存均 daemon_running=false；测试未发 start/restart、servo.bus、初始化或策略命令。
6. 最终对配置作 TOML 语义全量比较（缺省 dynamixel2 正规化），与部署前完全一致。保存器可能把默认协议显式写入，故文件字节不再要求完全一致；其余硬件、方向、中位、限位和 IMU 配置未改变。

这是已部署页面逻辑与真实后端联调，**不是浏览器截图或真人鼠标点击验收**。
最终保持原 dynamixel2 / IPC IMU 配置，本轮没有把已知的飞特/qingmu-a1 配置不匹配隐式修正。

## 最终状态与边界

- robotd：inactive；现有 enabled 自启动设置保留，重启主控后可能启动。
- zelux-robot-configd：active/enabled；zeluxd、zelux-fand、zelux-pwm-setupd：active。
- HTTP health：200。
- 没有启动新 robotd，没有初始化、启用策略或运动测试，没有重启主控。
- 没有提交或推送源码。
- 构建机此前临时目录内误带的 out/build 副本已清理，释放约 2GB；本机原文件、正式包、机器人备份均保留。

归档：`dist/orangepi-zero3w-20261202-r4-api46/` 内有包、校验、组件锁、manifest 摘要、编译与测试日志、安装日志、Studio 联调及最终核对记录。
