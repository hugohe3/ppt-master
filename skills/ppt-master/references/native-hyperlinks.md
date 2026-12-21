# Native Hyperlink Specification

Authoring contract for PowerPoint-native click hyperlinks on complete objects and inline text runs.

## 1. Trigger and Ownership

**Trigger**: a user instruction, source fact, or page plan requires an external destination or a jump to another slide in the same deck.

| Layer | Ownership |
|---|---|
| Advanced Mode Strategist (`planned`) | Record each linked text/object and its exact target on the §IX page block's `Hyperlinks` line — same-deck jumps as `#slide-N`, external destinations as the full URI; never invent or normalize an unknown destination |
| Advanced Mode Executor | Resolve links from source evidence when §IX is absent. Choose the whole-object or inline carrier and author the canonical SVG anchor |
| Active Standard Mode context | Both responsibilities directly |
| SVG-to-PPTX exporter | Validate the target, create the native relationship, and attach the click action |

**Hard rule — page content only**: hyperlinks are not a confirmation field, resource, manifest, or `spec_lock.md` entry. Missing or ambiguous targets return upstream; never substitute a search result or guessed URL.

---

## 2. Canonical SVG

| Intent | Canonical form |
|---|---|
| Whole object, image, button, or group | `<a href="https://example.com"><g>...</g></a>` |
| Inline text | `<text>Read <a href="https://example.com"><tspan>the guide</tspan></a>.</text>` |
| Same-deck jump | `href="#slide-3"` using the 1-based final slide roster |

**Link appearance**: PowerPoint applies the theme `hlink` color to inline links regardless of run fill and underlines them unless suppressed. Export suppresses unrequested underlines. On dark surfaces or when exact color or no underline matters, wrap the whole `<text>` or `<g>` in `<a href="...">`.

**Hard rule — one target syntax**: author SVG 2 `href` — exact `#slide-N` inside the final roster for same-deck jumps, or an absolute URI with an explicit scheme and percent-encoded spaces for external destinations (never filesystem paths including Windows drive paths, relative paths, arbitrary fragments, or `data:` / `file:` / `javascript:` / `vbscript:`).

**Hard rule — inline run**: visible text sits in one or more `<tspan>` children inside the anchor; the anchor and its descendants own no `x`, `y`, `dx`, or `dy` — line positioning belongs to the enclosing line `<tspan>` — in a multi-line paragraph the first line is no exception: its anchor also sits inside a line `<tspan>`, never in direct `<text>` content. A linked inline formula is one leaf formula `<tspan>` inside the anchor and keeps its native math contract.

**Hard rule — whole-object hit area**: wrap at least one visible SVG element; no direct text or bare `<tspan>` in a shape anchor. A multi-object anchor links each exported leaf object; include an explicit background shape when gaps inside a button or card must also be clickable. A bare anchor around one top-level `<g id>` is transparent: that group remains the page's top-level unit and animation anchor. Ordinary animation may target an outer top-level `<g>`, but a hyperlink-bearing group cannot also be an interactive `trigger_shape` — one click has one owner.

**Forbidden**: nested `<a>`; an anchor inside `defs`, metadata, geometry-detail, or a native-replacement subtree (a complete block formula or Chart/Table marker may be wrapped as one whole object, but its preview may not contain another anchor); authored `data-pptx-shape-hyperlink` (importer-only).

---

## 3. Round-Trip Preservation & Exclusions

**Hard rule — Edit Native PPTX preservation**: unchanged round-trip pages keep their hyperlink XML and relationships byte-for-byte; external links are preserved. With a `page_plan.json`, a same-deck jump retargets only when its source target maps unambiguously to one output page (omitted or repeated targets fail closed). Wrapping an object that a source animation targets in an anchor keeps both; only a `trigger_shape` conflicts.

**Forbidden — unsupported action settings**: mouse-over links, custom shows, first/last/next/previous navigation, program or macro execution, OLE or file actions, and arbitrary `ppaction://` or relationship injection. An `actionButton*` preset stays visual geometry until wrapped in a supported anchor.

Ensure each page's anchors match its planned destinations (Advanced Mode: §IX `Hyperlinks` when planned, otherwise source evidence; Standard Mode: active context; Edit Native: final output roster).
