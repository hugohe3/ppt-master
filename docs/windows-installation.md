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

## Step 3 — Install Dependencies

```powershell
cd C:\Users\YourName\ppt-master   # ← adjust to your actual path
pip install -r requirements.txt
```

> If `pip` is not recognized, try `python -m pip install -r requirements.txt`.

Wait for it to finish. You should see `Successfully installed ...` at the end.

---

## Step 4 — Verify Your Setup

```powershell
python -c "import pptx; import fitz; print('All core dependencies OK')"
```

✅ Output: `All core dependencies OK` → you're good.

❌ Error → see [Troubleshooting](#troubleshooting) below.

---

## Step 5 — Run a Minimal Example

Open the `ppt-master` folder in an agent-capable AI tool (Claude Code, Codex, Cursor, a VS Code agent, etc.) and type in the chat:

```
Quickly generate a simple 3-page test PPT with a cover, one content page, and a closing page. Topic: "Hello World". No need to confirm with me.
```

Asking for **quick generation** is what keeps this smoke test short: the AI skips the Strategist analysis and the design-confirmation round trips and goes straight to authoring and export. The default flow confirms the design spec with you first, which is what you want for a real deck but slow when all you are checking is that the environment works. Full guide → [Quick mode](./getting-started.md#quick-mode).

When it finishes, you should see:

- A native DrawingML `.pptx` under `exports/`, generated from `svg_output/`, that opens in PowerPoint and remains editable element by element.

That's the check that matters — if the file is there and opens, **you're done.** Note that quick generation skips `finalize_svg.py`, so there is no `svg_final/` preview directory; the default flow produces one, containing self-contained visual-preview SVGs. They may be inserted manually as SVG pictures, but manual "Convert to Shape" is outside the supported contract.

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
- **Output shows `win-arm64` (Windows on ARM)**: `skia-pathops`, `uharfbuzz`, and `PyMuPDF` 2.x do not publish `win_arm64` wheels on PyPI, and installing Microsoft C++ Build Tools is **not** a reliable fix (upstream `skia-pathops` targets `x64` rather than `arm64` on 64-bit Windows). On **Windows 11 on ARM** (Windows 10 on ARM does not support x64 emulation), keep your existing ARM64 Python, install a standard **Windows installer (64-bit / x64)** for Python 3.10–3.14 alongside it, and create a dedicated x64 virtual environment for PPT Master:

  ```powershell
  # Replace with the actual path to your installed x64 python.exe
  $x64Python = "C:\Users\YourName\AppData\Local\Programs\Python\Python314\python.exe"
  & $x64Python -c "import sys, sysconfig; print(sys.version); print(sysconfig.get_platform())"  # must print win-amd64
  & $x64Python -m venv .venv-x64
  .\.venv-x64\Scripts\python.exe -m pip install -r requirements.txt
  .\.venv-x64\Scripts\python.exe -c "import pptx, fitz, pathops, uharfbuzz; print('All core dependencies OK')"
  ```

  Tell your AI agent to run PPT Master scripts with the full path to `.venv-x64\Scripts\python.exe` (or write that instruction into your working folder's `CLAUDE.md` / `AGENTS.md`), and run `update_repo.py` with the same interpreter so future dependency syncs stay inside this environment. See [FAQ: Using a virtual environment](./faq.md#q-can-i-install-the-dependencies-in-a-python-virtual-environment).

### `ModuleNotFoundError`

`pip` installed to a different Python. Use `python -m pip install -r requirements.txt` to match.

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
