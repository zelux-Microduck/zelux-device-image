# 离线语音资源与署名

标准镜像随附语音包装载工具。模型与推理程序由该工具按照固定 URL 和 SHA-256 单独获取。此目录随安装器提供，便于离线查看。模型作者、用途和授权信息分别列在下表。

| 资源 | 随附资料与来源 |
|---|---|
| SenseVoiceSmall 识别权重 | 模型由 FunASR / FunAudioLLM 发布，sherpa-onnx 提供 ONNX 转换。随附 `FunASR-MODEL_LICENSE.txt`。参见[原模型](https://huggingface.co/FunAudioLLM/SenseVoiceSmall)、[转换来源](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/2365baeacb507f821a0c8120fcee3d484dba7a07)与[模型协议](https://github.com/modelscope/FunASR/blob/58830eca4012644aac0c3218c3ccc7d98f003fda/MODEL_LICENSE)。 |
| 中文关键词检测 | `WenetSpeech-KWS-README.md` 取自固定 SHA 的 KWS 上游归档，注明 WenetSpeech L、icefall 和 Apache License 2.0；随附 `Apache-2.0.txt`。[模型页](https://www.modelscope.cn/models/pkufool/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01) |
| Huayan medium 中文合成音色 | 保留上游 `Huayan-MODEL_CARD`，卡片将训练数据许可列为 `Unknown`。公开再分发该音色前应向发布方确认权重与训练音色的授权。[固定版本模型卡](https://huggingface.co/rhasspy/piper-voices/blob/3aa81dc90fa03bbac332095ba85e1f705d495d13/zh/zh_CN/huayan/medium/MODEL_CARD) |
| Piper 与其原生依赖 | 固定 Piper 发布的 MIT 文本见 `Piper-LICENSE.md`。ARM64 压缩包还含 eSpeak NG、piper-phonemize、ONNX Runtime 和 Tashkeel 模型。这些组件有各自的条款。发布含此压缩包的镜像或离线介质时须另外核对各组件的版权声明、对应源码与再分发要求。[Piper 原始发布](https://github.com/rhasspy/piper/releases/tag/2023.11.14-2) |
| sherpa-onnx 与 NumPy | 保留 Python wheel 内的许可证和第三方声明。sherpa-onnx 项目许可证见 `Apache-2.0.txt`。预编译 core wheel 中的原生依赖须按其实际版本补齐相应资料。[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/tree/v1.12.39)、[NumPy](https://github.com/numpy/numpy/tree/v2.2.6) |
| 可选 Qwen2.5 0.5B 与 llama.cpp | GGUF 权重附 `Qwen-LICENSE.txt`，llama.cpp 的 LICENSE 位于下载归档内。重新打包所选运行库时一并保留该构建的第三方声明。[模型固定版本](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67)、[llama.cpp 发布](https://github.com/ggml-org/llama.cpp/releases/tag/b9500) |
| 机器人抚摸检测与音效 | 抚摸 ONNX 随 robotd 源码树的 `pet-detect/models/pet_detect.onnx` 交付。模块 README 标注其移植来源；robotd 发布目录的 `licenses/` 包含代码和 ONNX Runtime 的声明，`robotd-component.json` 固定模型哈希。预装权重公开再分发时还应保留可核实的权重来源及授权。音效由安装在设备上的 `sounds` 根据种子合成。[上游机器人项目](https://github.com/pollen-robotics/microduck)、[抚摸检测项目](https://github.com/apirrone/microduck_pet_detect) |
