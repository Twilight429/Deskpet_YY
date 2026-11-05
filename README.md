# 秧秧桌面同行 · Deskpet YY

Windows 原生悬浮桌宠概念原型，使用 Tkinter。点击小秧秧聊天，通过 DeepSeek 获取文字回复，再由本机 GPT-SoVITS v4 合成语音。

<img src="prototype/assets/yangyang_idle.png" alt="秧秧桌宠" width="220">

支持拖动、置顶、三种尺寸、眨眼、招手和空闲打盹；对话框内提供连接设置、语速调整、停止朗读与缓存重播。当前是简短角色口吻的普通聊天，剧情检索、长期记忆和完整人格审核尚未接入。保留的旧实验代码不参与桌宠运行。

## 快速开始：桌宠与文字聊天

需要 Windows、Git、包含 Tkinter 的 Python 3.10 及以上版本；需要语音时使用 Python 3.12。

```powershell
git clone https://github.com/Twilight429/Deskpet_YY.git
cd Deskpet_YY
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r prototype\requirements.txt
.venv\Scripts\python.exe prototype\pet_app.py
```

环境安装后也可双击 `prototype/Start.cmd`。点击宠物展开聊天，右上角进入“设置”，填写自己的 DeepSeek API Key；没有语音资源时请先关闭“自动朗读回复”。密钥可仅用于当前会话，也可选择 Windows 账户加密保存。

## 可选：安装本地语音

仓库不包含 Python/CUDA 环境、基础模型、角色权重或参考录音。已配置好的本机环境无需重装。

在项目根目录执行：

```powershell
py -3.12 v4\setup_runtime.py
```

脚本获取固定版本的官方 GPT-SoVITS 源码，建立独立环境，安装 PyTorch 2.6.0 CUDA 12.4 及依赖，按清单下载并校验基础模型。首次需要下载数 GB 文件，并预留约 10 GB 磁盘空间。该重建脚本已在现有环境执行文件检查；尚未在全新电脑完成安装验证。

将自己准备的语音文件按以下路径放置：

```text
v4/秧秧_ZH/
  秧秧_ZH-e10.ckpt
  秧秧_ZH_e10_s510_l32.pth
  reference_audios/中文/emotions/
    【默认】参考音频中实际说出的中文台词.wav
```

参考音频为 3 至 10 秒的 WAV，文件名需要对应其实际台词。角色权重与录音需自行准备，本仓库不提供下载。确认文件齐备：

```powershell
py -3.12 v4\setup_runtime.py --check
```

随后双击 `prototype/Start.cmd` 启动带语音的桌宠，或双击 `v4/Start-TTS.cmd` 打开独立试听窗口。支持 NVIDIA GPU，未检测到 CUDA 时使用 CPU；首次加载和合成较慢。当前语音主要验证纯中文输入。

## 仓库内容与本机数据

| 路径 | 内容 |
| --- | --- |
| `prototype/` | 桌宠、聊天与设置、DeepSeek 接口、语音进程、测试 |
| `prototype/assets/` | 四张透明角色姿态图与设计说明 |
| `prototype/prompts/` | 后续人格实验素材，当前直连聊天未加载 |
| `v4/` | TTS 适配器、原生试听界面、环境重建与模型下载脚本 |
| `docs/` | 使用与接入说明 |

Git 仅保存源码、说明和角色图片。`v4/runtime/`、`v4/秧秧_ZH/`、`prototype/data/`、输出日志、历史压缩包和本地原始资料均已忽略。本地已有文件仍然保留；下载缓存不属于项目源码。

在线聊天会向 DeepSeek 发送本轮输入、简短角色提示与最近六轮对话。聊天原文仅保存在内存中；加密连接配置、语音缓存和诊断日志位于 `prototype/data/`，不要上传这个目录。语音推理在本机运行。

## 验证与说明

```powershell
.venv\Scripts\python.exe -m unittest discover -s prototype -p "test_*.py" -v
.venv\Scripts\python.exe prototype\pet_app.py --ui-smoke
```

语音环境安装后，可执行 `v4\runtime\python-env\Scripts\python.exe -m unittest discover -s v4 -p "test_*.py" -v` 检查 TTS 适配器。

详细操作见 [桌宠说明](prototype/README.md)、[LLM 与语音接入说明](docs/对话语音接入说明.md)、[TTS 说明](v4/README-TTS.md) 和 [空间管理](docs/仓库与空间管理.md)。

本项目为非官方概念验证，与《鸣潮》开发商无关联。角色图片为参考角色形象生成的概念素材，来源与提示词见 [图像说明](prototype/assets/PET_ART_NOTES.md)。GPT-SoVITS 源码与基础模型在安装时从上游获取，其许可与使用条件见上游项目和模型仓库。
