# Windows 安装指南

[English](../windows-installation.md) | [中文](./windows-installation.md)

---

本指南将手把手教你在 Windows 上安装 PPT Master。按顺序操作，10 分钟内即可跑通第一份 PPT。

---

## 步骤 1 — 安装 Python（必须）

Python 是唯一的硬性要求。

1. 前往 **[python.org/downloads](https://www.python.org/downloads/)**，下载 **Python 3.10–3.14** 的标准 **Windows installer (64-bit / x64)** 安装包。不要装高于 3.14 的版本；**Windows 11 on ARM** 设备也请选 **64-bit（x64）** 安装包，不要选 ARM64——部分依赖目前没有 `win_arm64` 预编译包，pip 会转去本地编译并失败（见[常见问题](#pip-install-编译源码包失败)）。

2. **⚠️ 关键步骤：安装时务必勾选 "Add python.exe to PATH"** — 这是 Windows 上最常见的安装失误，不勾的话后面每一步都会出问题。

3. 安装完成后，打开 **PowerShell**（在开始菜单搜索「PowerShell」）并验证：

   ```powershell
   python --version
   ```

   应该看到 `Python 3.12.x` 之类的输出。如果提示「未找到」或弹出 Microsoft Store，见下方[常见问题](#python-未找到或弹出-microsoft-store)。

> **💡 提示**：Anaconda / Miniconda 安装的 Python 也可以用，只要 `python --version` 显示 3.10–3.14 即可。

---

## 步骤 2 — 下载项目

**方式 A — 下载 ZIP**（最简单）：

1. 打开 [GitHub](https://github.com/hugohe3/ppt-master)（中国大陆也可使用 [AtomGit 镜像](https://atomgit.com/hugohe3/ppt-master)）
2. 点击绿色 **Code** 按钮 → **Download ZIP**
3. 解压到 `C:\Users\你的用户名\ppt-master`

**方式 B — Git Clone**（需要 [Git](https://git-scm.com/downloads)）。下面两条 clone 命令任选其一：

```powershell
# GitHub
git clone https://github.com/hugohe3/ppt-master.git
```

```powershell
# AtomGit 镜像
git clone https://atomgit.com/hugohe3/ppt-master.git
```

然后进入克隆出的目录：

```powershell
cd ppt-master
```

---

## 步骤 3 — 安装依赖和推荐字体

```powershell
cd C:\Users\你的用户名\ppt-master   # ← 替换为你的实际路径
pip install -r requirements.txt
python skills/ppt-master/scripts/font_assets.py install
```

> 如果 `pip` 无法识别，用 `python -m pip install -r requirements.txt`。

字体安装命令会把 18 个精选 OFL-1.1 开源字体家族（23 个 TTF 文件，含 3 款真斜体）装到 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`，仅为当前用户注册，无需管理员权限。每个字体旁的 `installed` 或 `up-to-date` 表示已安装或已是相同版本。若已打开的应用里看不到新字体，请重新打开应用。

在每台改稿电脑上安装同一套字体，原始 SVG、实时预览、PowerPoint、WPS 和 Keynote 就能 1:1 匹配字体，本地编辑时也能输入嵌入子集之外的新字。即使跳过本地安装，导出 PPTX 时仍会为文稿用到且可获取的精选字体自动嵌入轻量 EOT v2.1 子集。

运行 `python skills/ppt-master/scripts/font_assets.py uninstall` 只会卸载本工具安装后未改动的字体，保留下载缓存。

---

## 步骤 4 — 验证安装

```powershell
python skills/ppt-master/scripts/preflight.py --profile quick
# 若已安装全部依赖（含可选转换器与 PyMuPDF），也可运行完整检查：
python skills/ppt-master/scripts/preflight.py --all
```

✅ 输出 `[OK] PPT Master environment ready` → 核心环境没问题。

❌ 报错 → 见下方[常见问题](#常见问题)。

---

## 步骤 5 — 跑一个最小示例

前四步已经装好了 Python 环境与项目文件，接下来需要让 AI Agent 访问这个项目文件夹：

1. **在支持 Agent 的 AI 工具中打开/添加工作目录**（Claude Code、Codex、Cursor、VS Code agent、DeepSeek Harness / DSH 等具备本地文件读写和命令执行能力的工具均可）：
   - IDE / 桌面端工具：通过 **打开文件夹（Open Folder）** 或 **添加工作区（Add Workspace）** 选中刚才下载的 `ppt-master` 文件夹；
   - CLI 工具：在终端先 `cd` 到该目录再启动。
   - **确认选对了目录层**：打开的文件夹里应该能直接看到 `AGENTS.md`、`requirements.txt` 和 `skills` 文件夹（如果下载 ZIP 解压出了嵌套目录如 `ppt-master\ppt-master-main\`，请选中里面真正包含 `AGENTS.md` 的那一层）。

2. **新建对话并输入测试提示词**：

```
请以“Hello World”为主题生成一个 3 页测试 PPT，包含封面、内容页和封底。
```

> **如果 AI 没有自动按 PPT Master 工作流执行**（例如首次在 DSH 等工具中使用、或未自动发现 `skills/ppt-master/SKILL.md`），可直接发这段显式引导提示词：
>
> ```
> 请先阅读当前目录的 AGENTS.md 和 skills/ppt-master/SKILL.md，严格按照 PPT Master 的工作流，以“Hello World”为主题生成一个 3 页测试 PPT（包含封面、内容页和封底），使用本机已装好依赖的 Python。
> ```
>
> 想把 PPT Master 配置到 DSH 等工具的全局 Skill 目录以便在任意工作区调用，见[常见问题：在 DSH 等桌面 / Web Agent 中使用](./faq.md#q-怎么在-deepseek-harnessdsh这类桌面--web-agent-工具里使用-ppt-master)。

默认使用[快速模式](./getting-started.md#快速模式)，直接创作并导出。若想体验[常规模式](./getting-started.md#常规模式)，可以要求先审阅大纲或选择设计方向。

跑完后应看到：

- `exports/` 下出现由项目转换器从 `svg_output/` 生成的原生 DrawingML `.pptx`，并能在 PowerPoint 中打开、逐元素编辑。

文件能打开就说明**验证成功**。快速模式跳过 `finalize_svg.py`。只有常规模式会单独生成 `svg_final/` 预览，可将预览作为 SVG 图片手动插入 PowerPoint。手工“转换为形状”不在支持范围。

---

## 步骤 6 — 可选增强（大多数用户可以跳过）

装好 Python 和 `requirements.txt` 后，生成 PPT 的全部功能已经就绪。PPTX 导出直接写入原生 DrawingML 形状，不需要 CairoSVG、GTK 或另一套 SVG 栅格化环境。下面只保留一种**边缘场景的备用工具**——遇到对应需求时再装。

| 增强项 | 只在以下情况才装 | 安装方式 | 验证 |
|--------|-----------------|---------|------|
| **Pandoc** — 旧格式文档 | 你需要转 `.doc`、`.odt`、`.rtf`、`.tex`、`.rst`、`.org`、`.typ`。`.docx`/`.html`/`.epub`/`.ipynb` 已由 Python 原生处理。 | [pandoc.org](https://pandoc.org/installing.html) 下载 `.msi` 安装 | `pandoc --version` |

---

## 常见问题

### `python` 未找到或弹出 Microsoft Store

**原因：** Python 没有加入系统 PATH。

**方法 1** — 重新运行 Python 安装程序，选择 **Modify**，确保勾选 **"Add Python to environment variables"**。

**方法 2** — 手动添加 PATH：
1. 先在 PowerShell 中运行 `where python`，记下输出的路径（如 `C:\Users\你的用户名\AppData\Local\Programs\Python\Python312\python.exe`）
2. 开始菜单搜索「环境变量」
3. 找到 `Path` → **编辑** → 新增上面路径的**目录部分**及其 `Scripts` 子目录：
   ```
   C:\Users\你的用户名\AppData\Local\Programs\Python\Python312
   C:\Users\你的用户名\AppData\Local\Programs\Python\Python312\Scripts
   ```
4. 确定，**重启 PowerShell**

**方法 3** — 试试 `python3` 或 `py` 命令。

### 命令里的 `python3` 报错（exit 49 / 弹 Microsoft Store）

python.org 安装包只装了 `python.exe`，没有 `python3.exe`。**把命令里的 `python3` 换成 `python` 即可**（AI 通常也会自动改用 `python` 继续）。

### `pip install` 报权限错误

```powershell
pip install --user -r requirements.txt
```

或以管理员身份运行 PowerShell。

### `pip install` 网络问题

```powershell
# 清华镜像（国内推荐）
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 代理
pip install -r requirements.txt --proxy http://your-proxy:port
```

### `pip install` 编译源码包失败

典型报错：`No matching distribution found for Cython>=3.0`、`Microsoft Visual C++ 14.0 or greater is required`、`Failed building wheel for PyYAML`、`Failed to build skia-pathops uharfbuzz`。

先检查当前 Python 的版本与架构：

```powershell
python -c "import sys, sysconfig; print(sys.version); print(sysconfig.get_platform())"
```

- **Python 版本高于 3.14**（例如 3.15）：至少一个依赖尚未为该版本提供预编译包，pip 会退回本地编译。卸载该 Python（设置 → 应用），按[步骤 1](#步骤-1--安装-python必须)安装标准 **64-bit（x64）** 版 Python 3.14，确认 `python --version` 显示 3.14 后重新执行步骤 3。
- **架构输出为 `win-arm64`（Windows on ARM）**：`skia-pathops` 和 `uharfbuzz` 在 PyPI 上未提供 `win_arm64` 预编译包，且仅安装 Microsoft C++ Build Tools **不能**可靠解决（`skia-pathops` 上游构建脚本在 64 位 Windows 上默认按 `x64` 目标编译）。在 **Windows 11 on ARM** 上（Windows 10 on ARM 不支持 x64 仿真），建议保留现有 ARM64 Python，另装一份标准 **Windows installer (64-bit / x64)** 版 Python 3.10–3.14，为 PPT Master 单独创建 x64 虚拟环境：

  ```powershell
  # 替换为本机实际安装的 x64 python.exe 路径
  $x64Python = "C:\Users\你的用户名\AppData\Local\Programs\Python\Python314\python.exe"
  & $x64Python -c "import sys, sysconfig; print(sys.version); print(sysconfig.get_platform())"  # 应输出 win-amd64
  & $x64Python -m venv .venv-x64
  .\.venv-x64\Scripts\python.exe -m pip install -r requirements.txt
  .\.venv-x64\Scripts\python.exe skills/ppt-master/scripts/font_assets.py install
  .\.venv-x64\Scripts\python.exe skills/ppt-master/scripts/preflight.py --all
  ```

  在对话中告诉 AI Agent 使用 `.venv-x64\Scripts\python.exe` 的完整路径运行 PPT Master 脚本（或写进工作目录的 `CLAUDE.md` / `AGENTS.md`）；后续运行 `update_repo.py` 更新时也请使用同一个解释器，避免依赖装回全局环境。详见[常见问题：虚拟环境](./faq.md#q-可以把依赖安装到-python-虚拟环境里吗)。

### `ModuleNotFoundError`

常见有两种原因：

- **PowerShell 里 `pip` 与 `python` 不是同一个环境**：改用 `python -m pip install -r requirements.txt` 确保装到同一个解释器。
- **步骤 4 在 PowerShell 通过，但 AI 工具里运行时仍报缺包**：部分桌面端 Agent（如 DSH Desktop）自带独立 Python，与你步骤 3 安装依赖的 Python 不是同一个。先在通过步骤 4 的 PowerShell 里查出解释器绝对路径：

  ```powershell
  python -c "import sys; print(sys.executable)"
  ```

  然后在对话里告诉 AI：`运行 PPT Master 脚本时请统一使用这个 Python 解释器：<粘贴输出的 python.exe 完整路径>`。

### `import fitz` 失败

1. 升级 pip：`python -m pip install --upgrade pip`
2. 预编译包：`pip install PyMuPDF --only-binary :all:`
3. 仍失败 → 安装 [Visual C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)

### PowerShell「脚本运行被禁用」

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

---

## 还是搞不定？

- 📖 [常见问题 (FAQ)](./faq.md)
- 🐛 [GitHub Issues](https://github.com/hugohe3/ppt-master/issues) — 附上 Python 版本、Windows 版本和完整报错
- 💬 [GitHub Discussions](https://github.com/hugohe3/ppt-master/discussions)
