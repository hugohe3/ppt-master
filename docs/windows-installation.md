# Windows Installation Guide

[English](./windows-installation.md) | [Chinese](./zh/windows-installation.md)

---

This guide walks you through installing PPT Master on Windows step by step. Follow along and you'll have a working setup in under 10 minutes.

---

## Step 1 — Install Python (Required)

Python is the only hard requirement.

1. Go to **[python.org/downloads](https://www.python.org/downloads/)** and download a standard **Windows installer (64-bit / x64)** for **Python 3.10–3.14**. Avoid releases newer than 3.14, and on **Windows 11 on ARM** still choose the **64-bit (x64)** installer rather than ARM64 — several dependencies do not publish prebuilt `win_arm64` wheels, so `pip install` falls back to compiling from source and fails (see [Troubleshooting](#pip-install-fails-building-a-package-from-source)).

2. **⚠️ CRITICAL: Check "Add python.exe to PATH"** during installation — this is the single most common mistake on Windows. Skipping this will break every step that follows.

3. After installation, open **PowerShell** (search "PowerShell" in Start menu) and verify:

   ```powershell
   python --version
   ```

   You should see `Python 3.12.x` or similar. If you see "Python was not found" or it opens the Microsoft Store, see [Troubleshooting](#python-was-not-found-or-opens-microsoft-store) below.

> **💡 Tip**: Python installed via Anaconda or Miniconda works too — just make sure `python --version` shows 3.10–3.14.

---

## Step 2 — Download the Project

**Option A — Download ZIP** (easiest):

1. Go to [github.com/hugohe3/ppt-master](https://github.com/hugohe3/ppt-master), or use the [AtomGit mirror](https://atomgit.com/hugohe3/ppt-master) in mainland China
2. Click the green **Code** button → **Download ZIP**
3. Unzip to `C:\Users\YourName\ppt-master`

**Option B — Git Clone** (requires [Git](https://git-scm.com/downloads)). Run one of these clone commands:

```powershell
# GitHub
git clone https://github.com/hugohe3/ppt-master.git
```

```powershell
# AtomGit mirror
git clone https://atomgit.com/hugohe3/ppt-master.git
```

Then enter the cloned folder:

```powershell
cd ppt-master
```

---

## Step 3 — Install Dependencies and Recommended Fonts

```powershell
cd C:\Users\YourName\ppt-master   # ← adjust to your actual path
pip install -r requirements.txt
python skills/ppt-master/scripts/font_assets.py install
```

> If `pip` is not recognized, try `python -m pip install -r requirements.txt`.

The font command installs 18 curated OFL-1.1 open-source families (23 TTFs, including 3 true italics) in `%LOCALAPPDATA%\Microsoft\Windows\Fonts` and registers them for your account. No administrator rights are required. Look for `installed` or `up-to-date` next to each font. Reopen any apps that were running during installation if the fonts don't appear.

Installing the same fonts on each editing computer enables a 1:1 font match across raw SVGs, Live Preview, PowerPoint, WPS and Keynote. You can type new characters beyond the embedded subset. Even without local installation, PPTX export automatically embeds lightweight EOT v2.1 subsets of the available catalog fonts used in the deck.

To remove only unchanged copies installed by PPT Master and keep the download cache, run `python skills/ppt-master/scripts/font_assets.py uninstall`.

---

## Step 4 — Verify Your Setup

```powershell
python skills/ppt-master/scripts/preflight.py --profile quick
# Or check every dependency (including optional converters and PyMuPDF):
python skills/ppt-master/scripts/preflight.py --all
```

✅ Output: `[OK] PPT Master environment ready` → you're good.

❌ Error → see [Troubleshooting](#troubleshooting) below.

---

## Step 5 — Run a Minimal Example

Steps 1–4 set up Python and the project files. Next, point your AI agent at this folder:

1. **Open or add the project folder in an agent-capable AI tool** (Claude Code, Codex, Cursor, a VS Code agent, DeepSeek Harness / DSH, or any other tool that can read/write local files and run shell commands):
   - IDE / desktop apps: use **Open Folder** or **Add Workspace** and select your `ppt-master` folder;
   - CLI agents: `cd` into the folder before launching.
   - **Check the folder level**: the folder you open should directly contain `AGENTS.md`, `requirements.txt`, and `skills/` (if a ZIP extracted an extra wrapper such as `ppt-master\ppt-master-main\`, select the inner folder that actually contains `AGENTS.md`).

2. **Start a new chat and send the test prompt**:

```
Make a 3-slide test deck about "Hello World" with a cover, a content slide, and a closing slide.
```

> **If the agent does not automatically follow the PPT Master workflow** (for example on a first run in DSH or another host that has not auto-discovered `skills/ppt-master/SKILL.md`), send this explicit starter prompt instead:
>
> ```
> Read AGENTS.md and skills/ppt-master/SKILL.md in the current folder first, then follow the PPT Master workflow to make a 3-slide test deck about "Hello World" (cover, content slide, closing slide) using the local Python where dependencies are installed.
> ```
>
> To register PPT Master as a global skill in DSH or similar hosts so it works from any workspace, see [FAQ: Using PPT Master in DSH and similar desktop / web agents](./faq.md#q-how-do-i-use-ppt-master-in-desktop--web-agents-such-as-deepseek-harness-dsh).

[Quick Mode](./getting-started.md#quick-mode) runs by default and goes directly to authoring and export. To try [Guided Mode](./getting-started.md#guided-mode), ask to review the outline or choose a design first.

When it finishes, you should see:

- A native DrawingML `.pptx` under `exports/`, generated from `svg_output/`, that opens in PowerPoint and remains editable element by element.

If the file opens, **you're done.** Quick Mode skips `finalize_svg.py`. Only Guided Mode runs that separate `svg_final/` preview step. You can insert the previews as SVG pictures. Manual **Convert to Shape** is outside the supported workflow.

---

## Step 6 — Optional Enhancements (most users can skip this)

With Python and `requirements.txt` installed, you already have everything needed to generate presentations. PPTX export writes native DrawingML shapes, so it does not require CairoSVG, GTK, or a separate SVG rasterization stack. The item below is an **edge-case fallback** — install it only if you hit the specific scenario.

| Enhancement | Install only if… | How to install | Verify |
|-------------|-----------------|----------------|--------|
| **Pandoc** — legacy document formats | You need to convert `.doc`, `.odt`, `.rtf`, `.tex`, `.rst`, `.org`, or `.typ`. `.docx`/`.html`/`.epub`/`.ipynb` work natively in Python. | Download `.msi` from [pandoc.org](https://pandoc.org/installing.html) | `pandoc --version` |

---

## Troubleshooting

### `python` was not found or opens Microsoft Store

**Cause**: Python isn't in your system PATH.

**Fix 1** — Re-run the Python installer → **Modify** → check **"Add Python to environment variables"**.

**Fix 2** — Manually add to PATH:
1. Run `where python` in PowerShell first to find the actual path (e.g. `C:\Users\YourName\AppData\Local\Programs\Python\Python312\python.exe`)
2. Search "Environment Variables" in Start menu
3. Find `Path` → **Edit** → add the **directory** from step 1 and its `Scripts` subfolder:
   ```
   C:\Users\YourName\AppData\Local\Programs\Python\Python312
   C:\Users\YourName\AppData\Local\Programs\Python\Python312\Scripts
   ```
4. Click OK, then **restart PowerShell**

**Fix 3** — Try `python3` or `py` instead.

### A `python3` command fails (exit 49 / opens Microsoft Store)

The python.org installer ships `python.exe` but not `python3.exe`. **Just replace `python3` with `python` in the command** (the AI agent usually switches to `python` and continues on its own too).

### `pip install` fails with permission errors

```powershell
pip install --user -r requirements.txt
```

Or run PowerShell as Administrator.

### `pip install` fails due to network issues

```powershell
# Tsinghua PyPI mirror
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# Proxy
pip install -r requirements.txt --proxy http://your-proxy:port
```

### `pip install` fails building a package from source

Typical messages: `No matching distribution found for Cython>=3.0`, `Microsoft Visual C++ 14.0 or greater is required`, `Failed building wheel for PyYAML`, `Failed to build skia-pathops uharfbuzz`.

Check both your Python version and architecture first:

```powershell
python -c "import sys, sysconfig; print(sys.version); print(sysconfig.get_platform())"
```

- **Python is newer than 3.14** (for example 3.15): at least one dependency does not yet ship prebuilt wheels for that version, so pip falls back to compiling from source. Uninstall that Python (Settings → Apps), install standard **64-bit (x64)** Python 3.14 as in [Step 1](#step-1--install-python-required), confirm `python --version` shows 3.14, then rerun Step 3.
- **Output shows `win-arm64` (Windows on ARM)**: `skia-pathops` and `uharfbuzz` do not publish `win_arm64` wheels on PyPI, and installing Microsoft C++ Build Tools is **not** a reliable fix (upstream `skia-pathops` targets `x64` rather than `arm64` on 64-bit Windows). On **Windows 11 on ARM** (Windows 10 on ARM does not support x64 emulation), keep your existing ARM64 Python, install a standard **Windows installer (64-bit / x64)** for Python 3.10–3.14 alongside it, and create a dedicated x64 virtual environment for PPT Master:

  ```powershell
  # Replace with the actual path to your installed x64 python.exe
  $x64Python = "C:\Users\YourName\AppData\Local\Programs\Python\Python314\python.exe"
  & $x64Python -c "import sys, sysconfig; print(sys.version); print(sysconfig.get_platform())"  # must print win-amd64
  & $x64Python -m venv .venv-x64
  .\.venv-x64\Scripts\python.exe -m pip install -r requirements.txt
  .\.venv-x64\Scripts\python.exe skills/ppt-master/scripts/font_assets.py install
  .\.venv-x64\Scripts\python.exe skills/ppt-master/scripts/preflight.py --all
  ```

  Tell your AI agent to run PPT Master scripts with the full path to `.venv-x64\Scripts\python.exe` (or write that instruction into your working folder's `CLAUDE.md` / `AGENTS.md`), and run `update_repo.py` with the same interpreter so future dependency syncs stay inside this environment. See [FAQ: Using a virtual environment](./faq.md#q-can-i-install-the-dependencies-in-a-python-virtual-environment).

### `ModuleNotFoundError`

Two common causes:

- **`pip` and `python` point to different environments in PowerShell**: run `python -m pip install -r requirements.txt` so packages install into the matching interpreter.
- **Step 4 passes in PowerShell, but the AI tool still reports missing packages**: some desktop agents (such as DSH Desktop) bundle their own Python instead of using the one from Step 3. Run this in the PowerShell where Step 4 passed:

  ```powershell
  python -c "import sys; print(sys.executable)"
  ```

  Then tell the agent: `Run all PPT Master scripts with this Python interpreter: <paste the full python.exe path>`.

### `import fitz` fails

1. Upgrade pip: `python -m pip install --upgrade pip`
2. Pre-built wheel: `pip install PyMuPDF --only-binary :all:`
3. Still failing → install [Visual C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)

### PowerShell says "running scripts is disabled"

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

---

## Still stuck?

- 📖 [FAQ](./faq.md)
- 🐛 [GitHub Issues](https://github.com/hugohe3/ppt-master/issues) — include your Python version, Windows version, and full error message
- 💬 [GitHub Discussions](https://github.com/hugohe3/ppt-master/discussions)
