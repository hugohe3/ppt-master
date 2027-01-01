# Getting Started

[English](./getting-started.md) | [Chinese](./zh/getting-started.md)

---

The short path to your first deck, how to use everything around it — templates, live preview, animations, narration, voice cloning — and where to look when something goes wrong. Sections follow roughly the order you meet them in a real run. Each is the quick version; follow the **Full guide →** link for depth.

- [Set up the installation and working folders](#set-up-the-installation-and-working-folders)
- [Start from a template](#start-from-a-template)
- [Generate your first deck](#generate-your-first-deck)
- [Quick Mode](#quick-mode)
- [Guided Mode](#guided-mode)
- [Live preview & visual edits](#live-preview--visual-edits)
- [Animations & transitions](#animations--transitions)
- [Narration & video](#narration--video)
- [Use a cloned voice](#use-a-cloned-voice)
- [When something goes wrong](#when-something-goes-wrong)

---

## Set up the installation and working folders

Before starting the agent, keep these three directories separate:

| Directory | What it is | Where it comes from |
|---|---|---|
| **Installed skill directory** | The PPT Master package containing `SKILL.md`, `requirements.txt`, workflows, and scripts | In a full-repository clone or repository ZIP, this is `skills/ppt-master/`; in a skill-only release ZIP, this is the inner `ppt-master/skills/ppt-master/` directory; a marketplace/plugin installation uses its own host-managed location |
| **Working folder** | A persistent, writable folder that you open in the agent | For a full-repository clone or repository ZIP, normally the repository root; for skill-only installation, choose your own folder—it does not have to be the installed skill directory |
| **Active project** | One generation run's sources, authored SVG, reports, backups, and exports | The agent initializes it under `<working-folder>/projects/<generated-project-name>/` and reports the exact path |

Every installation path needs Python 3.10–3.14 and an installed, authenticated agent host that can read and write the working folder and run shell commands. On Windows, use `python` if `python3` is unavailable.

**Full clone or repository ZIP.** Install the dependencies and recommended fonts from the repository root.

```bash
python3 -m pip install -r requirements.txt
python3 skills/ppt-master/scripts/font_assets.py install
```

**Skill-only installation.** Replace `<installed-skill-dir>` with the directory containing `SKILL.md` and `requirements.txt`.

```bash
python3 -m pip install -r "<installed-skill-dir>/requirements.txt"
python3 "<installed-skill-dir>/scripts/font_assets.py" install
```

**Why install the fonts?** The second command downloads and verifies 18 curated OFL-1.1 open-source families (23 TTFs, including 3 true italics) and installs them in your user font folder without admin rights. Local SVG viewers, Live Preview and office apps can then use the same font files. This reduces font substitution and lets you type characters the fonts support beyond the embedded subset.

Even without local installation, PPTX export automatically embeds lightweight EOT v2.1 subsets of the available catalog fonts used in the deck. To remove only unchanged copies installed by PPT Master and keep the download cache, use `python3 skills/ppt-master/scripts/font_assets.py uninstall` or substitute `uninstall` in the skill-only command above.

The `npx skills add hugohe3/ppt-master` installation path also requires a working `npx` command, normally supplied with Node.js/npm; the repository does not specify a Node/npm minimum version. A host's own `/plugin install` command does not use that `npx` path. After installation, start the agent in the **working folder**, not in the host-managed skill cache. The execution entry point resolves the installed skill separately. Installation choices are listed in [Quick Start](../README.md#quick-start); runtime discipline is defined in [`SKILL.md`](../skills/ppt-master/SKILL.md).

### Manual single-directory skill install

If your agent loads skills from a local `skills/` directory (denoted `<agent-skills-dir>` below) and you do not use `npx skills add` or `/plugin install`, install **only** the self-contained `skills/ppt-master/` directory rather than cloning the whole repository directly into `<agent-skills-dir>/ppt-master/`:

- The repository root is a workspace checkout (`AGENTS.md` / `CLAUDE.md`, `docs/`, `projects/`) and has no top-level `SKILL.md` (`SKILL.md` sits at `skills/ppt-master/SKILL.md`), so skill loaders that expect `<skill-dir>/SKILL.md` directly will miss it, while `.git/` and non-skill workspace files are pulled into your `skills/` folder. Running `git sparse-checkout` inside `<agent-skills-dir>/ppt-master/` also keeps `.git/` and leaves `SKILL.md` nested under `skills/ppt-master/`.

Choose one of two clean single-directory layouts:

1. **From the skill-only release ZIP (recommended — no Git, smallest footprint)**:
   - Download `ppt-master-skill-*.zip` from [Releases](https://github.com/hugohe3/ppt-master/releases) and extract it with your OS archive tool (avoid asking an agent to copy files piecemeal, which can leave an incomplete copy).
   - Copy or move the entire inner `ppt-master/skills/ppt-master/` folder — not the outer `ppt-master/` directory — to `<agent-skills-dir>/ppt-master/`.
2. **Optional — link from an external Git clone (keeps `update_repo.py` updates working)**:
   - Requires a host that follows directory links and can read files outside `<agent-skills-dir>`.
   - Clone the repository to an ordinary folder outside `<agent-skills-dir>` (denoted `<repo-root>` below). Make sure `<agent-skills-dir>` exists and `<agent-skills-dir>/ppt-master` does **not** already exist (move or remove any previous copy first; otherwise `ln -s` nests the link inside the existing directory and PowerShell `Junction` errors).
   - Link only `<repo-root>/skills/ppt-master` using absolute paths:

   ```bash
   # macOS / Linux
   ln -s "<repo-root>/skills/ppt-master" "<agent-skills-dir>/ppt-master"
   ```

   ```powershell
   # Windows (PowerShell — directory junction requires no Administrator privileges)
   New-Item -ItemType Junction -Path "<agent-skills-dir>\ppt-master" -Target "<repo-root>\skills\ppt-master"
   ```

   - Later updates continue to work via `python3 "<repo-root>/skills/ppt-master/scripts/update_repo.py"`. If you use a `.env` file for image/search keys, place it in your **working folder** or `~/.ppt-master/.env` rather than relying on `<repo-root>/.env`.

For either layout, install the dependencies and recommended fonts from the same skill directory.

```bash
python3 -m pip install -r "<agent-skills-dir>/ppt-master/requirements.txt"
python3 "<agent-skills-dir>/ppt-master/scripts/font_assets.py" install
```

**Quick layout check**: confirm that `<agent-skills-dir>/ppt-master/SKILL.md` and `<agent-skills-dir>/ppt-master/workflows/routing.md` both exist directly inside the installed directory and that no `.git` directory sits there, then start your agent in a separate **working folder** (not inside `<agent-skills-dir>`).

---

## Start from a template

**Optional.** By default PPT Master uses **free design** — you don't need a template, and you can skip to the next section. Reach for one when a deck must reuse a brand identity, a communication/design method, a fixed layout set, or a recurring deck application.

**Three ways to reuse a design**

| You want… | Route | What happens |
|---|---|---|
| **Use an existing PPTX's native slide shells with new content** | Edit Native PPTX | Imports a round-trip workspace; unchanged pages restore byte-for-byte, `page_plan.json` may select/reorder/repeat/omit pages, and only planned pages are edited. |
| **Borrow style and layout for one new deck** | Generate PPTX + `inspect-reference` | Provide any mix of PPTX files, PDFs, and static PNG, JPEG, or WebP images alongside your new material. Visual analysis stays in `analysis/reference_decks/`, separate from `sources/`. No template workspace is needed. |
| **Build a recurring reusable design system, then generate future decks** | Create Template → Generate PPTX | Creates a validated Brand, Style, Layout, or Deck workspace from the reference, then authors a fresh deck. The new story, structure, and page count can differ from the source. |

For the first, give the AI your `.pptx` plus your concrete replacement material and ask it to "keep this deck's native template shell and fill in the new content" — see the [Edit Native PPTX profile](../skills/ppt-master/workflows/profiles/edit-native-pptx.md). The rest of this section covers create-template.

**To build a reusable workspace from an existing PowerPoint, explicitly request the Create Template route.** A raw `.pptx` cannot be used directly as a Generate template workspace: pass it alongside new material to Generate (`inspect-reference`) for a fresh redesign inspired by its style, or explicitly request `edit-native-pptx` when its original slide shell must stay intact. Create the reusable workspace first:

```
You: Create a reusable Deck template from projects/brand/our_deck.pptx via /create-template
```

Create Template analyzes the reference, confirms whether the result is a Brand, Style, Layout, or Deck, and then authors or materializes a new validated workspace. The importer supplies source evidence; a library workspace owns `templates/design_spec.md`, while a shared project root owns `templates/design_spec.<kind>.<id>.md`, plus any prototypes and assets required by that kind. Brand and Style are roster-free; Layout and Deck own structured SVG prototypes. If you want a PowerPoint review file for Layout or Deck, run the optional preview export; it creates `exports/<id>_template_preview.pptx` on demand. The workspace root is what you point to at generation time.

During the create-template brief, choose `library` (the existing default) or `project`. Both require `templates/` and use optional `images/`, `icons/`, and on-demand `exports/`; empty optional directories are omitted. Project scope requires an initialized target project; library scope alone adds global registration.

A created template lives in one of two places:

| Location | Path | Notes |
|---|---|---|
| **Registered in the skill library** | `skills/ppt-master/templates/local/<kind>/<id>/` | Git-ignored personal workspace plus local index registration, so it appears when you ask "what templates are available?" |
| **Under projects** | `projects/<name>/` | A shared qualified-spec root without global registration; all four kinds may coexist, with Layout taking structural precedence over Deck |

**Quick Mode** directly applies the compatible workspace roots you supply. Ask to compare templates of the same kind to open the Stage 1 selector in **Guided Mode** alongside the communication goal. A single supplied root may be preselected. Multiple roots remain candidates until you choose. You can switch to free design. A bare template name never resolves to a path. See the [Templates Guide](./templates-guide.md#how-selection-works) for the selection rules.

```
You: Make a deck from sources/report.pdf with template skills/ppt-master/templates/layouts/presentation_core/
```

Full guide → [Templates Guide](./templates-guide.md)

---

## Generate your first deck

Once the environment and working folder above are ready, the whole loop is three steps:

1. **Give the agent source material it can read** — a PDF, DOCX, Markdown file, a URL, or text pasted into chat. A folder such as `<working-folder>/inputs/` is fine; you do not need to pre-create the final `projects/<name>/` directory.
2. **Tell the AI in chat** what to turn into a deck. [Quick Mode](../skills/ppt-master/workflows/profiles/quick-generate.md) creates the active project under your working folder's `projects/` directory, reports its path, imports any files, and goes straight to authoring and export. Pasted text stays in the conversation.
   ```
   You: Make a deck from <path-to-report.pdf>
   You: Turn this text into a deck: <paste your text>
   ```
3. **Get an editable `.pptx`** at `<active-project>/exports/<project-name>_<timestamp>.pptx` unless you explicitly requested another output path. For a full-repository clone or repository ZIP this is commonly `<repository-root>/projects/<generated-project-name>/exports/...`; for skill-only installation it is `<working-folder>/projects/<generated-project-name>/exports/...`. Use the exact active-project path reported by the agent rather than looking for an unqualified repository-root `exports/`.

The agent picks the mode from your request without showing a menu. Stating your requirements up front goes straight to [Quick Mode](#quick-mode). Asking to confirm constraints upfront, supply a reference spec document, or review the outline first selects [Guided Mode](#guided-mode), even if you also ask for a quick turnaround.

---

## Quick Mode

Quick Mode is the default. State any constraints up front. The AI makes the remaining choices without a confirmation round.

```
You: Make a deck from sources/report.pdf.
You: Turn this report into about 8 slides with a dark corporate look.
You: Use report.pdf only for its palette and chart style. Build a sales review from sales.xlsx.
```

**Templates & visual references.** For recurring templates, supply up to one exact workspace root per kind (Brand, Style, Layout, Deck). The agent validates and installs them directly (Layout or Deck normally yields native Master/Layout/placeholder structure).

For one-off references, `project_manager.py inspect-reference` checks every slide and every PDF page by default. PDFs over 100 pages are sampled uniformly with a warning. The agent reviews all contact sheets (up to 16 pages each), then examines representative layouts in detail. Use `--pages` for specific PDF close-ups or omitted pages. If you supply only a topic and visual references, the agent researches the topic independently.

**Materials.** The AI converts sources, researches factual gaps, and prepares images and icons as needed. It authors editable shapes, charts, tables, and math directly. If an irreplaceable file is missing, the AI asks for it. If automated image generation or required slicing fails after retries, it continues with editable text, SVG, or prepared assets and reports the substitution.

**Delivery.** Quick Mode verifies the draft before publishing. It derives the PowerPoint theme for flat decks from finished SVGs and skips the separate `svg_final/` preview. Decisions stay in the current session. If context is lost before delivery, start again. Afterward, `reconstruct-spec` can document the finished deck in `analysis/design_spec.as-built.md`. This report cannot recover unrecorded design intent.

[Quick Mode workflow](../skills/ppt-master/workflows/profiles/quick-generate.md)

---

## Guided Mode

Ask to confirm constraints upfront, supply a reference spec document, or review the outline before authoring. You can also request Guided Mode by name.

Stage 1 confirms optional `reference_doc`, communication inputs, canvas, and template choice. After any selected templates are installed, Stage 2 opens a single-screen constraint board where every unspecified dimension defaults to **Unrestricted** — you only fill hard constraints (such as `custom_requirements`, page count, image usage, delivery purpose, or optional visual locks) and choose whether to plan a detailed outline, without AI-generated style directions locking you in. The agent records your decisions in `design_spec.md` and compiles `spec_lock.md` from it.

“Use Guided Mode and choose for me” delegates both stages to the agent. It summarizes its choices in chat without opening the confirmation page.

[Guided Mode workflow](../skills/ppt-master/workflows/generate-pptx.md)

---

## Live preview & visual edits

In local interactive runs, both Quick Mode and Guided Mode open a browser live preview before P01 at the URL reported by the launcher while the deck is being generated (skip on headless/remote runs unless requested). It prefers `http://localhost:6060` and uses the next free port when `6060` is occupied.

- **Watch pages render live** as the AI produces them.
- **Edit directly, no AI** — select an element to change its text, color, font, or size in the side panel; drag it to reposition, or nudge with the arrow keys (`Shift` = 10px). `Ctrl+Z` undoes. Edits preview instantly and write to `svg_output/` when you click **Apply changes**.
- **Or annotate for the AI** — click an element, type what you want changed, click **Add annotation** to stage it, then click **Apply changes** to write the annotation markers to `svg_output/`. Return to chat and say "apply my annotations"; the AI rewrites that region and re-exports the PPTX.

PPT Master was chat-only by design; visual editing was folded in after enough users asked for it (built on [@WodenJay](https://github.com/WodenJay)'s [PR #85](https://github.com/hugohe3/ppt-master/pull/85)).

Full guide → [Live Preview Stage](../skills/ppt-master/workflows/stages/live-preview.md)

---

## Animations & transitions

Ordinary generation in Quick Mode and Guided Mode creates `animations.json` by default. PowerPoint stores transitions and object animation as native OOXML. Standalone CLI export without a sidecar defaults to a `fade` transition and no object animation. Use `-a auto` or one of the 203 `entrance_*` / `emphasis_*` / `path_*` / `exit_*` presets for deck-wide effects. The 29 former short names remain valid for compatibility.

Animation settings are strict: unknown effects or Start modes, invalid timing values, and missing sidecar targets fail instead of silently becoming another effect. Before the result replaces an existing output, PPT Master reads the candidate package back and checks timing placement, IDs, shape targets, effects, durations, and Start modes. Microsoft PowerPoint is the primary motion-validation target; other presentation apps can open the PPTX but may map individual animation effects differently.

Full guide → [Animations & Transitions](./animations.md)

---

## Narration & video

Turn the speaker notes into per-slide voice narration, embed the audio back into the PPTX, and let PowerPoint export the deck as a synced-narration MP4 — no third-party tools.

```
You: Generate narration for this deck and re-export with audio embedded.
You: Generate narration audio for this deck
```

Narration defaults to `edge-tts` (about 90 locales). Cloud providers offer additional voices. Quick Mode and direct Edit Native PPTX apply your choices and fill in missing settings automatically; Guided Mode (or Edit Native PPTX when confirmation is requested) confirms the settings once.

Full guide → [Audio Narration & Video Export](./audio-narration.md)

---

## Use a cloned voice

Bring your own cloned voice from ElevenLabs / MiniMax / Qwen / CosyVoice / OpenAI (recording-based voices, eligible accounts) and have the whole deck narrated in *your* voice (or a presenter's, with permission). Clone once in the provider's console, then pass the `voice_id` — PPT Master reads every slide's notes in that voice and embeds the result back into the PPTX.

Full guide → [Use a cloned voice](./audio-narration.md#use-a-cloned-voice)

---

## When something goes wrong

The [FAQ](./faq.md) is the living troubleshooting reference — continuously updated from real user reports. Quick pointers for the most common situations:

| Situation | First thing to try |
|---|---|
| The AI drifts or forgets a step | Ask it to re-read `skills/ppt-master/SKILL.md`, `skills/ppt-master/workflows/routing.md`, and the selected route authority. |
| Visual quality disappoints | Point to a specific slide and describe the change you want. Share a visual reference or enable optional AI image generation for custom artwork. |
| Text overflows or elements overlap | Re-run that page, or fix it in live preview; see the [FAQ](./faq.md). |
| No image-generation API key | Use the host's native image tool when available; otherwise zero-config web search still works. See the [FAQ](./faq.md). |
| Animations or some effects look off in another app | Microsoft PowerPoint is the primary motion-validation target. Keynote / WPS / LibreOffice can open the `.pptx`, but may remap or omit individual effects or Start semantics; validate motion-critical delivery in PowerPoint. |
| A long deck might blow the context window | Use Guided Mode with Spec Refinement (or open a fresh chat and say `resume execution projects/<project_name>`); details in the [FAQ](./faq.md). |

For model choice, cost, chart editability, custom templates, and more, the [FAQ](./faq.md) is the place to look.
