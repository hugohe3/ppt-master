# FAQ

[English](./faq.md) | [Chinese](./zh/faq.md)

---

## Q: What source formats does PPT Master accept?

Almost anything: **PDF**, **DOCX**, **PPTX**, **EPUB**, **HTML**, **LaTeX**, **RST**, **URLs** (including WeChat articles), **Markdown**, or just plain text pasted into the conversation. The AI agent converts your source material to Markdown automatically before generating slides.

## Q: What happens to images embedded in a DOCX?

DOCX conversion extracts embedded image assets into a companion asset directory and records an image manifest; when the source exposes the information, that record includes displayed dimensions, pixel dimensions, and aspect ratios. Project import makes those companion assets available to the active project. Planning uses source position, surrounding text, captions, alt text, filenames, and geometry to decide whether an extracted asset is used; it does not have to inspect or use every extracted image. A selected image may be shown complete or placed with a focal-safe crop. Extraction and registration do **not** mean that the image is regenerated.

See the [source-conversion output contract](../skills/ppt-master/scripts/docs/conversion.md) for companion assets and the [image-planning contract](../skills/ppt-master/references/strategist-image.md) for selection and geometry evidence.

## Q: Can PPT Master batch-redraw every image in a DOCX to one ratio and style?

No. There is currently no user-facing Generate route that reference-redraws every embedded DOCX image as a batch and automatically replaces the originals. Manifest mode can batch **new** image jobs from prompts, but the built-in CLI's `--reference-image` editing is a narrow single-image path, is not manifest mode, and is available only through supported image backends. The Image to PPTX profile does not fill this gap: it applies when raster inputs represent whole slide pages to reconstruct, not when ordinary photos or illustrations are source assets inside a Word document.

These boundaries are defined by the [image-generation contract](../skills/ppt-master/references/image-generator.md), [Generate Step 5](../skills/ppt-master/workflows/generate-pptx.md), and the [Image to PPTX profile](../skills/ppt-master/workflows/profiles/image-to-pptx.md).

## Q: What is the difference between cropping an image and generating one at a requested aspect ratio?

They change different things. `crop=adaptive` permits but never requires cropping. Executor may use `meet` to show the complete source or a focal-safe `slice` to fill the chosen container; both reuse source pixels. An AI job's `aspect_ratio` requests a newly generated canvas of any `W:H`; the backend outputs the nearest size its model allows, and placement crops to the requested shape. A reference edit transforms one supplied image through the separate single-image path; it is not a manifest batch operation. See the [image resource-list rules](../skills/ppt-master/references/strategist-image.md), [Executor crop policy](../skills/ppt-master/references/executor-image.md), [SVG image placement contract](../skills/ppt-master/references/svg-image-embedding.md), and [image manifest schema](../skills/ppt-master/references/image-generator.md).

## Q: Can I generate a deck with just a topic, no source materials?

Yes. Tell the AI your topic or scenario (e.g. "make a PPT about Hayao Miyazaki", "introduce our new product"). The Generate PPTX route will run its **topic-research stage** to gather the factual baseline and provenance needed for planning. If you provide partial material, the same stage may fill only the factual gaps required by your requested outcome unless you ask for a source-only result. Project import does not bulk-fetch the adopted webpage URLs recorded in provenance. After normal image search fails, one relevant page may be fetched with its companion images for review, and only selected files enter the deck's image pool.

Quality depends on what's on the open web. If you already have specialized material (papers, internal docs), giving those files to the AI directly produces better results than web research alone.

## Q: Can PPT Master produce formats other than PowerPoint?

Yes. Besides the standard **16:9** and **4:3** presentation formats, PPT Master supports social media and marketing formats out of the box:

| Format | Use Case |
|--------|----------|
| Xiaohongshu (RED) 3:4 | Image-text sharing, knowledge posts |
| WeChat Moments / IG 1:1 | Square posters, brand showcases |
| Story / TikTok 9:16 | Vertical stories, short video covers |
| WeChat Article Header | WeChat article cover images |
| A4 Print | Print posters, flyers |

When the canvas exactly matches a registered format, pass that key during
initialization (for example, `--format xhs`). For any other canvas, omit
`--format`; Guided Mode records the confirmed viewBox in `spec_lock.md`,
and Quick Mode uses the first SVG as the canvas authority. The output is
still a `.pptx` file containing native shapes.

## Q: What AI tools work with PPT Master?

PPT Master works inside any agent-capable AI tool that can read files and run shell commands — **Claude Code** (CLI / VS Code / JetBrains / Web), **VS Code Copilot**, **Codex**, **DeepSeek Harness (DSH)**, and others. Installation and authentication are handled by the selected host; the [Getting Started guide](./getting-started.md) defines the working-folder model used after installation.

## Q: How do I use PPT Master in desktop / web agents such as DeepSeek Harness (DSH)?

