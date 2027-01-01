# 快速入门

[English](../getting-started.md) | [中文](./getting-started.md)

---

最快做出第一份 deck 的路径、围绕它的各项能力——模板、实时预览、动画、旁白、声音复刻——以及出问题时去哪里查。章节大致按你真实使用时遇到它们的顺序排列。每节都是精简版,需要细节就点 **完整说明 →** 链接。

- [配置安装目录与工作目录](#配置安装目录与工作目录)
- [用模板](#用模板)
- [做出第一份 deck](#做出第一份-deck)
- [快速模式](#快速模式)
- [常规模式](#常规模式)
- [实时预览与可视化修改](#实时预览与可视化修改)
- [转场与动画](#转场与动画)
- [旁白与视频](#旁白与视频)
- [使用复刻音色](#使用复刻音色)
- [遇到问题怎么办](#遇到问题怎么办)

---

## 配置安装目录与工作目录

启动 Agent 前，先分清三个目录：

| 目录 | 它是什么 | 怎样产生 |
|---|---|---|
| **Skill 安装目录** | 包含 `SKILL.md`、`requirements.txt`、工作流与脚本的 PPT Master 包 | 完整仓库 clone 或仓库 ZIP 中是 `skills/ppt-master/`；skill-only release ZIP 中是解压后内层的 `ppt-master/skills/ppt-master/`；marketplace/plugin 安装则使用宿主管理的安装位置 |
| **工作目录** | 你在 Agent 中打开的、可持久保存且可写的目录 | 完整仓库 clone 或仓库 ZIP 通常使用仓库根目录；skill-only 安装则自行选择，不必是 skill 安装目录 |
| **活动项目** | 一次生成任务的来源、SVG、报告、备份与导出物所在目录 | Agent 会在 `<工作目录>/projects/<生成的项目名>/` 下初始化，并报告精确路径 |

所有安装方式都需要 Python 3.10–3.14，以及一个已经安装和鉴权、能够读写工作目录并执行 shell 命令的 Agent host。Windows 下若 `python3` 不可用，请改用 `python`。

**克隆完整仓库或下载仓库 ZIP** 后，在仓库根目录安装依赖和推荐字体。

```bash
python3 -m pip install -r requirements.txt
python3 skills/ppt-master/scripts/font_assets.py install
```

**仅安装技能** 时，请将 `<installed-skill-dir>` 替换为同时包含 `SKILL.md` 和 `requirements.txt` 的目录。

```bash
python3 -m pip install -r "<installed-skill-dir>/requirements.txt"
python3 "<installed-skill-dir>/scripts/font_assets.py" install
```

**为什么推荐安装字体？** 第二条命令会下载并校验 18 个精选 OFL-1.1 开源字体家族（23 个 TTF 文件，含 3 款真斜体），安装到当前用户的字体目录，无需管理员权限。这样，原始 SVG、实时预览、PowerPoint、WPS 和 Keynote 能 1:1 匹配字体，本地改稿时也能用同一字体输入原稿中没有的字。

即使跳过本地安装，导出 PPTX 时仍会为文稿用到且可获取的精选字体自动嵌入轻量 EOT v2.1 子集。运行 `python3 skills/ppt-master/scripts/font_assets.py uninstall`（仅安装技能时，将对应命令末尾的 `install` 换成 `uninstall`）只会卸载本工具安装后未改动的字体，保留下载缓存。

使用 `npx skills add hugohe3/ppt-master` 还要求本机有可用的 `npx` 命令，通常由 Node.js/npm 提供；仓库没有规定 Node/npm 的最低版本。Host 自带的 `/plugin install` 不走这条 `npx` 路径。安装完成后，从**工作目录**启动 Agent，不要从 host 管理的 skill 缓存目录启动；执行入口会单独解析已安装 skill。安装方式见[快速开始](../../README_CN.md#快速开始)，运行规范见 [`SKILL.md`](../../skills/ppt-master/SKILL.md)。

### 手动单目录 Skill 安装

如果所用 Agent 从本地 `skills/` 目录加载技能（下文记为 `<agent-skills-dir>`），且不走 `npx skills add` 或 `/plugin install`，请**只**安装自包含的 `skills/ppt-master/` 目录，不要把完整仓库直接克隆进 `<agent-skills-dir>/ppt-master/`：

- 仓库根目录对应完整工作区模式（包含 `AGENTS.md` / `CLAUDE.md`、`docs/`、`projects/`），顶层没有 `SKILL.md`（实际位于 `skills/ppt-master/SKILL.md`）。按 `<skill-dir>/SKILL.md` 直接扫描的加载器会漏掉它，同时 `.git/` 和非技能工作区文件也会被带入 `skills/` 目录。在 `<agent-skills-dir>/ppt-master/` 内执行 `git sparse-checkout` 同样会保留 `.git/` 且 `SKILL.md` 仍嵌套在 `skills/ppt-master/` 下。

可选以下两种干净的单目录安装方式：

1. **从纯技能 Release ZIP 提取（推荐——无需 Git，体积最小）**：
   - 到 [Releases](https://github.com/hugohe3/ppt-master/releases) 页面下载 `ppt-master-skill-*.zip`，使用系统自带解压工具解压（不要让 Agent 逐文件代复制，以免遗漏目录）。
   - 将解压后内层的整个 `ppt-master/skills/ppt-master/` 文件夹（而非最外层的 `ppt-master/`）复制或移动到 `<agent-skills-dir>/ppt-master/`。
2. **可选——从仓库外 Git clone 链接子目录（保留 `update_repo.py` 一键更新）**：
   - 前提：所用宿主会跟随目录链接，且允许读取 `<agent-skills-dir>` 之外的文件。
   - 先把完整仓库克隆到 `<agent-skills-dir>` 之外的普通目录（下文记为 `<repo-root>`）。请确认父目录 `<agent-skills-dir>` 已存在且 `<agent-skills-dir>/ppt-master` **尚不存在**（若此前放过旧副本，先移走或删除；否则 `ln -s` 会把链接嵌套建在旧目录里面，PowerShell 目录联接则会直接报错）。
   - 使用绝对路径仅链接 `<repo-root>/skills/ppt-master`：

   ```bash
   # macOS / Linux
   ln -s "<repo-root>/skills/ppt-master" "<agent-skills-dir>/ppt-master"
   ```

   ```powershell
   # Windows（PowerShell — 目录联接无需管理员权限）
   New-Item -ItemType Junction -Path "<agent-skills-dir>\ppt-master" -Target "<repo-root>\skills\ppt-master"
   ```

   - 后续仍可通过 `python3 "<repo-root>/skills/ppt-master/scripts/update_repo.py"` 正常更新。如需通过 `.env` 配置生图或搜索密钥，请放在**工作目录**或 `~/.ppt-master/.env`，不要依赖 `<repo-root>/.env`。

任选一种方式后，均可用下面两条命令安装依赖和推荐字体。

```bash
python3 -m pip install -r "<agent-skills-dir>/ppt-master/requirements.txt"
python3 "<agent-skills-dir>/ppt-master/scripts/font_assets.py" install
```

**目录结构快速核验**：确认 `<agent-skills-dir>/ppt-master/SKILL.md` 与 `<agent-skills-dir>/ppt-master/workflows/routing.md` 直接存在于安装目录中，且 `<agent-skills-dir>/ppt-master/` 下不含 `.git` 目录；随后在独立的**工作目录**（不要在 `<agent-skills-dir>` 内）启动 Agent。

---

## 用模板

**可选。** 默认走**自由设计**——不需要模板,可以直接跳到下一节。只有当 deck 必须复用品牌身份、沟通与设计方法、固定版式或重复使用的 Deck 应用时,才需要模板。

**复用已有设计的三种方式**

| 你想要… | 路径 | 会发生什么 |
|---|---|---|
| **保留原 PPT 的原生页面壳，直接填新内容** | Edit Native PPTX | 导入 round-trip 工作区；未改页面逐字节恢复，`page_plan.json` 可选页、重排、重复或省略，且只编辑计划中的页面。 |
| **为这一次汇报借鉴风格与版式** | Generate PPTX + `inspect-reference` | 把参考文件与新资料一起交给 AI，可混合提供 PPTX、PDF 和静态 PNG、JPEG 或 WebP 图片。视觉分析结果保存在 `analysis/reference_decks/`，与 `sources/` 中的内容资料分开，无需先建模板工作区。 |
| **沉淀长期可复用的设计系统，供未来反复调用** | Create Template → Generate PPTX | 从参考材料创建经过验证的 Brand、Style、Layout 或 Deck 工作区，再创作一份新 deck。新故事、结构与页数都可以不同于来源。 |

前者：把 `.pptx` 连同具体替换素材给 AI，明确要求「保留原模板外壳并填入新内容」——见 [Edit Native PPTX 模式](../../skills/ppt-master/workflows/profiles/edit-native-pptx.md)。本节其余部分讲 create-template。

**想把某份现成 PowerPoint 做成可复用工作区，必须显式请求 Create Template 路线。** 未经处理的 `.pptx` 不能直接当作 Generate 模板工作区：搭配新材料借鉴风格重画默认走 Generate（`inspect-reference`），明确要死保原幻灯片外壳时走 `edit-native-pptx`。先创建可复用工作区：

```
你：用 /create-template 从 projects/brand/our_deck.pptx 创建一个可复用 Deck 模板
```

Create Template 会分析参考材料，确认结果属于 Brand、Style、Layout 还是 Deck，再创作或物化一个经过验证的新工作区。导入器只提供来源证据；library 工作区拥有 `templates/design_spec.md`，共享 project root 则拥有 `templates/design_spec.<kind>.<id>.md`，以及该 kind 真正需要的原型和素材。Brand 与 Style 不含 roster；Layout 与 Deck 拥有 structured SVG 原型。如果需要 Layout 或 Deck 的 PowerPoint 评审文件，再显式运行可选预览导出；它会按需创建 `exports/<id>_template_preview.pptx`。生成时引用的是工作区根目录。

在 create-template 简报中选择 `library`（沿用原默认）或 `project`。两种范围都要求 `templates/`，并使用可选的 `images/`、`icons/` 和按需生成的 `exports/`；空的可选目录直接省略。项目范围要求给出已初始化的目标项目；只有全局库范围会执行注册。

复刻出的模板可以放在两个位置之一:

| 位置 | 路径 | 说明 |
|---|---|---|
| **注册进 skill 库** | `skills/ppt-master/templates/local/<kind>/<id>/` | 由 Git 忽略的个人工作区并注册到本地索引；问“有哪些模板”时会被列出来 |
| **放在 projects 下** | `projects/<name>/` | 不执行全局注册的共享限定名 spec root；四种 kind 均可共存，结构由 Layout 优先于 Deck |

**快速模式**直接应用你提供的、可以组合的精确工作区根目录。要求比较多个同类型模板时，AI 会进入**常规模式**，在第一阶段同时确认沟通目标和模板选择。只提供一个根目录时界面可预选它，多个根目录则保留为候选，你也可以切换到自由设计。只写模板名不会自动解析为路径。详见[模板指南](./templates-guide.md)。

```
你：用 sources/report.pdf 做 deck,模板用 skills/ppt-master/templates/layouts/presentation_core/
```

完整说明 → [模板指南](./templates-guide.md)

---

## 做出第一份 deck

准备好上面的环境和工作目录后，整个流程就三步：

1. **把 Agent 可读取的源材料交给它**——PDF、DOCX、Markdown、网址，或直接粘贴的文字都可以。放在 `<工作目录>/inputs/` 之类的目录即可，不需要先手工创建最终的 `projects/<name>/`。
2. **在对话里告诉 AI** 要把什么做成 PPT。[快速模式](../../skills/ppt-master/workflows/profiles/quick-generate.md)会在工作目录的 `projects/` 下创建活动项目，报告精确路径，导入提供的文件，随后直接创作并导出。粘贴的文字保留在对话上下文。
   ```
   你：用 <报告文件路径.pdf> 做一份 PPT
   你：把这份内容做成 PPT：<粘贴你的文字>
   ```
3. **拿回可编辑的 `.pptx`**。除非显式指定其他输出路径，文件位于 `<活动项目>/exports/<项目名>_<时间戳>.pptx`。完整仓库 clone 或仓库 ZIP 通常对应 `<仓库根目录>/projects/<生成的项目名>/exports/...`；skill-only 安装则对应 `<工作目录>/projects/<生成的项目名>/exports/...`。应以 Agent 报告的活动项目精确路径为准，不要到仓库根目录查找一个没有项目上下文的 `exports/`。

AI 根据你的要求直接开始，无需先选模式。在开场写明你的需求即默认走[快速模式](#快速模式)一步直出；要求前置确认限制条件、指定参考规范文档或先审大纲，则会进入[常规模式](#常规模式)，优先满足审阅与把控需求。

---

## 快速模式

快速模式是默认流程。你可以在开场说明限制条件，其余事项由 AI 自主决定，直接生成，无需来回确认。

```
你：用 sources/report.pdf 做一份 PPT。
你：把这份报告做成 8 页左右的深色商务风 PPT。
你：只参考 report.pdf 的配色和图表风格，用 sales.xlsx 的数据做销售复盘。
```

**模板与视觉参考。** 若使用长期复用的模板工作区，品牌、风格、版式、整套演示文稿每类最多提供一个精确根目录，AI 直接校验并安装（版式或整套模板通常会保留原生母版与占位符结构）。

一次性参考设计时，`project_manager.py inspect-reference` 默认逐页检查 PPTX 和 PDF。只有 PDF 超过 100 页时才会均匀抽样并提示。AI 会先看完所有总览图（每张最多 16 页），再查看典型版式的高清单页。可用 `--pages` 指定 PDF 页码，查看细节或补看遗漏的页面。如果你只提供新主题和视觉参考，AI 会独立调研新主题。

**素材。** AI 按需转换来源、补齐事实、准备图片和图标，直接创作可编辑的形状、图表、表格和公式。缺少不可替代的文件时，AI 会请你提供。自动生图或必要切片在重试后仍失败时，AI 会改用可编辑文字、SVG 或已有素材继续生成，并在交付时说明替代情况。

**交付。** 快速模式先验证草稿再发布。扁平结构的 PowerPoint 主题从成品 SVG 自动提取，快速模式跳过单独的 `svg_final/` 预览步骤。设计决策保留在当前会话，交付前若丢失上下文，需重新开始。交付后可用 `reconstruct-spec` 将成品信息记录到 `analysis/design_spec.as-built.md`，报告无法恢复未记录的设计意图。

[快速模式工作流](../../skills/ppt-master/workflows/profiles/quick-generate.md)

---

## 常规模式

要求前置确认限制条件、指定参考规范文档，或在制作前先审阅大纲时，都会启用常规模式。你也可以直接指定常规模式。

第一阶段确认可选的 `reference_doc`（参考规范文档）、基础沟通信息、画布和模板选择。安装所选模板后，第二阶段打开一屏约束板，未指定的维度默认均为「不设限」——你只需填写硬约束（如 `custom_requirements`、页数、图片使用、交付场景或按需展开的视觉限制），并选择是否规划详细大纲，AI 不再提前推荐固定风格方案把你锁死。AI 把确认结果写入 `design_spec.md`，再据此编译 `spec_lock.md`。

说「走常规模式，但由你替我选」，AI 会代你完成两个阶段的选择，在对话中汇总结果，无需打开确认页。

[常规模式工作流](../../skills/ppt-master/workflows/generate-pptx.md)

---

## 实时预览与可视化修改

本地交互生成时，快速模式和常规模式都会在开始写 P01 前自动打开实时预览浏览器地址（由启动器报告；无头/远程或显式关闭时跳过）。它优先使用 `http://localhost:6060`，若 `6060` 已被占用则使用下一个空闲端口。

- **实时看着每页渲染**出来。
- **直接改,无需 AI** —— 选中元素后在右栏改文字、颜色、字体、字号;拖拽即可移动,或用方向键微调(`Shift` = 10px),`Ctrl+Z` 撤销。改动即时预览,点 **Apply changes** 写回 `svg_output/`。
- **或写标注交给 AI** —— 点选元素写一句要改成什么，点 **Add annotation** 暂存，再点 **Apply changes** 把标注标记写入 `svg_output/`；回到对话说“应用标注”（或 “apply my annotations”），AI 会改写那块区域并重新导出 PPTX。

PPT Master 最初是纯对话设计;可视化编辑是在很多用户提出后融入的(建立在 [@WodenJay](https://github.com/WodenJay) 的 [PR #85](https://github.com/hugohe3/ppt-master/pull/85) 之上)。

完整说明 → [实时预览阶段](../../skills/ppt-master/workflows/stages/live-preview.md)

---

## 转场与动画

快速模式和常规模式在生成普通演示文稿时默认创建 `animations.json`。PowerPoint 使用原生 OOXML 保存页间转场和对象动画。单独调用命令行导出且没有动画配置文件时，默认使用 `fade` 转场，不启用对象动画。整份文稿可使用 `-a auto` 或 203 个 `entrance_*` / `emphasis_*` / `path_*` / `exit_*` 预设之一，29 个旧短名称继续兼容。

动画设置是严格的：未知效果或 Start 模式、非法时序值、缺失的 sidecar 目标都会直接失败，而不会悄悄变成另一种效果。在结果替换现有输出之前，PPT Master 会回读候选包，检查 timing 位置、ID、形状目标、效果、时长和 Start 模式。Microsoft PowerPoint 是动效行为的主要验证目标；其他演示软件可以打开该 PPTX，但对个别动画效果的映射可能不同。

完整说明 → [转场与动画](./animations.md)

---

## 旁白与视频

把演讲者备注按页生成语音旁白,把音频嵌回 PPTX,再用 PowerPoint 导出带旁白的 MP4——无需第三方工具。

```
你：给这个 PPT 生成音频,并把音频嵌回重新导出
你：给这个 PPT 生成音频
```

旁白默认使用 `edge-tts`（约 90 种语区），也可配置云端服务商使用其他音色。快速模式与直接执行的 Edit Native PPTX 会遵循你的要求并自动补齐未指定的设置；常规模式（或要求提前确认的 Edit Native PPTX）会一次确认全部设置。

完整说明 → [音频旁白与视频导出](./audio-narration.md)

---

## 使用复刻音色

用 ElevenLabs / MiniMax / Qwen / CosyVoice / OpenAI(录音复刻,需符合资格的账号)复刻你自己的声音(或在授权前提下复刻演讲者的声音),让整份 deck 用 *你的声音* 念出来。在 provider 控制台复刻一次,把得到的 `voice_id` 传进来,PPT Master 就会用这个音色逐页朗读备注并嵌回 PPTX。

完整说明 → [使用复刻音色](./audio-narration.md#使用复刻音色)

---

## 遇到问题怎么办

[常见问题(FAQ)](./faq.md) 是持续更新的排查真值——来自真实用户反馈。最常见情况的快速指引:

| 情况 | 先试这个 |
|---|---|
| AI 跑偏或漏了步骤 | 让它重新读 `skills/ppt-master/SKILL.md`、`skills/ppt-master/workflows/routing.md` 和已选路线的权威文档。 |
| 视觉质量不理想 | 指出具体页码，说明希望怎么改。可以附上风格参考图，需要定制配图时再开启 AI 生图。 |
| 文字溢出或元素重叠 | 重跑那一页,或用实时预览修;详见 [FAQ](./faq.md)。 |
| 没有生图 API key | Agent host 提供原生生图时直接使用,否则零配置网络图片搜索仍可用;见 [FAQ](./faq.md)。 |
| 动画或部分效果在别的软件里不对 | Microsoft PowerPoint 是动效行为的主要验证目标。Keynote / WPS / LibreOffice 可以打开 `.pptx`，但可能重新映射或省略个别效果或 Start 语义；动效关键交付应在 PowerPoint 中验证。 |
| 担心长 deck 撑爆上下文 | 开启常规模式的规范评审，或在新对话说 `继续生成 projects/<项目名>` 续跑；详见 [FAQ](./faq.md)。 |

模型选择、费用、图表可编辑性、自定义模板等,都在 [FAQ](./faq.md) 里。
