# D1 HAT 分层代码回归记录

日期：2026-12-01。范围：按 `hat-layer-design.md` 实现的首期 D1/J7 功能。

## 验证结果

在 Linux 编译机的独立临时源码目录执行，未连接机器人硬件、未部署、未启用任何输出。

```bash
python3 zelux-device-image/tools/run-board-regression.py --require-dtc
```

命令退出码为 0：

| 检查 | 结果 |
| --- | --- |
| Image Python 测试 | 110 项通过，无跳过 |
| Fan Python 测试 | 64 项通过 |
| Agent 板卡/风扇/HAT 选定测试 | 43 项通过 |
| Drivers Python 测试 | 12 项通过 |
| Studio 脚本 | 13 项通过 |
| Shell 语法 | 5 项通过 |
| Linux payload 编码 | 41 个文件通过 |
| Protocol JSON/Schema | 19 个文件通过 |

以上 Python 选定测试共 229 项；设备树测试实际使用 dtc、fdtoverlay、fdtget 编译和应用 overlay。

另使用隔离安装的测试依赖补跑 Agent 全量测试：

```bash
python3 -m pytest zelux-device-agent/software/zeluxd/tests -q
```

结果：**347 passed, 38 subtests passed**，退出码 0。该套件与上述选定测试有重叠，数量不相加。
最初扩展测试因编译机缺少 pytest 无法导入一个测试模块；在临时目录补齐测试依赖后完整通过，未修改系统 Python 环境。
六个相关仓库的 `git diff --check` 均通过。

## 关键覆盖

- 自动检测主控；拒绝未知、冲突、身份缺失及保存身份不一致；网页不能指定主控覆盖检测。
- D1/J7 在两款主控上的逻辑路由、动态 PWM/GPIO 编号、可选 FG 及复用冲突。
- C1、自定义飞线、多 HAT、重复绑定和伪造资源的拒绝。
- 旧实例精确关联且保留参数；新实例禁用创建；显式启用前重新验证。
- 预览令牌超时、配置变化、事务失败补偿、不明写结果与只读核对。
- 重启时绑定校验、跨板逻辑草稿迁移，不复制旧 Linux 资源编号或启用状态。
- Agent → Drivers → Fan 跨层模拟调用；Studio 的只读主控、极性显式选择与设备树令牌流。

## 未由软件测试证明的内容

未打正式安装包、未部署到板卡、未进行接线、电平、转速、散热或运动验收。
J7.2 为 3.3V，不能视作通用 5V 风扇供电；实际转接、信号电平和 FG 上拉仍须核验。
Orange Pi 继续 manual；C1 尚未支持。没有更改 robotd 运动逻辑、模型或舵机参数。

部署与使用见 [D1 HAT 分层实现与使用](hat-layer-implementation.md)。