As long as the session preset can **read/write local files** and **run shell commands** (included in DSH's standard preset), **no third-party wrapper plugin is required** — use the upstream repository or official skill zip directly:

| Setup | Steps |
|---|---|
| **Option 1: Use your existing full repo directly (easiest)** | Add and open the repository root folder containing `AGENTS.md` and `skills/` (e.g. `D:\ppt-master`) as a workspace in DSH, start a new chat, and ask the agent to read `AGENTS.md` and `skills/ppt-master/SKILL.md` before running the workflow. |
| **Option 2: Keep the full repo and auto-discover the skill from any workspace** | Add `<repo-root>/skills` (the `skills` folder itself, not the repo root or inner `skills/ppt-master`) to DSH's `customSkillDirs`, or create a directory junction / symlink at `~/.dsh/skills/ppt-master` pointing to `<repo-root>/skills/ppt-master`. |
| **Option 3: Use the official skill-only Release zip** | Download `ppt-master-skill-*.zip` from [Releases](https://github.com/hugohe3/ppt-master/releases), copy the full inner `ppt-master/skills/ppt-master/` folder into `~/.dsh/skills/ppt-master/` (or `~/.agents/skills/ppt-master/`), and install its `requirements.txt`. |

> **Python interpreter note**: Desktop hosts such as DSH Desktop may bundle their own Python. If verification passes in your terminal but the agent reports missing packages, run `python -c "import sys; print(sys.executable)"` (`python3` on macOS/Linux) in the terminal where you installed dependencies and give the agent that full path — no reinstall needed.

## Q: I downloaded an old version. How do I update to the latest?

It depends on how you installed PPT Master:

| Install method | Update method |
|---|---|
| Git clone | Run `python3 skills/ppt-master/scripts/update_repo.py` inside the `ppt-master` folder |
| Download ZIP | Download the latest ZIP, unzip it into a new folder, copy your old `.env`, `projects/`, and `skills/ppt-master/templates/local/` (if present) into the same locations, then rerun the [dependency and font setup commands](./getting-started.md#set-up-the-installation-and-working-folders). |
| Skill marketplace | Reinstall or update through the matching marketplace / skills tool |

For long-term use, Git clone is recommended. ZIP is fine for a quick trial, but it has no Git history and cannot run `git pull`.

If you are not sure which install method you used, ask the AI to run this from the project folder:

```bash
python3 skills/ppt-master/scripts/update_repo.py
```

If the folder is not a Git clone, the script will tell you how to migrate a ZIP install.

## Q: The full repo is much larger than the skill itself — can I get just the skill?

Yes. A full clone includes Git history and repository documentation assets alongside the skill itself. If you only want the skill and not the full repo, use a lightweight path instead:

- **Marketplace CLI**: `npx skills add hugohe3/ppt-master` or Claude Code's `/plugin install` fetch the skill files only (see the [Set Up section of the README](../README.md#3-set-up)).
- **Manual download**: grab `ppt-master-skill-*.zip` from the [Releases](https://github.com/hugohe3/ppt-master/releases) page — the skill files only (~23 MB), no full-repo clone. After extracting with your OS archive tool, copy the inner `ppt-master/skills/ppt-master/` directory (which directly contains `SKILL.md`), not the outer `ppt-master/` folder, into your agent's `skills/` directory.

For either path, replace `<installed-skill-dir>` with the directory containing `SKILL.md` and `requirements.txt`. Install the dependencies and recommended fonts.

```bash
python3 -m pip install -r "<installed-skill-dir>/requirements.txt"
python3 "<installed-skill-dir>/scripts/font_assets.py" install
```

Neither path carries a `.git` directory, so `git describe` cannot report the version. The installed release is recorded in the `metadata.version` field of the skill's own `SKILL.md` frontmatter.

For users in mainland China who cannot reach GitHub reliably, the complete repository is also mirrored on [AtomGit](https://atomgit.com/hugohe3/ppt-master); clone it or download its ZIP there.

## Q: Why wasn't PPT Master discovered (or why is `workflows/routing.md` missing) after I placed it in my agent's `skills/` directory?

Two common manual-install mistakes cause this:

- **The full repository or outer ZIP folder was placed in `skills/`**: the repository root is a workspace checkout (`AGENTS.md` / `CLAUDE.md`, `docs/`, `projects/`), and the self-contained skill lives inside `skills/ppt-master/`. Loaders expecting `<skill-dir>/SKILL.md` directly will skip it, while `.git/` and non-skill workspace files are pulled into `skills/` (and `git sparse-checkout` inside `skills/` still keeps `.git/` and the nested path).
- **Incomplete copy**: asking an agent to copy files piecemeal can drop whole subdirectories such as `workflows/`.

Remove or move aside the broken `<agent-skills-dir>/ppt-master/` folder, then reinstall using a clean single-directory layout (extracting `ppt-master/skills/ppt-master/` from `ppt-master-skill-*.zip` with OS tools, or linking only `<repo-root>/skills/ppt-master` from an external clone). Verify that `<agent-skills-dir>/ppt-master/SKILL.md` and `<agent-skills-dir>/ppt-master/workflows/routing.md` both exist directly inside the folder with no `.git` directory, then install dependencies from `<agent-skills-dir>/ppt-master/requirements.txt`. Step-by-step instructions → [Getting Started: Manual single-directory skill install](./getting-started.md#manual-single-directory-skill-install).

## Q: I installed from a skill marketplace. What prerequisites and working directory do I need?

All installation paths require Python 3.10–3.14 and an installed, authenticated agent host that can read and write files and run shell commands. The `npx skills add hugohe3/ppt-master` path additionally requires a working `npx` command, normally supplied with Node.js/npm; the repository does not declare a Node/npm minimum version. A host's own `/plugin install` command does not use that `npx` path.

The installed skill directory and your working folder are different roles. Install Python dependencies from the directory that contains the installed skill's `SKILL.md` and `requirements.txt`, but start the agent in a separate persistent, writable working folder of your choice. The agent creates that folder's `projects/` directory as needed; you do not need to run it from the host-managed skill cache. See [Getting Started: Set up the installation and working folders](./getting-started.md#set-up-the-installation-and-working-folders) and the skill's [execution entry point](../skills/ppt-master/SKILL.md).

## Q: How can I run the same minimal installation check on macOS or Linux?

After installing the Python dependencies, run the same core import check used by the Windows guide:

```bash
python3 -c "import pptx; import fitz; print('All core dependencies OK')"
```

Then ask the agent for a three-slide "Hello World" deck in Quick Mode, with no source file. The import command checks the core Python packages. The test deck checks project initialization, SVG authoring, validation, and export together. Success means a PPTX appears in the active project's `exports/` directory and the file opens in a presentation application. See the [Windows installation smoke test](./windows-installation.md) and the [Quick Mode workflow](../skills/ppt-master/workflows/profiles/quick-generate.md).

## Q: Can I install the dependencies in a Python virtual environment?

Yes. PPT Master declares its dependencies in `requirements.txt` and does not manage a built-in virtual environment, so you can install into your default Python if you don't need isolation, or use a standard `venv` whenever it fits better — especially when:

- **macOS (Homebrew) or Linux (Debian/Ubuntu) blocks global `pip install`** with `error: externally-managed-environment` (PEP 668);
- **Windows 11 on ARM** already has a native ARM64 Python installed and you want a dedicated standard x64 Python 3.10–3.14 environment for PPT Master (see [Windows Installation Guide](./windows-installation.md#pip-install-fails-building-a-package-from-source));
- **You want project isolation** without modifying your system Python.

From the repository root, create the environment and use its Python for both commands. For skill-only installs, use the paths in the [skill setup instructions](./getting-started.md#set-up-the-installation-and-working-folders). The recommended fonts are shared by your user account across virtual environments.

```bash
# macOS / Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python skills/ppt-master/scripts/font_assets.py install
```

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe skills/ppt-master/scripts/font_assets.py install
```

You do **not** need to activate the virtual environment before launching your agent (including desktop apps). Agents invoke scripts via shell commands, so simply point the agent to the full path of the venv interpreter — `<venv>/bin/python` on macOS/Linux or `<venv>\Scripts\python.exe` on Windows — either at the start of a chat or in your working folder's `CLAUDE.md` / `AGENTS.md` (for example: "Run all PPT Master scripts with `/path/to/.venv/bin/python`"). If you update a Git clone with `update_repo.py`, run `update_repo.py` with that same interpreter so dependency syncs stay inside the virtual environment.

## Q: Do I need to create `projects/<name>` manually, and which `exports/` contains my deck?

No. In an agent-driven run, either mode creates the active project, normally under `<working-folder>/projects/<generated-project-name>/`, and reports its exact path. With the default exporter path, the deck belongs to that project:

```text
<active-project>/exports/<project-name>_<timestamp>.pptx
```

That is not an unqualified `exports/` at the repository root. An explicitly supplied output path is the exception. See [Guided Mode initialization and export](../skills/ppt-master/workflows/generate-pptx.md), the [Quick Mode workflow](../skills/ppt-master/workflows/profiles/quick-generate.md), and the [working-folder explanation](./getting-started.md#set-up-the-installation-and-working-folders).

## Q: Can I use AI-generated images in my presentation?

Yes. Under the default `auto` path, PPT Master prefers a configured provider API via `image_gen.py` (`IMAGE_BACKEND` + provider `*_API_KEY`) and automatically falls back to the agent host's native image tool (no separate image API key needed) when no API is configured or API generation fails. You can also explicitly select `api`, `host-native`, or `manual`, or place your own images in the project's `images/` folder.

## Q: Why are there no icons? Are icons supposed to appear on every slide?

No per-slide icon coverage is required. In Guided Mode, `No base icons` is a valid confirmed choice alongside emoji, bundled SVG icons, and custom project icons. Its `icons.inventory` indexes its curated prepared pool without assigning icons to pages. Both modes may use project-local prepared icons. Quick Mode creates neither a general resource roster nor an icon-to-page assignment. The author uses an icon only when it serves that page's communication task, so a deck or page may use none. AI-generated illustrated-icon slices are image assets under a separate path and are also optional.

See the [Strategist icon choice](../skills/ppt-master/references/strategist.md), [Executor icon usage](../skills/ppt-master/references/executor-base.md), and [Quick Mode resource preparation](../skills/ppt-master/workflows/profiles/quick-generate.md).

## Q: I don't have an image-generation API key — can I still get images?

Yes. If the agent host exposes native image generation, `auto` automatically falls back to the host's image tool (or explicitly request `host-native`) with no separate image API key. You can also use web image search — Quick Mode runs it automatically by subject with no upfront confirmation, and Guided Mode leaves `image_usage` `unrestricted` by default unless you restrict it.

PPT Master uses subject-aware hybrid web discovery:

- **Generic stock scenes, abstract textures, and moods**: `image_search.py --batch` works zero-config via Openverse and Wikimedia Commons, and automatically appends Pexels / Pixabay when free `PEXELS_API_KEY` / `PIXABAY_API_KEY` are set in `.env` for consistently stronger commercial stock quality.
- **Named real-world people, landmarks, buildings, artworks, or exact products**: prefers bounded host web search or `wikimedia` to locate verifiable official/editorial URLs, downloaded via `image_search.py --from-url <url> --filename <name.jpg>` (recording explicit `--license` / `--author` / `--license-url` when available, or `manual` when unverified — never AI-fabricate real people or commercial products).
- You can mix paths in one deck (e.g., AI for original hero illustrations, verified web images for real products/buildings, local photos from `images/`). If a selected image requires attribution, Executor adds a small inline credit on the slide. Swapping any image via `--from-url <url> --filename <name.jpg>` works mid-generation or from live preview.

## Q: Can I turn AI-generated slide mockups or screenshots into editable PowerPoint slides?

Yes. Provide one or more images and ask to reconstruct the represented pages as an editable PPTX; PPT Master routes that request to the **Image to PPTX** ([`image-to-pptx`](../skills/ppt-master/workflows/profiles/image-to-pptx.md)) profile. It needs an agent host that can view images; any layer that has to be generated uses the host's own reference-image editing or PPT Master's `image_gen.py --reference-image` with an OpenAI or Gemini backend — whichever is available; with both, OpenAI removes text and Gemini extracts layers. Image to PPTX runs only in Quick Mode. It first normalizes every input into one ordered page-frame roster, so slide count follows represented pages rather than file count.

Every visible string is rebuilt as native editable text — read with OCR when the optional `rapidocr` package is installed — over a text-removed background. Photos, characters, and other objects that should move on their own become separate picture layers, each checked against the page for alignment; logos, icons, badges, and decorative graphics use the source directly when it is adequate; when it is too low-resolution, the reference-image path may reconstruct them from the reference, but identity, silhouette, proportions, colors, and wordmarks must remain fixed, and a merely similar substitute is forbidden. Charts, tables, and data graphics are never reconstructed generatively: they must be native objects with verifiable values, exact source assets, or marked `manual_required`. Photo and illustration scenes are rebuilt into at least a clean base plus subject or foreground layers. Multiple non-overlapping objects with padded bounding boxes may share one generated plate and then become independent PowerPoint picture objects through grid slicing or SVG bounding-box crops. AI may reconstruct pixels hidden by the separated layers, but it must not redesign the visible composition. A whole-slide screenshot skin with token editable overlays does not count as reconstruction.

## Q: Can I edit the generated presentations?

Yes. The only PPTX converter in the SVG pipeline is PPT Master's own `svg_output/` → DrawingML conversion. It saves a timestamped native PowerPoint deck to the active project's `exports/`, with text, graphics, and colors directly editable as PowerPoint objects. With the default output path, both generation modes copy the authored `svg_output/` to `backup/<timestamp>/svg_output/`, so the same authored deck can be re-exported without re-running the LLM. In Quick Mode, the backup reconstructs the package. It cannot recover the AI’s unrecorded design decisions.

Guided Mode runs `finalize_svg.py` in Step 7 for `svg_final/` previews. Quick Mode skips that step. Both export the native deck from `svg_output/` and retain the postflight report. You may insert previews as SVG pictures. For editable shapes, use the generated PPTX. PowerPoint’s manual **Convert to Shape** command is outside the supported round trip.

## Q: How do fonts work across devices?

**Why use open-source fonts?** Since v8.6.0, PPT Master can choose fonts from a curated OFL collection to suit the content. You can install the same fonts on another computer, and embedding just the characters used keeps the deck small.

**Do recipients need to install the fonts?** Usually they can present the existing text in Microsoft PowerPoint without installing the embedded fonts. Check that the presentation computer has any unembedded system or brand fonts, especially if it will be offline.

**Why does the font change when I edit a slide?** A newly typed character may fall outside the embedded subset. PowerPoint may use a different font for that character. For extensive edits, [install the fonts](./getting-started.md) on the editing computer. If the original font lacks a symbol, choose a font that includes it.

**Which embedding mode should I use?** Pass `--font-embed` to `project_manager.py quick-verify` or `svg_to_pptx.py`. Use the same mode when publishing the draft.

| Mode | What the exporter includes from available catalog fonts |
|---|---|
| `subset` (default) | Characters used in the deck. Suitable for presenting. |
| `editable` | The subset plus common characters for everyday edits. Rare characters may still be missing. |
| `full` | All glyphs in each face used. Allows more extensive edits at the cost of a larger file. |
| `none` | No new fonts. Existing embedded fonts in an imported presentation stay in place. |

**What about WPS, Keynote or WeChat previews?** These apps and online viewers may substitute fonts or change line breaks. Test in the target app, install the fonts where possible, or share a PDF for viewing only.

**Which fonts were actually embedded?** After `quick-verify`, open the project's `validation/preview/delivery_receipt.json`. Check `embedded_fonts.families` for names and `font_warnings` for embedding problems. For a finished file, run `python3 skills/ppt-master/scripts/pptx_delivery_check.py "deck.pptx" --json` and check `embedded_fonts` and `issues` for coverage warnings.

## Q: How does multiline text export? Can PowerPoint reflow it?

By default, a mergeable multiline block exports as one editable PowerPoint text frame. Authored line breaks are retained and PowerPoint automatic wrapping is disabled, so resizing the frame does not rewrite the authored line layout. An ordinary generated frame uses PowerPoint's native **Resize shape to fit text** behavior: deleting a retained break expands the frame instead of leaving text outside it. Imported exact frames and structured multiline placeholder carriers retain their fixed-size behavior.

To let PowerPoint reflow eligible body text, use `--reflow-text`:

```bash
python3 skills/ppt-master/scripts/svg_to_pptx.py <project_path> --reflow-text
```

This restores automatic paragraph reflow and may change the line count. The legacy `--merge-paragraphs` flag is a compatibility alias for `--reflow-text`.

Use `--no-merge` only when every visual line must be an independent PowerPoint text frame:

```bash
python3 skills/ppt-master/scripts/svg_to_pptx.py <project_path> --no-merge
```

That mode preserves independent per-line object placement, but a 12-line paragraph becomes 12 textboxes. When chatting with the AI, ask for "automatic text reflow" or "one independent text box per visual line" to select the corresponding export mode.

## Q: Why are font sizes in px, not pt? Do they change on export?

PPT Master works in **unitless px end-to-end** — the confirm page, `spec_lock.md`, and the SVG all carry px; there is no pt layer. The SVG canvas is literally 1280×720 px, so px is the real layout / execution unit, and keeping a single unit avoids the size drift you get when a value is "confirmed as 20pt" but written into the SVG as a different number.

PowerPoint displays pt, so the **export** converts px → pt automatically (`pt = px × 0.75`, kept to one decimal). For example a `24px` body becomes `18pt`, a `42px` title becomes `31.5pt`. So a non-integer like `13.5pt` or `31.5pt` in PowerPoint is **expected and intentional**, not a bug — the size is whatever the px works out to, no longer forced onto whole or half-point values.

Body size depends on canvas and reading distance. See the [typography scale](../skills/ppt-master/references/canvas-formats.md) for the ranges and starting values. Guided Mode also lets you adjust the role sizes during confirmation.

## Q: How does PPT Master decide a deck's style?

The agent chooses two independent dimensions. Quick Mode follows your brief directly. Guided Mode lets you confirm the choices or leave them unrestricted.

- **Mode** (how the deck argues): `pyramid` / `narrative` / `instructional` / `showcase` / `briefing` — see `references/modes/`
- **Visual style** (how it looks): `swiss-minimal` / `editorial` / `soft-rounded` / `dark-tech` … + `custom` — see `references/visual-styles/`

Any mode pairs with any visual style.

## Q: The result looks like only boxes and lines. What run facts should I check first?

PPT Master has no documented `wireframe` runtime mode and no documented visual-equivalence guarantee between releases, so appearance alone does not identify a version regression. First record whether the run used Quick Mode or Guided Mode, plus the actual mode, visual style, image-usage choice, base-icon choice, Custom Animations setting, and prepared-resource state. Quick Mode keeps these decisions in the active agent context rather than writing `design_spec.md` or `spec_lock.md`.

Next compare the same page in the active project's `svg_output/` with the exported PPTX. If the SVG is already sparse, inspect the planning, resource, and SVG-authoring layers. If the SVG contains the intended objects but the PPTX loses or changes them, inspect the conversion or rendering layer. This boundary follows [Materials → Plan → Realization](./technical-design.md#materials--plan--realization-the-kitchen-contract), the [Guided Mode workflow](../skills/ppt-master/workflows/generate-pptx.md), and the [Quick Mode workflow](../skills/ppt-master/workflows/profiles/quick-generate.md).

## Q: How is PPT Master priced, and does template reuse reduce token usage?

You pay according to your AI usage; PPT Master adds no subscription fee.

The repository documents template reuse as reuse of identity, method, structure, or a recurring application contract. It contains no measured or guaranteed relationship between template reuse and token usage. See the [product positioning](../README.md#product-positioning) and [template boundaries](./templates-guide.md#3-template-boundaries).

## Q: Are the charts in the generated PPTX editable?

By default, charts are rendered as **custom-designed SVG graphics** converted to native PowerPoint shapes — fully editable as shapes (move, recolor, retype, restyle). This is a deliberate default over Excel-driven chart objects: PowerPoint's default charts look generic and dated, and lock decks into rigid templates. SVG charts give you publication-quality visuals you can fine-tune directly in PowerPoint. Microsoft PowerPoint is the validation target; other apps may render them differently.

If your workflow specifically requires Excel-driven data editing or PowerPoint's chart/table-specific controls, export with `--native-charts-and-tables`: supported data charts and pure text-grid tables then ship as **PowerPoint-native Chart / Table objects backed by data** (saved as `<active-project>/exports/<name>_<timestamp>_native_charts_tables.pptx`, keeping the deck's own colors instead of PowerPoint's default theme). The default SVG fallback also becomes editable DrawingML shapes, but it has no chart data workbook or table/chart object model. Native objects may look slightly different across PowerPoint / Keynote / LibreOffice / WPS, so the shape-based route remains the visual-stability default.

## Q: Are formulas editable?

Yes, in PowerPoint. PPT Master exports both standalone block equations and
same-paragraph inline formulas as editable OMML, not screenshots or picture
assets. A block uses a formula group; inline math uses a leaf
`<tspan data-pptx-inline-formula="...">preview</tspan>` among ordinary text
runs. Matrices, multiline derivations, and other high-structure expressions
remain blocks. Raw LaTeX does not render in SVG, so each marker carries an
ordinary visible preview; native export keeps it as a native-shape fallback
for clients without Office Math, never an image.

Forward compilation covers every explicitly named input in Microsoft's
documented Microsoft 365 2606 / Mac 16.110 LaTeX profile and 2605 / 16.109
mhchem profile: symbols, structures, environments, macros, chemistry, local
formula colors, and the documented native normalizations. Unknown and
explicitly unsupported input fails closed instead of appearing as raw LaTeX.
For PPTX import, the same closed OMML validator supports a narrow reverse path:
PPT Master-owned block and inline math becomes canonical formula markers with
visible SVG previews. This recovers normalized semantics, not the author's
original LaTeX spelling and not arbitrary third-party OMML. Unknown OMML is
reported and retained as readable/opaque fallback in tolerant mode.

The generated OMML retains the PowerPoint 2010+ package target, and the
executable source profile is pinned to the Microsoft documentation versions
above. Repository verification covers compiler behavior, OMML structure, and
PPTX packaging rather than complete Microsoft 365 UI rendering/editability
certification. Formula display and editability in Keynote, WPS, LibreOffice,
and other non-PowerPoint clients are not supported; those clients show the
SVG preview fallback as ordinary shapes and text, not editable math.

## Q: Can generated slides contain clickable links?

Yes. PPT Master supports PowerPoint-native links on a whole object or an inline
text run. External targets use an absolute URI such as `https:` or `mailto:`;
same-deck jumps use the exact 1-based `#slide-N` form. Both compile from
standard SVG `<a href>` anchors to native click relationships, and supported
PPTX import reconstructs the same SVG form.

This is a hyperlink contract, not a general PowerPoint action API. Mouse-over,
custom-show, navigation-command, program/macro/OLE/file, and arbitrary action
settings are not authored. See the [PowerPoint ↔ SVG Mapping
Guide](./powerpoint-svg-mapping.md#10-powerpoint-playback-and-package-features)
for the carrier and preservation boundaries.

## Q: Why are there no element animations? Were animations removed?

Animations were not removed. Standalone `svg_to_pptx.py` exports without `animations.json` keep page transitions on (`fade` 0.4s) and per-element object animation **off by default**—a page appears as a whole instead of having elements auto-cascade in one by one. Both are controlled by `svg_to_pptx.py` flags: `-t/--transition` for page-level and `-a/--animation` for element-level. The object registry includes entrance, emphasis, motion-path, and exit effects. `pptx_to_svg.py` also reconstructs exact current-registry page transitions and finite exact-duration object-animation rows into `animations.json`; unsupported source timing remains an explicit diagnostic.

During ordinary Generate runs (Quick Mode and Guided Mode, excluding Image to PPTX reconstruction and Beautify preservation), Speaker Notes and Custom Animations (`animations.json` with restrained entrances and Morph continuity) are enabled by default unless you request static (`--no-animations`) or transition-only (`-a none`, keeping page transitions) playback, or uncheck Custom Animations in the Guided Mode Stage-2 Confirm UI. Use `-a auto` for deck-wide automatic entrances, a canonical effect for one deck-wide effect, or a project-level `animations.json` for explicit page/object timing. A deck-wide-only request can remain exporter flags. When custom motion is disabled and no sidecar applies, the `fade`/`none` defaults remain. The [Guided Mode workflow](../skills/ppt-master/workflows/generate-pptx.md) and [Quick Mode workflow](../skills/ppt-master/workflows/profiles/quick-generate.md) define those triggers.

```bash
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -t push       # different transition
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -t none       # disable transitions
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -a auto       # enable per-element entrance (effect mapped from group id)
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> --animation entrance_fade # enable with one canonical effect
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> --animation emphasis_spin # native emphasis
python3 skills/ppt-master/scripts/pptx_animations.py --list             # complete categorized effect list
python3 skills/ppt-master/scripts/svg_to_pptx.py <project> -a auto --animation-trigger on-click   # presenter-paced reveals
```

`on-click` is for live presentations. Narrated/video export via `--recorded-narration` rejects it because PPT Master writes page timings, not object-level click timings; use `after-previous` or `with-previous` for narrated decks.

For common commands, Start-mode guidance, and object-level customization, see [Animations & Transitions](./animations.md). Exact effect and validation behavior remains in the linked execution reference.

## Q: Which AI model works best?

Any mainstream model that can work with your agent's file and command tools can drive PPT Master. For a fast, low-cost option, try **DeepSeek-Flash on Qoder CLI**. In v8.x, local Python tools handle diagram layout, text measurement, and the conversion of chart and table data to editable PowerPoint objects.

For very long documents or nuanced editing, a long-context model such as **[Kimi K3.1](https://www.kimi.com/code/?aff=ppt-master)**, Gemini, GPT, or Claude can keep more source material in view. [AI image generation](./image-generation.md) is optional and can help when a deck needs custom photography or illustrations.

## Q: Someone said PPT Master is "just a toy" — is that fair?

Try a real edit in PowerPoint. In the [10-deck DeepSeek-Flash Showcase](https://hugohe3.github.io/ppt-master-examples/?filter=deepseek-flash), download the GLP-1 deck (`ppt169_ds_02_glp1_biotech.pptx`). On slide 5, select the chart and choose **Edit Data** to change a value in the embedded Excel workbook. On slide 14, edit a table cell directly (or compare the matched plain vs. `_native_charts_tables.pptx` pair in the Zero-Carbon City deck). Each example includes the brief and prompt so you can compare the input with the finished slides.

> **Need model access?** For Kimi K3.1, project sponsor [Kimi Code](https://www.kimi.com/code/?aff=ppt-master) offers direct pay-as-you-go access; for multi-provider pay-as-you-go access across Gemini, GPT, Claude, and other mainstream models without a subscription, check sponsors [PackyCode](https://www.packyapi.ai/register?aff=ppt-master), [APIKEY.FAN](https://apikey.fan/register?aff=PPT-MASTER) and [RunAPI](https://runapi.site/register?aff=WMLJ); or check service partner [Baomiao AI Manager](https://www.deskbuff.cn/?channel=9190) for one-click setup of mainstream Agents, runtime, the PPT Master Skill, and domestic LLM APIs. See the [README](../README.md) for each sponsor's exclusive perks.

One last thing: this is a free, solo-maintained open-source project. If it fits your needs, use it — I'm glad it helps; if it doesn't, pick another tool. Sincere feedback and suggestions are always welcome, because that's how the project gets a little better over time.

## Q: Text overflows or elements are misaligned — what can I do?

If the source SVG already overflows or is misaligned, check the text wrapping, container size, and object positions. If the SVG preview is correct but the exported PPTX differs, that may be a converter or renderer bug and should be reported with both artifacts.

**Fixes to try**:
1. Compare the page in `svg_output/` with the exported PPTX to isolate authoring from conversion
2. Tell the AI which specific page has the problem and describe the issue — it can regenerate individual pages
3. If the SVG still overflows, ask the AI to measure the text, adjust the layout, and rerun the slide checks
4. Remember: the generated PPTX is a **high-quality editable draft**, not a sealed final deliverable — minor finishing adjustments in PowerPoint are expected

## Q: How long does a presentation take to generate?

A typical 10–15 page presentation takes about **10–20 minutes** with a fast model. Generation is **intentionally serial** (one page at a time) to maintain visual consistency across slides — parallel generation was tested and produced inconsistent styles.

If generation feels slow, check your model's token throughput. The bottleneck is usually the model's output speed, not the scripts.

Quick Mode skips the separate planning exchange. Both modes still author each slide, so time savings vary.

## Q: I don't want to confirm a design spec first — can I generate directly?

Yes. [Quick Mode](../skills/ppt-master/workflows/profiles/quick-generate.md) is the default for any slide count. State your requirements up front. The agent chooses the remaining details and completes the deck in one pass, without a confirmation UI, `design_spec.md`, `spec_lock.md`, or a separate `svg_final/` preview.

It does not skip preparation or design capability. Source conversion, research
on identified factual gaps, shared aesthetic references, and every resource the
deck needs still run when required: supplied or extracted images,
AI/web/sliced images, project icons, native shapes, charts/tables, and the
required operational manifests or provenance records. Formulas are authored
directly as PowerPoint-native markers in the affected SVG, not prepared as
image assets. An explicitly selected manual path or another irreplaceable file
dependency still blocks until you provide the required file. If automated AI
generation or its required slicing is exhausted, the agent removes the
failed jobs and stale manifest entries, replans their communication role with
native editable text/SVG or already-prepared non-AI assets, continues the same
run, and discloses the replacement in the final handoff. It never fills the gap
with unrelated material. The agent then authors each slide, resolves blocking checks, verifies a draft, and publishes that exact PPTX.

Quick Mode supports native charts and tables, notes, motion, narration, and diagnostics. As in Guided Mode, ordinary decks include notes and custom animations by default. Narration requires a request. Image to PPTX and Beautify follow their own preservation defaults. The standard output path includes postflight and an SVG backup. An explicit output path skips backup.

Flat decks derive PowerPoint theme colors and fonts from the finished SVGs. Structured decks preserve installed per-Master themes where available. Asking to confirm constraints upfront, supply a reference spec document, or review the outline selects [Guided Mode](../skills/ppt-master/workflows/generate-pptx.md).

## Q: Will long decks blow out the context window in one shot?

Default recommendation: **continuous one-shot generation**. 10–15 page decks fit comfortably in a 200K window, and cross-page visual consistency is best when the Executor can see prior pages in the same session (it actively aligns style, font sizes, and rhythm).

When the current AI editor supports an isolated research worker, `topic-research` keeps raw fetches there and the main chat reads only the saved research supplement and fact-provenance file.

If you want to pause after planning or continue a very large **Guided Mode** project in a fresh window, enable **Review Design Spec** (`refine_spec`) during confirmation — or open a fresh chat once `design_spec.md` and `spec_lock.md` exist and type `resume execution projects/<project_name>` to reload the spec, lock, sources, and images for slide authoring and export.

A fresh session reloads required workflow references and frees room for the source material. You can keep continuous generation when the current session has enough room.

## Q: Can I preview or fix individual pages before the full export?

Yes. You can **interrupt the workflow at any time** — after the first few pages are generated, review them and give feedback. The AI can regenerate specific pages based on your comments. You don't need to wait until the end to make corrections.

For post-generation fixes, simply tell the AI: "Page 3 has a layout issue — the title overlaps the chart" and it will fix that specific SVG.

## Q: Can I borrow the look of a PDF or screenshot for a new presentation?

Yes. Try “Borrow the typography and chart styles from pages 2 and 5 of this PDF. Independently research electric vehicle exports and present the findings.” You can mix local PDFs, PPTX files, and static PNG, JPEG, or WebP images. The reference does not set the slide count or canvas.

If the PDF should also supply facts, specify which data to use. For an editable recreation of each screenshot, ask for `image-to-pptx`. PDF and image reference summaries omit body text and OCR, but page previews still show visible text.

## Q: I have an existing PPT and want to build on it — which route should I use?

Think of "using an existing PPT" as two questions: **keep its content or not**, and **keep its design (layout + visuals) or not**. The four combinations map to three processing paths plus the option to keep the original unchanged:

| Intent | Route | What stays fixed |
|---|---|---|
| Keep content + redo layout | **Generate PPTX + beautify profile** | Page count, page order, per-slide wording, chart/table data |
| Replace content + keep exact slide shell | **Edit Native PPTX** | Native source design; unchanged pages stay byte-for-byte, while selected pages may be edited, reordered, repeated, or omitted |
| Borrow style and layout from PPTX files, PDFs, or static images for new content | **Generate PPTX + `inspect-reference`** | Visual analysis stays in `analysis/reference_decks/`, separate from the new content in `sources/`. No reusable template is required |
| Keep only content, redo design and pagination | **Generate PPTX** | Source facts; story structure and page count may change |
| Keep content + keep design | No generation needed | Use the original file |

Use the **beautify profile** when the source deck's page split is part of the requested output: text stays verbatim, page count and order are preserved 1:1, and layout / hierarchy / whitespace are redone. The source palette and fonts are the recommended, preselected defaults; an explicit request or final confirmation can override visual fields, but Beautify never departs from the source identity silently. Say "make this deck look better" / "re-layout this, keep the wording". See the [beautify profile](../skills/ppt-master/workflows/profiles/beautify-pptx.md).

Use the **main pipeline** when the source PPT is just material: extract it to Markdown with `ppt_to_md`, read PPTX intake facts from `analysis/`, then let Strategist re-architect the outline freely (merge / split / reorder pages). Say "build a better deck from this one's content" or "turn this into a 10-page executive briefing".

The one-line test between beautify and ordinary Generate applies when the visible design will be regenerated: **is the source's page split information to preserve, or just the previous author's structure to improve?** Preserve → beautify; improve → ordinary Generate. Beautify is strictly 1:1. If the native design must survive instead, use Edit Native PPTX; its `page_plan.json` may select, reorder, repeat, or omit existing pages without redesigning them.

If your request is ambiguous, for example "make this PPT more professional" or "optimize this deck", the AI should ask one clarification before routing: **keep the original page count/order and each slide's wording, or treat the PPT as source material and restructure it into a new story?**

There is also one orthogonal route: if you don't want to produce a deck right now but want to **harvest the design into a reusable template** for future use, use **create-template** (see "How do I create a custom template?" below).

---

## Q: I already have a finished `.pptx` — can I reuse its design and just fill in new content?

Yes — use the source-preserving **Edit Native PPTX** (`edit-native-pptx`) profile when you explicitly want to keep the existing deck's native shell intact. Give the AI your existing `.pptx` plus your new material (concrete facts — a bare topic without facts is better served by Generate + `inspect-reference`) and ask it to "fill this deck with the new content" or "keep this template shell and replace the copy". It imports the deck into an isolated `--roundtrip` workspace under `projects/`, treats the source pages as a native slide library, and lets you choose, reorder, repeat, or omit pages before editing selected content.

Unchanged output pages are referenced and restored byte-for-byte. On an edited page, unchanged objects restore in their native form and only changed objects are rebuilt. The ordered `pages` roster in `page_plan.json` uses `source_slide` plus an optional copied `svg` filename to select, reorder, repeat, or omit source pages. Notes, narration, timings, and transitions are overlays on the preserved slide. A deck's page structure encodes its logic (lead-then-detail, comparison, progression), so pick pages whose structure already fits your content rather than forcing it in. When the source library lacks a required new structure, use ordinary Generate, or run Create Template first and then Generate from the resulting workspace. Full steps: [Edit Native PPTX profile](../skills/ppt-master/workflows/profiles/edit-native-pptx.md).

---

## Q: Content landed in unexpected places — how do I see what PPT Master detected in my `.pptx`?

Edit Native PPTX and Create Template each write a readable inventory before authoring begins. Read it to see which pages and objects were recognized.

For **Edit Native PPTX**:

```bash
python3 skills/ppt-master/scripts/pptx_to_svg.py <deck.pptx> \
  -o projects/<slug> --inheritance-mode both --roundtrip
```

`authoring-svg-flat/authoring_summary.json` lists the source page roster and per-page text, image, vector, placeholder, and source-reference counts. Open only the selected compact SVG pages you need to inspect or edit.

For **Create Template**:

```bash
python3 skills/ppt-master/scripts/pptx_template_import.py <deck.pptx> --manifest-only -o <workspace>
```

`manifest.json` reports, per slide, the layout and master paths, placeholders (`type`, `idx`, `semanticRole`, `shapeName`), image assets, text counts, and page type; `native_structure.json` adds the source structure assessment. `--manifest-only` skips SVG export, so it is cheap to run just to look.

Note that Create Template produces a reusable template workspace, not a filled deck: the pages that follow are newly authored by Generate, so the source's body copy and speaker notes are deliberately not carried onto them. If a shape you expected to be usable is missing from these reports, that is the concrete thing to include in an issue.

---

## Q: Can I turn a company `.pptx` into a reusable workspace? Which kind should I choose?

Yes, through an explicit `/create-template` request. A complete source deck does not by itself imply `Deck`; choose the kind by what must remain reusable:

| Kind | Reusable contract |
|---|---|
| **Brand** | Identity only: colors, type, logo, voice, and icon language; no page roster |
| **Style** | Communication method and visual defaults without identity truth, page prototypes, or native structure |
| **Layout** | Brand-neutral and application-neutral Master/Layout/slot structure |
| **Deck** | A recurring application or branded structure that integrates identity, structure, and an SVG roster |

Create Template confirms the brief before writing either an indexed `library` workspace or a non-registered initialized `project` workspace. For later Generate runs, pass the resulting workspace root—not the source `.pptx` or its inner `templates/` directory. See the [Create Template route](../skills/ppt-master/workflows/create-template.md) and [Templates Guide](./templates-guide.md).

---

## Q: Does registering a template make every future deck use it automatically?

No. Registration makes a workspace discoverable; it does not select it. In Guided Mode, the template must still be confirmed in Stage 1. Supplying exactly one workspace root can preselect it there, but does not bypass confirmation; supplying several roots leaves them as unselected candidates. Quick Mode has no template selector, so it validates and uses compatible exact roots directly. Without a root, it uses free design. A raw `.pptx`, an inner `templates/` directory, a bare template name, or a style phrase is not a workspace selection. See [How selection works](./templates-guide.md#how-selection-works) and the [Quick Mode template boundary](../skills/ppt-master/workflows/profiles/quick-generate.md).

---

## Q: How do I create a custom template?

Want to turn a PPT you love into a reusable template for PPT Master? Here's how:

**Step 1 — Prepare Reference Material**

The recommended input is the original `.pptx`. PPT Master extracts theme identity, declared Master/Layout topology, placeholder metadata, native-shape evidence, and reusable assets that are actually present and supported. `standard` and `fidelity` inspect the complete source inventory as evidence and author a new SVG roster plus a new Master/Layout/slot system; they neither preserve nor distill source topology. `mirror` instead materializes one prototype per source Slide together with only that Slide roster's reachable Layout/Master facts, without semantic synthesis or gap filling. Unreferenced source Layouts/Masters remain analysis evidence rather than mirror output. Fixed Master/Layout group wrappers are mechanically expanded into direct atoms because structural layers cannot be `<g>`.

Large imported SVGs may contain native-shape metadata, hidden carriers, and preview fingerprints. That lossless representation stays immutable as source/package evidence. Template creation uses a lightweight editable IR with document-local source refs and a compact path/hash manifest. `standard` / `fidelity` author project-canonical SVG and use compact authored-preset groups only for exact registered preset matches. Mirror publishes the reviewed current IR as the visible tree; it uses source refs only to validate identity and recover supported non-visible semantics, never to restore ordinary visible lossless subtrees. Unsupported or edited objects keep an SVG fallback.

If no source PPTX exists, screenshots of the key page types still work — cover, TOC, chapter, content, and closing — but geometry, fonts, and inheritance must then be inferred visually. This path extracts a reusable template system; when the desired output is one layered editable slide per represented page frame, use Image to PPTX (`image-to-pptx`) instead.

**Step 2 — Let AI Create the Template**

Use an agent-capable AI tool (Claude Code, Codex, etc.) and ask it to use the **PPT Master `/create-template` workflow** to convert your reference material into a template. The more context you give, the better the result — for example:

- Template name and intended use case (e.g., government reports, premium consulting)
- Desired tone and color palette (e.g., "modern and restrained, dark blue primary")
- Category preference (`brand` / `general` / `scenario` / `government` / `special`)
- Canvas format, if not the default 16:9
- Output scope: indexed `library` (default) or one already initialized `project`; both share one spec schema and asset routing, while library uses a bare spec and project uses qualified specs

You don't need to supply every detail upfront — the AI agent will ask follow-up questions to fill in anything missing (output scope, template ID, theme mode, etc.).

**Step 3 — Wait for the Result**

The AI agent will handle the rest — analyzing your references, writing the kind-specific specification, building structured layout definitions only for Layout/Deck, and validating the workspace. Brand/Style never create a preview PPTX; Layout/Deck generate `exports/<id>_template_preview.pptx` on request and require it for multiple Masters. Both scopes require `templates/`; Brand/Layout/Deck may use package-owned `images/` and `icons/`, while Style contributes only its Design Spec. Library scope writes a bare `templates/design_spec.md` under `skills/ppt-master/templates/local/<kind>/<id>/` and registers it in the local index; project scope writes `templates/design_spec.<kind>.<id>.md` under `projects/<name>/` and skips registration, allowing one contribution of every kind to coexist. Layout owns the active SVG roster when Layout and Deck are both present. Empty optional directories are omitted. Give that workspace root to Step 3; a project root contributes all of its specs atomically, and installation never copies `exports/`. Older flat or semantic-legacy packages are reference inputs only and must be rebuilt through `create-template` before Generate can select them.

The personal `templates/local/` library is Git-ignored, so its templates and indexes do not conflict with repository updates. `update_repo.py` also migrates personal templates registered in built-in indexes by older versions into `local/`; conflicting or modified official entries are left unchanged.

> **Tip**: The more specific you are about the style and use case, the better the generated template will match your expectations.

---

> For more questions, see [SKILL.md](../skills/ppt-master/SKILL.md) and [AGENTS.md](../AGENTS.md)
