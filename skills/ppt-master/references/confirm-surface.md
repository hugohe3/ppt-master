# Confirmation Surface and Payloads

Surface selection, UI→chat handoff/switch, and exact payload shapes for Strategist's two-stage confirmation. Server lifecycle, ports, selection sidecars, and progression guards live in [`confirm_ui.md`](../scripts/docs/confirm_ui.md); launch/wait/shutdown commands live in [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4.

## 1. Surface Decision

**Mandatory — before any UI command**: resolve the latest explicit surface instruction for this run (sticky: once confirmation runs in chat or switches to chat, keep chat for the rest of the run):

| Latest explicit instruction | Branch |
|---|---|
| User explicitly delegates confirmation | Make the Stage-1 contract + template decision, install selection, author all three Stage-2 intents and record the chosen one with reason, then present one complete summary. Do not launch the page or fabricate UI receipts. |
| User asks/agrees to confirm in chat or declines the page | Run both stages in chat (Stage 1 includes free-design vs templates). Never launch the page or `--wait-only`. |
| No explicit instruction | Use the browser confirmation page. |

- **Chat/delegated Stage-1 listing**: draft the communication recommendation before reading indexes ([`routing.md`](../workflows/routing.md) §7), then present it with `free_design` vs `templates` (ordinary requests default to `free_design`; explicit template intent or any supplied root defaults to `templates`, preselecting only a sole supplied root).
- **Always-on Stage-1 chat handoff (UI branch)**: after writing `recommendations.stage1.json` (with `template_options`) and starting the daemon, immediately post the live URL + a compact localized summary of Stage-1 recommendations and template mode (blank prose as "not specified") + one note that the user may confirm/revise in chat if the page did not open; only then run `--wait-only --wait-stage stage1`. Silence confirms nothing.
- **In-run UI → chat switch (or launch failure/timeout)**: interrupt any active wait, run `server.py <project_path> --shutdown`, re-check persisted receipts once (`result.json` + matching `template_selection.json` for Stage 1; `result.json` for Stage 2; unsubmitted drafts do not count), then finish remaining stages in chat without relaunching.

## 2. `recommendations.stage1.json`

Write before reading any template spec or prototype (`generate-pptx.md` Step 4). All seven prose values may be blank; `primary_language` is canonical BCP-47 (rejects `und` and bare `zh`); `lang` is UI language only; embed `template_options` (`generate-pptx.md` Step 3); never add a `primary_job` field.

```json
{
  "stage": "stage1",
  "lang": "zh",
  "primary_language": "zh-CN",
  "recommend": { "canvas": "ppt169" },
  "audience": { "value": "公司管理层，包括财务与产品负责人" },
  "communication_intent": { "value": "先汇报进展并暴露交付风险，再推动管理层决定下一阶段投入" },
  "audience_outcome": { "value": "管理层能比较三个选项、接受风险判断，并选定一条获得预算的路径" },
  "core_message": { "value": "现在为方案 B 增加投入，能以可接受的成本守住发布时间" },
  "delivery_context": { "value": "主要为有主讲的 20 分钟管理层现场评审；次要为会后独立阅读的审批材料" },
  "artifact_afterlife": { "value": "作为审批记录、项目交接依据和季度审计材料" },
  "content_divergence": { "value": "" },
  "template_options": {
    "schema_version": 1,
    "phase": "template",
    "lang": "zh",
    "default_mode": "free_design",
    "explicit_workspace_roots": []
  }
}
```

## 3. `recommendations.stage2.json`

Write only after Stage 1 and verified installation (or `free_design`); copy `selection_sha256` from the server-written selection without editing Stage 1. Required: `recommend.generation_mode`, boolean `refine_spec.value`, `outline_mode.value` (`unrestricted` recommended default for ordinary continuous runs, or `planned`; lock `outline_mode: { "value": "planned", "locked": true }` for `structured`/`mirror` templates, Beautify 1:1, or pre-SVG video narration), `design_spec_depth.value` (`brief` or `complete`; `unrestricted + complete` rejected; `split` or `refine_spec: true` requires `planned + complete`), `image_usage` array (`ai`, `web`, `provided`, `placeholder`; `none` exclusive), and `recommend.image_ai_path` (`auto` / `api` / `host-native` / `manual`) whenever `image_usage` includes `ai`. `design_directions.candidates` holds **three** concrete candidates with unique IDs alongside the built-in **Unrestricted** (`"unrestricted"`) option; set `design_directions.selected` to `"unrestricted"` (recommended default unless user/template fixes a concrete direction) or `0|1|2`. Write candidate text once in the UI language using plain keys; include `typography.*.english` only for non-English decks; add `template_application.value` only in templates mode (never write `template_reuse_scope` or `template_adherence`).

