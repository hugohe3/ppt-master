---
deck_id: grant_defense
kind: deck
category: scenario
summary: Research grant defenses with dense scientific figures, matched comparisons and measurable targets for expert review.
keywords: [基金答辩, 项目申请, 科学问题, 技术路线, 验收指标]
primary_color: "#00578D"
canvas_format: ppt169
canvas_width: 1280
canvas_height: 720
canvas_viewbox: "0 0 1280 720"
source_canvas_width: 1280
source_canvas_height: 720
source_viewbox: "0 0 1280 720"
replication_mode: standard
native_structure_mode: structured
page_count: 5
placeholders:
  01_cover: ["{{SECTION_NAME}}", "{{ORGANIZATION}}", "{{TITLE}}", "{{SUBTITLE}}", "{{AUTHOR}}", "{{DATE}}", "{{KEY_MESSAGE}}", "{{SOURCE}}"]
  02_content: ["{{CHAPTER_NUM}}", "{{PAGE_TITLE}}", "{{SECTION_NAME}}", "{{KEY_MESSAGE}}", "{{CLOSING_MESSAGE}}", "{{SOURCE}}", "{{PAGE_NUM}}"]
  02a_content_evidence: ["{{CHAPTER_NUM}}", "{{PAGE_TITLE}}", "{{SECTION_NAME}}", "{{KEY_MESSAGE}}", "{{CLOSING_MESSAGE}}", "{{SOURCE}}", "{{PAGE_NUM}}"]
  02b_content_mechanism: ["{{CHAPTER_NUM}}", "{{PAGE_TITLE}}", "{{SECTION_NAME}}", "{{KEY_MESSAGE}}", "{{CLOSING_MESSAGE}}", "{{SOURCE}}", "{{PAGE_NUM}}"]
  03_ending: ["{{CHAPTER_NUM}}", "{{PAGE_TITLE}}", "{{SECTION_NAME}}", "{{KEY_MESSAGE}}", "{{CLOSING_MESSAGE}}", "{{SOURCE}}", "{{CONTACT_INFO}}", "{{PAGE_NUM}}"]
---

# 基金答辩 — Design Specification

## I. Template Overview

In a research grant defense, a specialist panel weighs the scientific question, the evidence for a hypothesis and the tests the applicant proposes. During projection, the presenter can point to a finding and the figure that supports it. During later review, the panel can check the conditions, units and attribution on the same page.

Typical material includes the research gap, alternative explanations, preliminary work, experimental design, novelty, feasibility, milestones and risks. The evidence determines the sequence and which topics belong together. Distinguish published findings, the applicant's own observations and proposed tests. Identify a proposed threshold as a target.

## II. Color Scheme

| Role | Color | Application |
| --- | --- | --- |
| Primary | #00578D | Chapter flag, title, evidence headings, key figures and conclusion band |
| Paper | #FFFFFF | Background, reversed headings and number discs |
| Text | #152536 | Claim and explanation |
| Emphasis | #B5121B | Decisive contrast, focal heading or unresolved condition |
| Supporting text | #405F76 | Captions, contact and sources |
| Rule | #A6BDCD | Hairlines and figure divisions |
| Accent | #88B6CF | Flag edge and secondary chevron |
| Claim field | #F7FBFF | Bordered statement below the heading |
| Annotation | #EAF4FC | Reading guides beside the evidence |
| Teal | #007A92 | Second condition or mechanism |
| Teal tint | #DDF3F2 | Comparison annotation or diagram surface |
| Deep blue | #003C6C | Shaded face in a sectional view |
| Pale blue | #CDE5F4 | Cross sections and comparison surfaces |
| Amber | #D49422 | Input in a mechanism diagram |

## III. Typography

The frame uses Microsoft YaHei for Chinese and Arial for Latin text. Keep the bold blue title on one line clear of the right label. Illustrated pages typically pair 22–24 px section heads with 20–22 px explanations, 17–19 px figure labels and a 15 px source. Preserve scientific units, superscripts, axis labels, legends and scale bars.

## IV. Signature Design Elements

The single master `grant` (“基金答辩”) carries white paper, the upper rule and the lower blue band. The three layouts own only the perimeter. The open center holds editable slide objects. It has no inherited grid, body placeholder, picture frame or chart. Center the cover title pair, the short chapter number and the message in the blue band. Right-align the context label, date, contact and folio.

### Continuous numbering and argument

