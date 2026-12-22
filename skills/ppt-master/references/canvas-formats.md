# Canvas Format Specification

> Root `viewBox` grammar and validation live in [`shared-standards-core.md`](./shared-standards-core.md) §4.1.

## Format Quick Reference

| ID | Format | Size | viewBox | Ratio | Typical Use |
|---|---|---|---|---|---|
| `ppt169` | PPT 16:9 | `1280x720` | `0 0 1280 720` | 16:9 | Presentations, meetings, screens |
| `ppt43` | PPT 4:3 | `1024x768` | `0 0 1024 768` | 4:3 | Projectors, academic talks |
| `xiaohongshu` | Xiaohongshu (RED) | `1242x1660` | `0 0 1242 1660` | 3:4 | Vertical social knowledge posts |
| `moments` | WeChat Moments / IG | `1080x1080` | `0 0 1080 1080` | 1:1 | Square posters, showcases |
| `story` | Story / TikTok | `1080x1920` | `0 0 1080 1920` | 9:16 | Vertical stories, short-video covers |
| `wechat` | WeChat Article Header | `900x383` | `0 0 900 383` | 2.35:1 | Article cover headers |
| `banner` | Landscape Banner | `1920x1080` | `0 0 1920 1080` | 16:9 | Web banners, wide displays |
| `a4` | A4 Print | `1240x1754` | `0 0 1240 1754` | 1:√2 | Print posters, handouts |

Custom canvases use positive integer `0 0 W H` within PowerPoint's slide range (`96–5376` SVG px per side; fractional accepted only for imported PowerPoint sizes). All pages and Layout prototypes in one export share one exact numeric canvas (`ppt169` and `banner` differ in coordinates).

## Platform Keep-clear

Reserve keep-clear zones only for real platform obstructions. For `story`, keep meaning-bearing text/CTAs inside `y=120..1740` (mobile overlays occupy top/bottom; backgrounds and images may bleed; 80 px margins, stack regions rather than splitting narrow halves).

## Typography Scale Start

**Hard rule — normative owner**: owns the initial body-size anchor and advisory band (unitless SVG px) for every registered or custom canvas; Confirm UI mirrors this exact logic.

| Canvas | Reading mode | Advisory band | Initial body |
|---|---|---:|---:|
| `ppt169` / `ppt43` | `text` | 18–22 | 20 |
| `ppt169` / `ppt43` | `balanced` | 22–26 | 24 |
| `ppt169` / `ppt43` | `presentation` | 26–32 | 28 |

Non-PPT and custom canvases compute one effective span:
`short = min(W, H); long = max(W, H); span = min(long, 3 * short)`
`low = round(span * 0.025); start = round(span * 0.029); high = round(span * 0.033)`

| Canvas | Span | Advisory band | Initial body |
|---|---:|---:|---:|
| `wechat` | 900 | 23–30 | 26 |
| `moments` | 1080 | 27–36 | 31 |
| `xiaohongshu` | 1660 | 42–55 | 48 |
| `banner` / `story` | 1920 | 48–63 | 56 |
| `a4` | 1754 | 44–58 | 51 |

Note: `story` has half the line width of `banner` at the same span, so portrait copy settles near the low end. Scale 1280-wide spacing/icon guidelines by `W / 1280`, and stack columns once a column holds under ~30 body chars. This table is a starting anchor (not a validation floor); never silently shrink a recurring body role to force overflow to fit.
