# Canvas Format Specification

> Root `viewBox` contract: [`shared-standards-core.md`](./shared-standards-core.md) §3. Aliases & margins: `config.py` / `project_utils.py`.

## Registered Formats

Each ID uses `viewBox="0 0 W H"`:
- **Slides**: `ppt169` 1280x720 (widescreen); `ppt43` 1024x768 (classic/academic); `ppt1610` 1280x800 (Mac/venue).
- **Social**: `ig_portrait` 1080x1350 (IG feed/carousel, LinkedIn/FB); `xiaohongshu` 1242x1660 (RED, IG 3:4); `moments` 1080x1080 (Moments/IG/LinkedIn 1:1); `story` 1080x1920 (IG Story/Reels, TikTok, Shorts, Douyin); `pinterest` 1000x1500 (Pin, 2:3 poster).
- **Covers**: `wechat` 900x383 (WeChat article); `og_card` 1200x630 (OG/X/LinkedIn/FB link); `fb_cover` 820x312 (FB cover); `banner` 1920x1080 (web/YouTube); `youtube_banner` 2560x1440 (YouTube art); `social_header` 1500x500 (X/Weibo/email); `linkedin_banner` 1584x396 (LinkedIn cover).
- **Print & E-Commerce**: `a4` 1240x1754 (A4 portrait); `a4_landscape` 1754x1240 (brochure/guide); `letter` 1275x1650 (US Letter); `letter_landscape` 1650x1275 (US Letter wide); `invitation` 1050x1470 (5x7 card/menu); `business_card` 1050x600 (card/badge); `ecommerce_detail` 750x1500 (detail slice/DL rack).
- **Displays & Signage**: `cinema219` 1680x720 (21:9); `ultrawide` 2560x720 (32:9 stage/LED); `rollup` 800x2000 (standee/Canva infographic).

Custom canvases use positive integer `0 0 W H` in PowerPoint's `96–5376` px range (fractional only for imported PPTX). All slides/Layouts in one export share one exact canvas.

## Platform Keep-clear & Adaptation

Keep critical copy/CTAs inside safe areas (art/backgrounds may bleed):
- `story`: `y=120..1740` (`y=270..1248` cross-platform short-video/ad UI), `80 px` sides, stack vertically.
- `wechat`: headline & subject inside center `383x383` share crop (`x=259..641`); ambient wings.
- `moments` / `ig_portrait` / `xiaohongshu`: clear bottom `110–140 px` UI; keep `moments` core in `x=160..920` (IG 3:4 grid).
- `fb_cover` / `youtube_banner`: center safe zones `x=90..730` and `x=507..2053, y=509..931`.
- `social_header` / `linkedin_banner`: leave lower-left clear for avatar overlay.
- Print/cards (`a4*`, `letter*`, `invitation`, `business_card`): trim/binding margins (`>=75 px` sheets, `>=45 px` cards).
- `rollup`: key copy at eye level (`y=400..800`); bottom `200 px` (`y=1800..2000`) clear for reel.
- `cinema219` / `ultrawide`: multi-zone panels; never span one text line full width.
- **Cross-format adaptation**: keep brand DNA while restructuring layout, crop, and density — never stretch or mechanically crop a source slide.

## Typography Scale Start

**Hard rule — normative owner**: owns initial body-size anchor and advisory band (unitless SVG px) for every canvas; Confirm UI mirrors this logic.

- `ppt169` / `ppt43` / `ppt1610`: `text` **18** (16–20), `balanced` **20** (18–22), `presentation` **26** (24–28).
- Other canvases: `short = min(W, H); long = max(W, H); span = min(long, 3 * short)`; `low = round(span * 0.025); start = round(span * 0.029); high = round(span * 0.033)`. Stack columns when narrow lines break phrases; reflow overflow before changing a recurring role.