```json
{
  "stage": "stage2",
  "lang": "zh",
  "selection_sha256": "<copied from confirm_ui/template_selection.json>",
  "recommend": {
    "delivery_purpose": "balanced",
    "mode": "custom",
    "visual_style": "custom",
    "image_strategy": "custom",
    "image_usage": ["ai", "provided"],
    "image_ai_path": "auto",
    "generation_mode": "continuous"
  },
  "page_count": { "value": "12-15" },
  "image_notes": { "value": "封面和章节页用 AI 主视觉；产品页优先用户素材。" },
  "proactive_speaker_notes": { "value": true },
  "proactive_custom_animations": { "value": true },
  "proactive_narration_audio": { "value": false },
  "refine_spec": { "value": false },
  "outline_mode": { "value": "unrestricted" },
  "design_spec_depth": { "value": "brief" },
  "template_application": { "value": "选用封面、章节页和数据页原型；跳过示例内容页。品牌标识和页脚保留，正文可按当前材料重组。" },
  "design_directions": {
    "selected": "unrestricted",
    "candidates": [
      {
        "id": "executive-clarity",
        "name": "稳妥专业",
        "note": "以瑞士极简为主，融合柔和圆角与编辑出版风格。",
        "mode": "custom",
        "mode_behavior": "以 pyramid 作为唯一目录基底，为当前风险决策材料定制两次结论闸门；标题保持判断句，每章先给判断，再用证据展开并以可执行结论收束。",
        "visual_style": "custom",
        "visual_style_behavior": "由 swiss-minimal 负责精确栅格和大留白，soft-rounded 负责少量关键容器的轮廓与轻微抬升，editorial 负责细规则、边注与证据层级；标题锐利，正文中性。",
        "icons": "tabler-outline",
        "color": { "name": "冷静专业", "palette": {
          "background": "#FFFFFF", "secondary_bg": "#F4F6F8",
          "primary": "#1A3A6B", "accent": "#E8A317",
          "secondary_accent": "#4A7BB5", "body_text": "#1D2430"
        } },
        "typography": {
          "name": "微软雅黑 + Arial",
          "heading": { "primary": "Microsoft YaHei", "english": "Arial", "css": "sans-serif" },
          "body": { "primary": "Microsoft YaHei", "english": "Arial", "css": "sans-serif" },
          "body_size": 24
        },
        "image_strategy": {
          "name": "编辑式证据图",
          "rendering": "custom",
          "visual": "简化矢量主体配合编辑式注释与局部材质对比",
          "mood": "审慎、可信，像调查报道中的证据插图",
          "behavior": "由 vector-illustration 负责清晰轮廓，minimalist-swiss 负责留白构图，screen-print 负责克制的半调纹理；三者服从同一平面主体和当前演示文稿颜色角色。"
        }
      }
    ]
  }
}
```

## 4. `result.json`

Read once by Generate Step 4 on `stage: final`, `status: confirmed` and retained through `design_spec.md` authoring. Contains Stage-1 prose, `primary_language`, `canvas`, `page_count`, `design_direction_mode` (`"unrestricted"` or `"direction"`), `restricted_fields` / `unrestricted_fields` (under `"unrestricted"`, only explicitly customized visual fields carry values and become restrictions in `design_spec.md`, while omitted fields stay unrestricted), `delivery_purpose`, `image_usage`, `image_notes`, conditional `image_ai_path`, the three flat proactive booleans (legacy omission → `true/true/false`), `generation_mode`, `refine_spec`, `outline_mode` (legacy omission → `planned`), and `design_spec_depth` (legacy omission → `complete`), bound by `stage1_sha256` and `selection_sha256`. Root/kind choices live in `template_selection.json`.
