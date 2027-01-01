<p align="center">
  <a href="docs/assets/brand/ppt-master-logo.png"><img src="docs/assets/brand/ppt-master-logo-readme.webp" alt="PPT Master" width="360"></a>
</p>

# PPT Master — AI 生成原生 PowerPoint，支持任意文档输入

[![Version](https://img.shields.io/github/v/release/hugohe3/ppt-master?label=version&color=blue)](https://github.com/hugohe3/ppt-master/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![GitHub stars](https://img.shields.io/github/stars/hugohe3/ppt-master.svg)](https://github.com/hugohe3/ppt-master/stargazers)
[![AtomGit stars](https://atomgit.com/hugohe3/ppt-master/star/badge.svg)](https://atomgit.com/hugohe3/ppt-master)
[![The Agentic Leaderboard](https://www.theagenticleaderboard.com/badges/ppt-master.svg)](https://www.theagenticleaderboard.com/agent/?q=ppt-master)

<p align="center">
  <a href="https://trendshift.io/repositories/25760?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-25760" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/repositories/25760" alt="hugohe3%2Fppt-master | Trendshift" width="250" height="55"/></a>
  <a href="https://www.star-history.com/hugohe3/ppt-master"><picture><source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/badge?repo=hugohe3/ppt-master&type=rank&theme=dark" /><img alt="Star History Rank" src="https://api.star-history.com/badge?repo=hugohe3/ppt-master&type=rank" width="186" height="55" /></picture></a>
</p>

[English](./README.md) | 中文

> [!IMPORTANT]
> **📢 强烈建议升级至 `v8.x` 及以上版本：** 随着新一代大模型推理与视觉能力越来越强，过往依赖重前置锁定与重风格目录的旧架构已经不再适配新模型。`v8.x` 重构了核心工作流——默认完整十维静默规划、逐页手写原生 SVG 一步直出、未显式约束项均为可变 Reference 不框死模型发挥，并配合本地数据生成与交付核验工具链，**用比之前少得多的 Token，生成质量更高、更稳定的原生 PowerPoint**。老用户请尽快拉取更新（见下方[日常更新](#日常更新)）。

> 💼 **我正在寻找新的发展机会。** 投融资背景（CPA · CPV · 咨询工程师），也做 AI 工具与开源产品，各类机会都欢迎交流：[heyug3@gmail.com](mailto:heyug3@gmail.com)，更多见 [hehugo.com](https://www.hehugo.com/)。

> 🆕 **我做了一个建设项目经济评价网站：[cs.hehugo.com](https://cs.hehugo.com/)**——风光储模板现已向所有用户开放，注册即可使用（某商业软件同类模块售价 10 万元）。

## ❤️ 赞助

本项目由 <a href="https://www.kimi.com/code/?aff=ppt-master">Kimi</a>、<a href="https://www.packyapi.ai/register?aff=ppt-master">PackyCode</a>、<a href="https://apikey.fan/register?aff=PPT-MASTER">APIKEY.FAN</a>、<a href="https://runapi.site/register?aff=WMLJ">RunAPI</a>、<a href="https://www.deskbuff.cn/?channel=9190">暴喵 AI 管家</a> 等赞助方支持，得以持续免费开源。

> **[想出现在这里？](SPONSORING_CN.md)**

<details open>
<summary>点击收起</summary>

<p align="center">
  <a href="https://www.kimi.com/code/?aff=ppt-master"><img src="https://gcdn.moonshot.cn/growth-cdn/sponsor/kimi-zh.png" alt="Kimi" width="100%"></a>
</p>

感谢 [Kimi](https://www.kimi.com/code/?aff=ppt-master) 赞助本项目！[Kimi K3](https://platform.kimi.com/docs/guide/kimi-k3-quickstart) 是全球首个开源 3T 级模型，拥有原生视觉能力与 100 万 Token 上下文。搭配 PPT Master，K3 可以理解 PDF、DOCX、网页等原始资料，提炼重点、规划演示逻辑，并生成可在 PowerPoint 中继续修改的原生可编辑 PPTX。

**立即体验 [Kimi Code](https://www.kimi.com/code/?aff=ppt-master)（[中文站](https://www.kimi.com/code/?aff=ppt-master)｜[Global](https://www.kimi.ai/code/?aff=ppt-master)），或通过 Kimi 开放平台（[中文站](https://platform.kimi.com?aff=ppt-master)｜[Global](https://platform.kimi.ai?aff=ppt-master)）使用 API。**

<hr>

<table>
  <tr>
    <td width="180"><a href="https://www.packyapi.ai/register?aff=ppt-master"><img src="docs/assets/sponsors/packycode.png" alt="PackyCode" width="150"></a></td>
    <td>感谢 PackyCode 赞助了本项目！PackyCode 是一家稳定、高效的 API 中转服务商，提供 Claude Code、Codex、Gemini 等多种中转服务。PackyCode 为本项目的用户提供了特别优惠，使用<a href="https://www.packyapi.ai/register?aff=ppt-master">此链接</a>注册并在充值时填写"ppt-master"优惠码，可以享受 9 折优惠。</td>
  </tr>
  <tr>
    <td width="180"><a href="https://apikey.fan/register?aff=PPT-MASTER"><img src="docs/assets/sponsors/apikey-fan.png" alt="APIKEY.FAN" width="150"></a></td>
    <td>感谢 APIKEY.FAN 赞助了本项目！APIKEY.FAN 是一家专业的企业级 AI 中转站，致力于为企业和开发者提供稳定、高效、低成本的 AI 中转服务。平台支持 Claude、OpenAI、Gemini 等主流热门模型，价格低至官方原价的 <strong>7%</strong>。通过<a href="https://apikey.fan/register?aff=PPT-MASTER">本项目专属链接</a>注册，还可享受最高 <strong>永久充值 95 折</strong> 专属优惠。</td>
  </tr>
  <tr>
    <td width="180"><a href="https://runapi.site/register?aff=WMLJ"><img src="docs/assets/sponsors/runapi.png" alt="RunAPI" width="150"></a></td>
    <td>感谢 RunAPI 赞助了本项目！RunAPI 是一个高效稳定的 API 平台，一个 API Key 即可访问 OpenAI、Claude、Gemini、DeepSeek、Grok 等 150+ 主流模型，价格低至官方原价的 <strong>1 折</strong>，极其稳定，可无缝兼容 Claude Code 等工具。RunAPI 为 PPT Master 用户提供专属福利：通过<a href="https://runapi.site/register?aff=WMLJ">本项目专属链接</a>注册并联系管理员，即可领取 <strong>￥7 的免费额度</strong>。</td>
  </tr>
  <tr>
    <td width="180"><a href="https://www.deskbuff.cn/?channel=9190"><img src="docs/assets/sponsors/baomiao.png" alt="暴喵 AI 管家" width="150"></a></td>
    <td>想用 PPT Master 又怕折腾环境或连不上？暴喵 AI 管家（<a href="https://www.deskbuff.cn/?channel=9190">deskbuff.cn</a>）一键装好 PPT Master Skill 与环境，主流 Agent 稳定直连、开箱即用，搭配精选插件与国产大模型通道，一键开跑。<blockquote>专属福利：登录输兑换码 【PPTM】，免费领会员 + API 积分（抵扣 token），零成本出你的第一份 AI PPT！</blockquote></td>
  </tr>
</table>

</details>

> **可编辑早已是及格线——真正拉开差距的是原生深度。** PPT Master 交付的是一份真正的 PowerPoint：主题与母版、原生形状、数据驱动的图表与表格、原生公式与动效，既不是扁平文本框堆砌，也不是套模板填空。默认把内容组织与逐页设计合二为一、一步直出成稿，需要精细把控时也能按需切入「约束优先」的确认模式，并且这份原生深度仍在**持续向 PowerPoint 本身靠拢**。形态上，它是运行在任意 Agent 工具里的本地工作流：把主题或材料交给 AI，就在本机直接导出 `.pptx`，数据不出本地，不锁定平台与模型。工作原理与能力边界 → [产品定位](#产品定位)。

<p align="center">
  <a href="#快速开始"><strong>快速开始</strong></a> ·
  <a href="https://hugohe3.github.io/ppt-master-examples/"><strong>在线预览</strong></a> ·
  <a href="https://github.com/hugohe3/ppt-master-examples"><strong>示例下载</strong></a> ·
  <a href="./docs/zh/faq.md"><strong>常见问题</strong></a> ·
  <a href="./docs/zh/roadmap.md"><strong>路线图</strong></a>
</p>

<table>
  <tr>
    <td align="center" width="33%">
      <a href="https://hugohe3.github.io/ppt-master-examples/viewer.html?project=ppt169_ds_01_dunhuang_art&amp;filter=deepseek-flash"><img src="docs/assets/screenshots/preview_ds_01_dunhuang_art.webp" alt="敦煌壁画艺术 — 敦煌色谱（DeepSeek-Flash v8.4.0 实测）" /></a><br/>
      <sub><b>敦煌壁画艺术</b> — 波浪形雕塑封面、4 张原生 Excel 图表与 108 组对象动画</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://hugohe3.github.io/ppt-master-examples/viewer.html?project=ppt169_ds_06_bauhaus_design&amp;filter=deepseek-flash"><img src="docs/assets/screenshots/preview_ds_06_bauhaus_design.webp" alt="包豪斯百年设计史 — BAUHAUS 100（DeepSeek-Flash v8.4.0 实测）" /></a><br/>
      <sub><b>包豪斯百年设计史</b> — 弧形建筑画框、2 张原生 Excel 图表与 1 张设计脉络原生表</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://hugohe3.github.io/ppt-master-examples/viewer.html?project=ppt169_ds_07_quantum_blueprint&amp;filter=deepseek-flash"><img src="docs/assets/screenshots/preview_ds_07_quantum_blueprint.webp" alt="超导量子工程蓝图（DeepSeek-Flash v8.4.0 实测）" /></a><br/>
      <sub><b>超导量子工程蓝图</b> — 深海蓝工程图纸：五级稀释制冷机架构与 2 张原生 Excel 图表</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <a href="https://hugohe3.github.io/ppt-master-examples/viewer.html?project=ppt169_ds_02_glp1_biotech&amp;filter=deepseek-flash"><img src="docs/assets/screenshots/preview_ds_02_glp1_biotech.webp" alt="GLP-1 医药投研报告（DeepSeek-Flash v8.4.0 实测）" /></a><br/>
      <sub><b>GLP-1 医药投研报告</b> — 4 张原生 Excel 图表（含瀑布与研发漏斗）及 1 张原生表格</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://hugohe3.github.io/ppt-master-examples/viewer.html?project=ppt169_ds_08_indie_game_launch&amp;filter=deepseek-flash"><img src="docs/assets/screenshots/preview_ds_08_indie_game_launch.webp" alt="独立游戏像素发布会 — 星港纪事（DeepSeek-Flash v8.4.0 实测）" /></a><br/>
      <sub><b>独立游戏像素发布会</b> — 像素港湾路演，内置 6 张原生 Excel 图表</sub>
    </td>
    <td align="center" width="33%">
      <a href="https://hugohe3.github.io/ppt-master-examples/viewer.html?project=ppt169_ds_10_garden_ink&amp;filter=deepseek-flash"><img src="docs/assets/screenshots/preview_ds_10_garden_ink.webp" alt="江南园林与宋代山水 — 咫尺千里（DeepSeek-Flash v8.4.0 实测）" /></a><br/>
      <sub><b>江南园林与宋代山水</b> — 水墨长卷美学，配 3 张原生 Excel 图表与 1 张名园原生表</sub>
    </td>
  </tr>
</table>

<p align="center">
  <strong>以上 6 套均由 DeepSeek-Flash 在 Qoder CLI 中基于 PPT Master v8.4.0（默认快速模式）用同一句零引导提示词生成。</strong>画廊提供每套的提示词、原始材料及积分记录。<br/>
  <sub>下载任意一份 .pptx 在 PowerPoint 里打开，是感受真实原生编辑深度最快的方式。<br/><a href="https://hugohe3.github.io/ppt-master-examples/?filter=deepseek-flash"><strong>查看全部 10 套 DeepSeek-Flash 专项实测（含提示词与积分消耗）→</strong></a> · <a href="https://hugohe3.github.io/ppt-master-examples/">全部在线示例</a> · <a href="https://github.com/hugohe3/ppt-master-examples">示例仓库</a> · <a href="./docs/zh/why-ppt-master.md">为什么选 PPT Master？</a></sub>
</p>

---

## 产品定位

**所谓原生深度，是指你能拿到多少真正的 PowerPoint 对象模型。** 带调节手柄的原生形状与连接符、按需开启的数据驱动图表与表格、原生 OMML 数学公式、完整的文本 / 图片 / 填充 / 效果体系——点开任意元素，都能作为原生 PowerPoint 对象继续编辑。哪怕走自由设计，导出器也会从成品自动提炼真正的 PowerPoint 主题色与字体（`theme1.xml`）；走模板或结构化路线时，还能直接产出带真正母版与版式继承（`p:sldMaster` / `p:sldLayout`）的演示文稿。

这份深度也是**一个持续演进的方向，而非静态清单。** PPT Master 的北极星是不断向 PowerPoint 本身靠拢，逐版本集成更多原生能力，持续缩小「AI 生成」与「手工精做」之间的差距。[PowerPoint ↔ SVG 映射指南](./docs/zh/powerpoint-svg-mapping.md) 逐条、诚实地记录了当前的覆盖范围——其中 SmartArt 是刻意的取舍，而非缺口。

使用方式上，它作为一套工作流运行在具备 Agent 能力的 AI 工具中：只需在对话框里说一句"用这份 PDF 做一份 PPT"，默认就会以**快速模式**在本机一步完成资料分析、页面创作、渲染核验与 `.pptx` 导出；需要提前确认硬约束、指定参考规范文档或先审大纲时，再按需切入**常规模式**。全程无需写代码，你只做三件事——装 Python、装一个 AI 工具、把材料放进来。

PPT Master 还能**借鉴一份或多份 PPTX、PDF 或静态图片的风格与版式，按新资料制作演示文稿，保持新旧内容分离**。你也可以从参考资料提炼可复用的品牌 / 风格 / 版式 / 成品模板，保留原有设计把新内容填进已有的 `.pptx`，或为成品文稿追加原生转场、动画和旁白。详见[快速入门](./docs/zh/getting-started.md)。

在这份原生深度之上，这个形态还带来三个承诺：

- **成本透明可控** — 工具免费开源，唯一成本是你自己的 AI 模型用量，不在此之外增加任何订阅费用
- **数据不出本地** — 除与 AI 模型的对话及你主动启用的搜索、生图、语音服务外，全流程在你的电脑上完成
- **不锁定平台** — Agent 由你选，DeepSeek、Kimi、Gemini、GPT、Claude 等主流模型都能用，既支持轻量快模型，也支持长上下文旗舰模型

为什么选它、以及它不适合的场景 → [为什么选 PPT Master](./docs/zh/why-ppt-master.md)；这些承诺背后的长期能力边界 → [项目定位与能力边界](./docs/zh/project-positioning.md)。

> [!IMPORTANT]
> ### 这是一个工具，不是一个许愿池
> **主流模型都能胜任，而且 `v8.x` 让它们发挥得更稳、更省 Token。** Agent 默认逐页手写原生 SVG（`svg_slide.py` 作为可选 Python 辅助），本地 Python 工具链承担中日韩与西文字宽精准测算、数据图/表格/信息图与离线地图生成、原生图表与内嵌 Excel 数据的三方自动对账，并在正式发布前自动先出草稿、渲染检查再落盘。
>
> PPT Master 免费开源，帮你做完繁琐的排版与工程封装；你可以专心核对内容，在 PowerPoint 里逐个调整形状、图表和表格。上方 [DeepSeek-Flash 生成的 10 套示例](https://hugohe3.github.io/ppt-master-examples/?filter=deepseek-flash)附有逐套提示词、任务书和 Qoder 积分记录。升级到 `v8.x` 后上下文更精简、发挥更自由，换上 Kimi K3.1、Gemini、GPT、Claude 等旗舰模型在处理超长文档或高要求汇报时上限更高。以照片为主的演示文稿还可按需结合联网搜图或 AI 生图补足视觉素材。

---

## 关于作者

我是何雨果（Hugo He），投融资领域从业者（注册会计师 · 资产评估师 · 咨询工程师（投资）），工作中经常审阅和修改 PPT。我希望 AI 生成的幻灯片仍然能在 PowerPoint 里继续编辑，而不是被压成一张张图片——所以做了这个。

未来，使用 Python 和 AI agent 的能力会越来越重要，这个项目也想展示：仅凭这两样，你能走多远。零基础上手有一段学习曲线，但走完这段，你就接上了未来——做 PPT 只是个借口，我真正想推广的是 Python 和 agent。

---

## 你可能也感兴趣

### <a href="https://github.com/microsoft/ResearchStudio">ResearchStudio-<img src="https://raw.githubusercontent.com/ai-nuts/Storage/main/ResearchStudio/ResearchStudio-Reel/docs/figures/reel-wordmark.png" alt="Reel" height="16"></a>

> 微软开源项目，我最近也参与其中——从**论文**到**演讲视频**、**海报**与**博客**，自动化科研传播的**最后一公里**。
>
> 📦 **仓库：**[microsoft/ResearchStudio](https://github.com/microsoft/ResearchStudio) · 📄 **论文：**[arXiv:2607.04438](https://arxiv.org/abs/2607.04438)

<table align="center">
<tr>
<td align="center" valign="middle" width="53%">
  <a href="https://aka.ms/ResearchStudio">
    <img src="https://raw.githubusercontent.com/ai-nuts/Storage/main/ResearchStudio/ResearchStudio-Reel/docs/figures/reel_demo.gif" width="100%"
    alt="ResearchStudio-Reel 演示" />
  </a>
</td>
<td align="center" valign="middle" width="47%">
  <a href="https://aka.ms/ResearchStudio">
    <img src="https://raw.githubusercontent.com/ai-nuts/Storage/main/ResearchStudio/ResearchStudio-Reel/docs/examples/latent_diffusion_landscape/poster.png" width="100%" alt="ResearchStudio-Reel 生成的海报" />
  </a>
</td>
</tr>
</table>

<details>
<summary><strong>BibTeX</strong> —— 如果你在研究中使用了 ResearchStudio-Reel</summary>

```bibtex
@article{xiao2026researchstudioreel,
  title   = {ResearchStudio-Reel: Automate the Last Mile of Research from Paper to Poster, Video, and Blog},
  author  = {Lingao Xiao and Yalun Dai and Yangyu Huang and Qihao Zhao and Wenshan Wu and Hugo He and Ruishuo Chen and Jin Jiang and Qianli Ma and Jiahuan Zhang and Xin Zhang and Ying Xin and Yang Ou and Yan Xia and Scarlett Li and Longbo Huang and Zhipeng Zhang and Yang He and Yap Kim Hui and Yan Lu},
  journal = {arXiv preprint arXiv:2607.04438},
  year    = {2026},
  url     = {https://arxiv.org/abs/2607.04438}
}
```

</details>

---

## 快速开始

### 1. 前置条件

**先安装 [Python](https://www.python.org/downloads/) 3.10–3.14。** 第 3 步再安装 Python 依赖和推荐字体。

<details>
<summary><strong>Windows</strong> — 请看专门的<a href="./docs/zh/windows-installation.md">手把手安装指南</a> ⚠️</summary>

Windows 需要一些额外步骤（PATH 设置、执行策略等）。我们为 Windows 用户写了一份**手把手安装指南**：

**📖 [Windows 安装指南](./docs/zh/windows-installation.md)** — 从零到跑通第一份 PPT，10 分钟搞定。

简要流程：从 [python.org](https://www.python.org/downloads/) 下载标准 **64-bit（x64）** 版 Python 3.10–3.14（Windows 11 on ARM 设备也请选 x64 或按上方指南建独立 x64 虚拟环境）→ **安装时勾选 "Add to PATH"** → 完成，依赖安装见第 3 步。
</details>

<details>
<summary><strong>macOS / Linux</strong> — 安装即用</summary>

```bash
# macOS
brew install python

# Ubuntu / Debian
sudo apt install python3 python3-pip
```
</details>

<details>
<summary><strong>边缘场景备用方案</strong> — 99% 的用户用不到</summary>

**Pandoc** — 只在需要转小众格式时才装：`.doc`、`.odt`、`.rtf`、`.tex`、`.rst`、`.org`、`.typ`。`.docx`、`.html`、`.epub`、`.ipynb` 已由 Python 原生处理，不需要 pandoc。

```bash
# macOS
brew install pandoc

# Ubuntu / Debian
sudo apt install pandoc
```
</details>

### 2. 选择一个 Agent

PPT Master 在**任何具备 agent 能力**（可读写文件、执行命令、持续多轮对话）的工具里都能跑。

没用过这类工具也不用担心：它们在本项目里只扮演一个角色——一个能读写文件的 AI 聊天窗口。从下表任选一款装好即可，全程只用它的聊天面板，不需要写任何代码。

> **作者最推荐：[Claude Code](https://claude.ai/code)** ——本项目开发与测试最充分的环境，CLI 与 VS Code / JetBrains 扩展均可。

| 类型 | 代表工具 | 说明 |
|---|---|---|
| **IDE 内置 agent** | • VS Code 架构（含 [VS Code](https://code.visualstudio.com/) 本体及分支与衍生）：[Cursor](https://cursor.sh/)、[Antigravity](https://antigravity.google/)、Trae、Codebuddy IDE、[Windsurf](https://codeium.com/windsurf) 等<br>• 其他架构：[Zed](https://zed.dev/) 等 | 编辑器原生集成 agent |
| **IDE 插件 / 扩展** | [Claude Code](https://claude.ai/code)（VS Code / JetBrains 扩展）、[GitHub Copilot](https://github.com/features/copilot)、[Cline](https://cline.bot/)、通义灵码 等 | 装在 VS Code / JetBrains 等宿主里使用 |
| **CLI agent** | [Claude Code](https://claude.ai/code) CLI、[Codex CLI](https://github.com/openai/codex)、Gemini CLI 等 | 终端里运行，适合脚本化 / 远程 / 服务器场景 |

> **模型选择** — 主流模型都能用。看重性价比，可以试试 **Qoder CLI 上的 DeepSeek-Flash**。处理长文档，推荐 **[Kimi K3.1](https://www.kimi.com/code/?aff=ppt-master)**、Gemini、GPT 或 Claude。本项目赞助商 Kimi Code 支持按量调用。需要 AI 生图时，可选 OpenAI 的 `gpt-image-2.6-sunburst`、Google 的 `gemini-nano-banana-3`，或通过阿里云百炼（DashScope）使用 Qwen Image。

**🔑 想用 Gemini / GPT / Claude 但还没有渠道？** 本项目赞助商 **[PackyCode](https://www.packyapi.ai/register?aff=ppt-master)**、**[APIKEY.FAN](https://apikey.fan/register?aff=PPT-MASTER)** 与 **[RunAPI](https://runapi.site/register?aff=WMLJ)** 均支持按量调用 Gemini、GPT、Claude 等主流模型，无需订阅、支持国内支付，并为本项目用户提供专属优惠（详情见页首）。

**🔀 手上有多个渠道？** 拿到多家的 API Key 后，[cc-switch](https://github.com/farion1231/cc-switch)（跨平台桌面应用）可以一键切换 Claude Code、Codex、Gemini CLI 等工具的 API 供应商，免去手动改配置。

不想折腾环境或连不上？服务合作伙伴 [暴喵 AI 管家](https://www.deskbuff.cn/?channel=9190) 支持一键装好主流 Agent、环境与 PPT Master Skill，输码 【PPTM】 领免费福利（详见页首赞助区）。

### 3. 配置项目

**方式 A — Git clone**（推荐；需先安装 [Git](https://git-scm.com/downloads)）：首选这种方式，因为 clone 可以随时拉取最新版本。

```bash
# GitHub
git clone https://github.com/hugohe3/ppt-master.git
# AtomGit（中国大陆地区网速更快）
git clone https://atomgit.com/hugohe3/ppt-master.git
cd ppt-master
```

在仓库根目录安装依赖和推荐字体（Windows 下若 `python3` 不可用，请改用 `python`）。

```bash
pip install -r requirements.txt
python3 skills/ppt-master/scripts/font_assets.py install
```

**为什么推荐安装字体？** 第二条命令会把 18 个精选 OFL-1.1 开源字体家族（23 个 TTF 文件，含 3 款真斜体）装到当前用户的字体目录，无需管理员权限。安装后，本机的 SVG 查看器、实时预览和办公软件可共用相同的字体文件，减少字体替换。改稿时也能输入字体支持但嵌入子集未包含的新字。即使跳过安装，导出 PPTX 时仍会为文稿用到且可获取的精选字体自动嵌入轻量 EOT v2.1 子集。运行 `python3 skills/ppt-master/scripts/font_assets.py uninstall` 可卸载本工具安装后未改动的字体，保留缓存。

**方式 B — 下载 ZIP**（无需安装 Git，适合快速体验）：
[GitHub](https://github.com/hugohe3/ppt-master) → **Code → Download ZIP** · [AtomGit](https://atomgit.com/hugohe3/ppt-master) → **克隆/下载 → 下载ZIP**（中国大陆地区访问 GitHub 下载不便时用这个，网速更快）。解压后在仓库根目录运行上面两条安装命令。ZIP 没有 Git 历史，不能自动 `git pull`（更新见下）。

如果完整仓库下载失败、或嫌体积太大，可以改到 [Releases](https://github.com/hugohe3/ppt-master/releases) 页面下载纯技能包 `ppt-master-skill-*.zip`（约 23 MB，仅含完整技能文件）。若要手动装入 Agent 的 `skills/` 目录，请复制解压后内层的 `ppt-master/skills/ppt-master/` 文件夹（不要放最外层解压目录），详见[快速入门](./docs/zh/getting-started.md#手动单目录-skill-安装)。

#### 日常更新

**Git clone 安装：**

```bash
python3 skills/ppt-master/scripts/update_repo.py
```

脚本会拉取最新版；如果 `requirements.txt` 有变化，会自动同步 Python 依赖。

**下载 ZIP 安装：**

ZIP 目录没有 Git 历史，不能自动 `git pull`。更新时请重新下载最新版 ZIP，解压到新目录，然后把旧目录里的 `.env`、`projects/` 和 `skills/ppt-master/templates/local/`（如存在）复制到新目录中的相同位置，再执行：

```bash
pip install -r requirements.txt
python3 skills/ppt-master/scripts/font_assets.py install
```

> **方式 C — Skill marketplace**：仓库已添加 `.claude-plugin/marketplace.json` 元数据，可通过 [Claude Code plugin marketplace](https://code.claude.com/docs/en/plugin-marketplaces) 生态一行安装：
>
> ```bash
> # 跨 agent CLI（Claude Code、Cursor、Codex 等）
> npx skills add hugohe3/ppt-master
>
> # 或在 Claude Code 内
> /plugin marketplace add hugohe3/ppt-master
> /plugin install ppt-master@ppt-master
> ```
>
> 两种方式都只下载技能文件。请在包含 `SKILL.md` 的目录（插件内为 `skills/ppt-master/`）依次运行 `python3 -m pip install -r requirements.txt` 和 `python3 scripts/font_assets.py install`。

### 4. 开始创作

**先在 Agent 里打开项目文件夹：** 目标是让 AI 工作在上一步解压 / 克隆出来的 `ppt-master` 目录里——IDE 类工具通过菜单 **文件 → 打开文件夹**（File → Open Folder）打开它，AI 聊天面板通常在侧边栏；CLI 类工具先 `cd ppt-master` 再启动。之后的一切都在聊天里完成。

**提供原始材料（推荐）：** 将 PDF、DOCX、图片等文件放入 `projects/` 目录下，在 AI 聊天面板中告诉它使用哪些文件。获取路径的最快方式：在文件管理器或 IDE 侧边栏中右键文件 → **复制路径**（Copy Path / Copy Relative Path），直接粘贴进聊天框。

```
你：请用 projects/q3-report/sources/report.pdf 这份文件生成一份 PPT
```

**直接输入内容：** 也可以把文字内容直接粘贴进聊天窗口，AI 会根据这些内容生成 PPT。

```
你：请根据以下内容制作成 PPT：[粘贴你的文字内容...]
```

**默认使用[快速模式](./docs/zh/getting-started.md#快速模式)一步直出。** AI 遵循你明确提出的要求，自主决定其余设计细节，一次完成资料分析、页面创作、验证和 PPTX 导出。

**需要前置确认约束或审大纲时，AI 会进入[常规模式](./docs/zh/getting-started.md#常规模式)。** 你可以要求先确认限制条件、指定参考规范文档，或在创作前先审阅大纲。

```
你：用 projects/q3-report/sources/report.pdf 做一份 5 页 PPT，先确认我的限制要求并给我看大纲，确认后再制作。
```

> **输出说明**　可直接编辑的原生 DrawingML 成品保存在 `exports/<name>_<timestamp>.pptx`。常规模式还会单独生成 `svg_final/` 页面预览。图表和表格默认导出为可逐形状编辑的对象。加 `--native-charts-and-tables` 可得到带数据源、支持**编辑数据**的 PowerPoint 原生图表和表格，文件名后缀为 `_native_charts_tables.pptx`（交付校验会自动对账源数据、OOXML 缓存与嵌入工作簿）。公式编译为 PowerPoint 2010+ 可编辑的 OMML。备份、备注、动画、旁白与兼容性详见[常见问题](./docs/zh/faq.md)。

> **字体与跨设备使用（v8.6.0 起）**　PPT Master 可按内容从精选 OFL 开源字库中自由选用字体。导出时，默认将可获取的字体按文稿已用字符做成子集，自动嵌入 PPTX。推荐用 Microsoft PowerPoint 放映，其他办公软件和在线预览可能替换字体。跨电脑大量改稿时，建议在编辑电脑上安装对应字体，或导出时指定 `--font-embed editable` 或 `--font-embed full`。详见[字体兼容 FAQ](./docs/zh/faq.md#q-字体跨设备使用时要注意什么)。

> **已有喜欢的设计？** 提供 PPTX、PDF 或静态图片，说「只参考它的风格和版式，内容用我的 Excel 表格」。要保留已有 PPT 的原生设计，说「把新内容填进这份 PPTX」（逐字节保留未改页面）。要长期复用，说「做成可复用模板」。详见[常见问题](./docs/zh/faq.md)。

> **遇到问题？** AI 迷失上下文时，让它先读 `skills/ppt-master/SKILL.md`；其他问题查看 **[常见问题](./docs/zh/faq.md)** — 涵盖模型选择、排版问题、导出异常等，基于真实用户反馈持续更新。

### 5. 图片获取（可选）

非用户自带图片支持 **AI 生图** 与 **网络搜图** 两条路径，可在同一份 deck 里按题材混用：

- **AI 生图（默认 `auto`）**：优先调用已配置的供应商 API（`.env` 中配置 `IMAGE_BACKEND` 与对应 `*_API_KEY`，`gemini` 后端同时支持 Google Cloud Vertex AI 的 ADC / Express Mode，OpenAI 默认 `gpt-image-2.6-sunburst`）；未配置 API 或调用失败时，自动回落到 Agent 宿主原生生图工具（零额外 Key），也可显式指定 `api` / `host-native` / `manual`。运行 `python3 skills/ppt-master/scripts/image_gen.py --list-backends` 查看全部后端。
- **网络搜图（按题材分流）**：泛化商业图、纹理与氛围场景走 `image_search.py --batch`（零配置可用 Openverse / Wikimedia，配免费 `PEXELS_API_KEY` / `PIXABAY_API_KEY` 质量更稳）；**具名真实人物、地标建筑、特定艺术品与真实产品**优先通过宿主网页搜索定位可核验的官方/媒体高清图，**严禁用 AI 伪造真实人物或真实产品照**。许可与必要署名由流水线自动处理。

API Key 统一放在 `.env`（clone 用 `cp .env.example .env`；skill marketplace 建议放在 `~/.ppt-master/.env`，加载优先级：进程环境变量 → 当前工作目录 → skill 目录 → clone 根目录 → `~/.ppt-master/.env`）。完整说明见 [常见问题](./docs/zh/faq.md)、[`image-generator.md`](./skills/ppt-master/references/image-generator.md) 与 [`image-searcher.md`](./skills/ppt-master/references/image-searcher.md)。

---

## 文档导航

| | 文档 | 说明 |
|---|------|------|
| 📘 | [快速入门](./docs/zh/getting-started.md) | 三步做出第一份 deck，外加模板、实时预览、动画、旁白、声音复刻的用法（**新用户从这里开始**） |
| 🆚 | [为什么选 PPT Master](./docs/zh/why-ppt-master.md) | 为什么选它、以及它不适合的场景 |
| 🧭 | [项目定位与能力边界](./docs/zh/project-positioning.md) | 长期定位、产品承诺与能力边界 |
| 🪟 | [Windows 安装指南](./docs/zh/windows-installation.md) | Windows 用户手把手安装教程 |
| 📖 | [SKILL.md](./skills/ppt-master/SKILL.md) | 核心流程与规则 |
| 📐 | [画布格式](./skills/ppt-master/references/canvas-formats.md) | PPT 16:9、小红书、朋友圈等 10+ 种格式 |
| 🛠️ | [脚本与工具](./skills/ppt-master/scripts/README.md) | 所有脚本和命令 |
| 💼 | [示例](https://hugohe3.github.io/ppt-master-examples/) | 所有示例项目 |
| 🏗️ | [技术路线](./docs/zh/technical-design.md) | 架构、设计哲学、为什么选 SVG |
| ❓ | [常见问题](./docs/zh/faq.md) | 模型选择、费用、排版问题排查、自定义模板 |

<sub>完整文档索引 → [`docs/zh/`](./docs/zh/README.md)</sub>

---

## 贡献

详见 [CONTRIBUTING.md](./CONTRIBUTING.md)（英文）。

## 开源协议

[MIT](LICENSE)

## 致谢

[SVG Repo](https://www.svgrepo.com/) · [Tabler Icons](https://github.com/tabler/tabler-icons) · [Simple Icons](https://github.com/simple-icons/simple-icons) · [Phosphor Icons](https://github.com/phosphor-icons/core) · [Robin Williams](https://en.wikipedia.org/wiki/Robin_Williams_(author))（CRAP 设计原则）

固定版本、许可证、署名、兼容层与商标边界详见[第三方图标说明](./skills/ppt-master/templates/icons/THIRD_PARTY_NOTICES.md)。

可选依赖 [PyMuPDF](https://pymupdf.readthedocs.io/)（AGPL-3.0）用于 `pdf_to_md.py`、`pptx_delivery_check.py --pdf`、缺少 `pdftoppm` 时的 PDF 预览渲染，以及 `inspect-reference` 的完整 PDF 分析。未安装时，PDF 视觉参考可通过 Poppler 降级为位图分析。若要连同 PyMuPDF 一起再分发，请先阅读 [conversion.md](./skills/ppt-master/scripts/docs/conversion.md) 中的说明。

## 相关工具

[cc-switch](https://github.com/farion1231/cc-switch) —— 一键切换 Claude Code / Codex / Gemini CLI 等工具的 API 供应商。

## 联系与合作

欢迎合作交流、将 PPT Master 集成到你的工作流，或者单纯提问：

- 💬 **提问与分享** — [GitHub Discussions](https://github.com/hugohe3/ppt-master/discussions)
- 🐛 **Bug 反馈与功能建议** — [GitHub Issues](https://github.com/hugohe3/ppt-master/issues)

---

## Star History

<a href="https://star-history.com/#hugohe3/ppt-master&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=hugohe3/ppt-master&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=hugohe3/ppt-master&type=Date" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=hugohe3/ppt-master&type=Date" />
 </picture>
</a>

---

## 赞助与支持

PPT Master 目前主要由我开发维护。每个新模板、Bug 修复、文档更新都需要持续的资源投入，目前由以下赞助方和个人支持者共同分担。

**企业赞助方**

<a href="https://www.kimi.com/code/?aff=ppt-master"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/sponsors/kimi-dark.svg"><img src="docs/assets/sponsors/kimi-light.svg" alt="Kimi" height="40" /></picture></a>
&nbsp;
<a href="https://www.packyapi.ai/register?aff=ppt-master"><img src="docs/assets/sponsors/packycode.png" alt="PackyCode" height="40" /></a>
&nbsp;
<a href="https://apikey.fan/register?aff=PPT-MASTER"><img src="docs/assets/sponsors/apikey-fan.png" alt="APIKEY.FAN" height="40" /></a>
&nbsp;
<a href="https://runapi.site/register?aff=WMLJ"><img src="docs/assets/sponsors/runapi.png" alt="RunAPI" height="40" /></a>
&nbsp;
<a href="https://www.deskbuff.cn/?channel=9190"><img src="docs/assets/sponsors/baomiao.png" alt="暴喵 AI 管家" height="40" /></a>
&nbsp;
<a href="https://m.do.co/c/547f129aabe1"><img src="https://opensource.nyc3.cdn.digitaloceanspaces.com/attribution/assets/PoweredByDO/DO_Powered_by_Badge_blue.svg" alt="Powered by DigitalOcean" height="40" /></a>

**[想出现在这里？→](SPONSORING_CN.md)** —— 展示位置、受众数据与价格。

**个人赞助**

如果 PPT Master 帮到了你，任何金额的个人赞助都能帮助项目持续更新、保持免费开源。

<a href="https://paypal.me/hugohe3"><img src="https://img.shields.io/badge/PayPal-赞助-00457C?style=for-the-badge&logo=paypal&logoColor=white" alt="通过 PayPal 赞助" /></a>

<img src="docs/assets/alipay-qr.jpg" alt="支付宝收款码" width="220" />

---

Made with ❤️ by [何雨果 Hugo He](https://www.hehugo.com/) — 如果这个项目对你有帮助，请给一个 ⭐，也欢迎[赞助支持](#赞助与支持)。

<sub>官方发布渠道：<a href="https://github.com/hugohe3/ppt-master">GitHub</a>（主仓库）· <a href="https://atomgit.com/hugohe3/ppt-master">AtomGit</a>（镜像）。其他平台转发版本均为非官方版本。MIT 协议，使用需保留署名。</sub>

[⬆ 回到顶部](#ppt-master--ai-生成原生-powerpoint支持任意文档输入)
