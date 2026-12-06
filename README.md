# 时空圆桌 (Shikong Roundtable)

## English

Run an AI roundtable in your terminal or browser. Choose three fictional default roles or name your own guests, add background notes and interrupt a discussion while it runs. The app saves Markdown transcripts and can generate SVG summary cards for Obsidian.

**Screenshot placeholder** · A discussion with three fictional roles and a user reply.

Requires Python 3.9 or newer. From this directory:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python roundtable.py --web
```

Set `DEEPSEEK_API_KEY` in your environment or add an assignment to your local `.env` before asking for an AI response. Visit `http://127.0.0.1:8766`. Run `python roundtable.py` for the terminal version. On macOS with Xcode Command Line Tools, `python install-roundtable-macos.py` builds and installs Start and Stop apps in `~/Applications`. For Finder launch, use the project's local `.env` for the credential and rerun the installer if the port changes.

| Option | Purpose |
| --- | --- |
| `ROUNDTABLE_VAULT` | Background-note root. Defaults to project `data/`. |
| `ROUNDTABLE_OUTPUT_DIR`, `ROUNDTABLE_CARD_DIR` | Transcript and card directories, defaulting to `roundtables/` and `roundtable-cards/` in the configured vault. |
| `ROUNDTABLE_ASSET_DIR` | Optional local `roundtable-logo.png` and `stickers/` directory. |
| `ROUNDTABLE_PORT` | Loopback port. Defaults to `8766`. |
| `ROUNDTABLE_MODEL`, `ROUNDTABLE_LONG_MODEL` | DeepSeek models shown in the selector. |

AI agents helped build the persona and prompt system, the browser discussion controls, and Markdown export.

## 中文

在终端或浏览器里召开 AI 多角色圆桌。可使用三位虚构角色、指定嘉宾、加载知识库内的背景材料，并在讨论中插话。纪要保存为 Markdown，讨论完成后可生成 SVG 知识卡。

**截图占位** · 三位虚构角色讨论同一个议题，用户插话后继续。

使用 Python 3.9 或更新版本。按上方命令安装依赖，复制 `.env.example`，在本地 `.env` 中把 `DEEPSEEK_API_KEY` 写成赋值行，或通过环境变量设置。运行 `python roundtable.py --web` 后访问 `http://127.0.0.1:8766`，直接运行脚本则进入终端交互。macOS 安装 Xcode Command Line Tools 后可用安装脚本在 `~/Applications` 生成启动和停止应用，通过 Finder 启动时使用项目本地的 `.env`，修改端口后重新安装。

`ROUNDTABLE_VAULT` 指定背景材料根目录，默认 `data/`。`ROUNDTABLE_OUTPUT_DIR` 和 `ROUNDTABLE_CARD_DIR` 指定纪要与卡片目录。`ROUNDTABLE_ASSET_DIR` 可提供自备的 Logo 和贴图。`ROUNDTABLE_PORT` 设置本机端口，两个 `ROUNDTABLE_*MODEL` 变量设置模型。选择背景材料并开始生成后，材料会作为上下文发送给模型。

AI 智能体协助实现了角色提示词、浏览器讨论流程和 Markdown 导出。
