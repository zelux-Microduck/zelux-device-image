# 独立模型候选包与镜像装配

日期：2026-11-25。模型权重归 zelux-policies，驱动/控制程序归 zelux-robotd；镜像仓库只接收独立交付，不编译或复制模型推理实现。

## 两种组件

- robotd 交付目录必须包含 robotd-component.json，覆盖 bin/robotd、bin/robotctl、运行库、service、默认配置与来源摘要。HD1910 v2 r1 打包器直接生成此格式，解包后可用现有 robotd_component.py 装配。
- 模型候选以独立 tar.gz 交付，必须提供外部确认的整个归档 SHA256。policy_component.py 校验归档成员类型、路径、重复项、大小、完整清单和文件摘要，再生成 policy-component.json。

传入归档自己附带的哈希只能检查损坏，不证明来源可信。生产签名发布仍需独立发布流程；当前模型许可确认前不可公开上传。

## 装配

从可信交付解包 robotd（先验证整个归档摘要，不解包未校验的来源），读取并确认 robotd-component.json 摘要后：

~~~sh
ROBOTD_RELEASE_DIR=/artifacts/robotd-v2-r1 \
ROBOTD_MANIFEST_SHA256=<可信 robotd-component.json 摘要> \
POLICIES_BUNDLE=/artifacts/zelux-policies-walk-v2-r1.tar.gz \
POLICIES_SHA256=<可信模型归档摘要> \
OUTPUT="$PWD/out/components-hd1910-v2-r1" \
bash tools/assemble-components.sh
~~~

OUTPUT 必须是仓库内尚不存在的目录，其父目录先准备好。脚本装配 Agent/Studio/Drivers/Fan 与独立 robotd，再装配可选 policies，并更新装配锁定及输出中的锁副本。

根 components.lock.yaml 的 policies=none 表示不携带模型；没有模型组件时旧镜像仍合法。若已选择模型则必须提供匹配组件，缺失不允许静默降级为 none。模型 pin 字段为 policies 与 policies_manifest_sha256；robotd 仍使用既有版本和清单 pin。

模型所需 profile 必须明确出现在 robotd execution_profiles，且满足该 profile 所需 API。不能仅看到 API 号大或二进制存在就推断兼容。

## 安装行为与回退

build-image.sh、build-from-armbian.sh 和 install.sh 均先校验候选及运行时能力；离线 pack 会携带模型组件和校验工具。安装只增加：

~~~text
/opt/robot/policies/candidates/<模型版本>-<profile>-<归档摘要前12位>/
~~~

不会写入或切换 /opt/robot/policies/current，不修改 /etc/robot/robotd.toml，不修改本机 IMU/舵机标定，也不启动或启用策略。相同候选可重复安装；已有目标内容被改动则拒绝覆盖。

候选安装后若整个设备安装后续失败，候选目录可能仍保留；它未被选择，不影响 current。现有回滚恢复 live robotd 链接与配置，候选可供人工核对，不承诺把候选缓存一并删除。不要在回滚脚本中删除整个 policies 目录。

选择模型是独立、有确认的配置步骤，遵循 zelux-policies/docs/WALK-V2-VALIDATION.md。不能把“镜像装了模型”当作“允许运动”。

## 发布边界

本轮完成可选模型的装配、校验、能力匹配与安装代码，保持 motion_validated=false。根锁更新为支持 v2 的 r1 robotd 候选，但 policies=none 仍不选择新模型；携带模型的专属锁副本由显式装配命令产生。缓存的旧 components 必须重新装配，不能仅拉源码就当作已更新二进制。正式发布前需唯一的 image 版本、匹配锁文件、来源签名/许可和设备验收。本轮不烧录完整磁盘镜像、不部署设备。
