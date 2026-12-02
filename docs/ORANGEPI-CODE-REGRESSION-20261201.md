# Orange Pi 适配代码回归记录

日期：2026-12-01。结论：代码级回归通过；未部署，未进行目标板实机验收。

## 环境与执行

- 在 Linux 编译机独立目录 `/tmp/zelux-board-regression.mKDFrW` 运行当前工作树快照。
- 包含 Image、Fan、Agent、Drivers、Studio、Protocol 六个相邻源码仓库。
- dtc/fdtoverlay/fdtget 1.7.0 来自发行版软件包，下载并解压到测试目录；未安装到系统。
- Node 18.19.1。Studio 显式声明 ESM，旧 Node 不再把页面 `.js` 误当 CommonJS。
- 测试命令：`python3 zelux-device-image/tools/run-board-regression.py --require-dtc`。
- 最终退出码：0。

## 结果

| 测试集合 | 结果 |
| --- | --- |
| Image 全部单元/打包测试 | 101 通过，无跳过 |
| Fan 全部测试 | 61 通过，无跳过 |
| Agent 板卡、风扇 API 与跨层测试 | 30 通过，无跳过 |
| Drivers 风扇测试 | 12 通过，无跳过 |
| Python 合计 | 204 通过 |
| Studio 测试脚本 | 12 个全部通过 |
| 安装器、两个镜像构建器、firstboot、deps 的 bash 语法 | 5 个全部通过 |
| Linux payload 编码 | 40 个文件通过 |

包含真实 dtc 编译三个 overlay；真实 fdtoverlay 将 Orange Pi overlay 应用到
vendor 结构夹具，确认 PE3/PWM0 channel0 生效，其他 PWM 通道与引脚不变。
其他用例覆盖默认 PB4 不能作为 HAT 就绪、动态 pwmchip/GPIO base、SPI 占用拒绝、
板卡隔离、首启顺序、部分 venv 与实际 import/版本/WebSocket 探测、迁移确认/备份/
并发编辑拒绝/失败回滚/权限保持，以及 Orange Pi 风扇在 Agent/Drivers/Fan 间创建与调速。

风扇测试会故意注入权限错误；控制器记录的 PermissionError 回溯属于测试预期，
不是实机风扇故障，也不改变最终通过结果。

## 边界和下一阶段

没有连接目标机器人执行安装、服务重启、重启、串口初始化、PWM 输出、舵机或运动指令。
没有创建正式发布包、提交或推送代码。旧 dist 安装包不包含这些新增实现；部署前必须
重新装配当前 Agent、Drivers、Studio、Fan、Protocol 与 Image，使用已确认的 robotd
交付物，不因板卡收尾而改变运动算法或策略。

Orange Pi 保留 `manual`。下一阶段按[适配收尾与验收](orangepi-closeout.md)完成设备
验收，保存真实证据后才能另行提交 `supported` 状态。