Carry the same section numbering through the last substantive page. The left blue flag follows the project's sequence, such as “01”, “02” or “2.1”, “2.2”. The upper-right label gives the context, such as “文献依据”, “前期研究”, “拟开展研究” or “预期成果”. A change of context keeps the number in place. The lower-right folio tracks the actual slide independently.

Use the bordered lead for a precise claim or test, with a short red phrase marking the decisive condition. The blue band states what follows from the evidence or what finding would change the plan. The line below identifies the publication, figure or data source. Leave unavailable attribution and personal details blank.

### Organizing dense scientific evidence

Keep related evidence in view together. For a research finding, show what changed, its matched control and how the change was measured. Place the observation beside the figure and its quantitative readout beside the comparison. Use a source photograph, a magnified detail and a result plot together when they answer distinct questions. Preserve axes, scale bars, units and panel references. Give space to the evidence by shortening repeated explanations.

| Evidence available | Arrangement in the open field |
| --- | --- |
| Structure, comparison and measured response | `02a_content_evidence.svg` pairs one tall annotated specimen with two stacked checks. Use a red numbered heading for the focal view and blue numbered headings for the checks. Give each its own short finding, test condition or value. |
| A mechanism with interacting variables | `02b_content_mechanism.svg` puts the question at the center. Connect its parts to matched observations on either side. Use small source figures, common scales and a concise reading under each side. |
| Proposed experiments or milestones | Pair the source observation with the control, readout and decision it motivates. A compact comparison table can put conditions, expected results and fallback actions on the same row. |
| One wide experiment or other material | `02_content.svg` leaves the entire field open. Annotate relevant regions and show the supporting conditions where the panel can read them. |

All three content prototypes use the same seven perimeter fields and the same PowerPoint layout. The numbered panels, ring, diagrams and captions in the two studies are removable slide objects. Rebuild them from the current project's evidence. Their specimen, signals and curves illustrate composition only. Adapt the arrangement to the available evidence and keep figure labels legible.

### Measurable goals on a projection screen

For quantitative acceptance criteria, give the key value, comparison sign and unit one prominent line in bold primary blue, typically 44–56 px. Place the metric name beside it and the test condition, comparison group or pass rule directly below. Align comparable values on a common baseline or stack them alongside the test setup. Keep them editable on the slide. Use only thresholds supported by the proposal. Qualitative milestones can pair a deliverable with its verification method.

## V. Page Roster

All layouts share the `grant` master. Coordinates below are x, y, width and height in px. Each perimeter field is one line. The content and closing layouts share the same header, lead, open field and conclusion band.

| SVG | Layout key and PowerPoint name | Fields and capacity |
| --- | --- | --- |
| `01_cover.svg` | `opening` · “申请封面” | Session and institution in the header. A 52 px title at (58, 90, 1164, 78) fits about 21 CJK characters, followed by a 28 px subtitle. Open field (48, 248, 1184, 290) for the research object or overview plate. Presenter and date sit above the question band and figure credit. |
| `02_content.svg` | `evidence` · “自由正文” | A 36 px number, 39 px title at (146, 11, 914, 59) and 21 px context label. A 24 px lead above the open field (42, 163, 1196, 451). A 24 px conclusion, source and folio follow. Typical capacities are 22 CJK characters for the title, 43 for the lead and 45 for the conclusion. |
| `02a_content_evidence.svg` | `evidence` · “自由正文” | Same perimeter and capacities. A 482 px wide annotated structure with two short notes faces two 696 px wide panels for paired conditions and a response diagram. |
| `02b_content_mechanism.svg` | `evidence` · “自由正文” | Same perimeter and capacities. A 428 px ring surrounds a two-line question. Each 350 px side field pairs observations with a short interpretation. |
| `03_ending.svg` | `closing` · “总结与展望” | Same number, title, context and lead positions and capacities as `evidence`. Open field (42, 163, 1196, 451) for decisive findings, verification criteria or milestones. The band carries the closing inference. The footer separates the 718 px source from a 360 px contact and the folio. |

## VII. Placeholder Overrides

`{{SECTION_NAME}}` identifies the occasion on the cover and the right-hand context on numbered pages. `{{CHAPTER_NUM}}` carries the section number through the closing page. `{{PAGE_NUM}}` carries the slide number. `{{KEY_MESSAGE}}` holds the question on the cover or the lead on numbered pages. `{{CLOSING_MESSAGE}}` holds the interpretation. On the closing page, `{{CONTACT_INFO}}` and `{{SOURCE}}` have independent fields.
