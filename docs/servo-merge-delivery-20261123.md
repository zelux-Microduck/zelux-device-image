# 舵机功能合入配套交付（2026-11-23）

状态：候选组件已构建并验证装配，未正式发布、未部署机器人。机制以独立robotd仓库 docs/design/servo-studio-session.md 为准。

版本锁：Studio1.4.0、Agent1.7.0、Drivers1.5.0、robotd/robotctl 0.15.0+servo.v39.20261123（API39）。完整版本组合只以 components.lock.yaml 为准。

本地ARM候选包位于相邻zelux-robotd仓库 target/servo-v39-20261123/zelux-robotd-0.15.0+servo.v39.20261123-arm64.tar.gz。包SHA256：f098baf687f010d2d0a44ce4de719868c04414317474bb6a554d818d028539b5；可信manifest SHA256：4f9f9c6ef15e680e31d9874f43f8fc15e9ef374495d830a24f4664a8c629f129。必须使用这一批次清单，不沿用本轮早期候选哈希。

该包包含ARM64 robotd、robotctl、service、ONNX Runtime1.28.0及可信清单，不包含独立仓库源码。包还没有上传Release，不能认为另一台机器仅拉最新代码就能自动取得它。

本地完成装配目录：build/servo-merge-v39-final-20261123；这是被忽略的构建输出，不是新建源码仓库。后续打包时把ZELUX_COMPONENT_ROOT指向此目录，或用现有assemble-components工具从配套独立仓库及已解包ARM发布目录重新装配。不要覆盖已有目录来混用候选组件。

已验证：Linux Rust349通过/9忽略；ARM交叉构建；Python舵机及独立驱动定向92通过；Studio工具回归、语法检查；组件manifest校验。扩大Linux回归250通过/2个既有风扇测试夹具失败，不宣称全仓全绿。

尚未验证：真正设备安装、自主运动、中位偏移实物语义、滑块手感和机械限位、真实断连与掉包恢复。硬件验收必须固定支撑，先单颗小范围目标，再单颗卸力校准/回读/撤销，最后才做批量和恢复。校准不自动加力；首次进入维护不自动归位。
