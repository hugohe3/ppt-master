# Typography & Curated Font Catalog

On-demand typography specialist for curated OFL-1.1 faces, real-bold facts, and bilingual craft. Delivery-target authority: [`shared-standards-core.md`](./shared-standards-core.md) §4.1; role anchors: [`plan-core.md`](./plan-core.md) §6.2 and [`executor-base.md`](./executor-base.md) §2.

## 1. Delivery Tiers

Pick freely by subject, style, and script — no tier is banned and no family has a quota (`Microsoft YaHei` stays valid wherever clean sans fits).

| Tier | Export behavior | Examples |
|---|---|---|
| `curated-ofl` | Cached outside Git and auto-embedded as EOT v2.1 subsets (`--font-embed subset`, default, with `editable`/`full`/`none` options) | 18 families in §2 |
| `office-safe` | Preinstalled on Windows PowerPoint; never embedded | `Microsoft YaHei`, `SimSun`, `Calibri`, `Cambria`, `Georgia`, `Arial`, `Segoe UI`, `Consolas`, `Yu Gothic`, `Malgun Gothic`, `Microsoft JhengHei` |
| `office-cloud` | Exported verbatim (no silent downgrade); auto-fetched by Microsoft 365 | `STZhongsong`, `STKaiti`, `STXihei`, `STXingkai`, `STFangsong`, `Aptos` / `Display` / `Serif` / `Mono` |
| `windows-language-feature` | Exported verbatim on locale-matched Windows | `DengXian` (`Light`), `KaiTi`, `FangSong`, `Yu Mincho`, `PMingLiU`, `Batang` |
| `platform` / custom | Exported verbatim with advisory; confirm target install | `PingFang SC`, `Songti SC`, `Kaiti SC`, `Bahnschrift`, brand faces |

## 2. Curated OFL-1.1 Catalog

Use canonical names (aliases like `Source Han Serif SC` / `思源宋体` resolve automatically to `Noto Serif SC`).

| Family | Scripts | Real weights | Role fit |
|---|---|---|---|
| `Noto Serif SC` | Hans, Latn | 200–900 (real 700) | Editorial, cultural, academic headings and serif prose |
| `Noto Serif SC Medium` | Hans, Latn | 500 standalone | Refined mid-weight Chinese headings without heavy 700 |
| `Noto Sans SC` | Hans, Latn | 100–900 (real 700) | Product, strategy, clean UI/data prose and headings |
| `Noto Sans SC Medium` | Hans, Latn | 500 standalone | Crisp Chinese labels, table headers, restrained titles |
| `LXGW WenKai` | Hans, Hant, Latn | 400 only | Humanist literary body, quotes, notes, heritage storytelling |
| `Ma Shan Zheng` | Hans | 400 only | Sparse calligraphic accents, cover/seal phrases, chapter numerals |
| `ZCOOL KuaiLe` | Hans, Latn | 400 only | Playful cartoon titles for children |
| `LXGW Marker Gothic` | Hans, Hant, Latn | 400 only | Friendly marker lettering for captions and headings, 13k+ Han characters |
| `Swei Gothic CJK SC` | Hans, Latn | 400, 700 | Rounded body copy and bold labels. Both weights lack `巽` (U+5DFD) |
| `Smiley Sans` | Hans, Latn | 400 only | Condensed poster headlines, already slanted at normal style |
| `ZCOOL XiaoWei` | Hans, Latn | 400 only | Delicate display serif for literary titles |
| `Noto Serif TC` | Hant, Latn | 200–900 (real 700) | Traditional Chinese editorial and cultural decks |
| `Noto Serif JP` | Jpan, Latn | 200–900 (real 700) | Japanese editorial, architectural, and heritage decks |
| `Noto Sans KR` | Hang, Latn | 100–900 (real 700) | Korean product, technology, and contemporary decks |
| `Source Serif 4` | Latn, Cyrl, Grek | 200–900 (real 700) | Editorial Latin headings, lining figures, CJK serif partner |
| `Inter` | Latn, Cyrl, Grek | 100–900 (real 700) | Neo-grotesque Latin, KPI figures, CJK sans partner |
| `Playfair Display` | Latn, Cyrl | 400–900 (real 700) | High-contrast magazine display titles, dates, hero numerals |
| `Space Grotesk` | Latn | 300–700 (real 700) | Geometric tech/design display titles and modern numerals |
| `Fredoka` | Latn | 300–700 (real 700) | Rounded Latin lettering and playful numerals |
| `IBM Plex Mono` | Latn, Cyrl | 400, 700 | Code, coordinates, dates, tabular metrics, callouts |

Use `font-style="italic"` for true italics in `Source Serif 4`, `Playfair Display` and `Inter`, including bold italic.

Use the 400-only `ZCOOL KuaiLe`, `Smiley Sans`, `Ma Shan Zheng` and `ZCOOL XiaoWei` for headings and short accents in common Simplified Chinese. For body prose, choose broader coverage in `Swei Gothic CJK SC`, `Noto Sans SC` or `LXGW WenKai`.

## 3. Weight & Bilingual Craft

- **Real bold** — Choose a family covering 700 in §2 or use `Microsoft YaHei`, `DengXian`, `Aptos`, `Cambria`, `Georgia`, `Arial` or `Segoe UI`. Regular-only faces such as `SimSun`, `KaiTi`, `FangSong`, `STZhongsong` and `STKaiti` synthesize bold. For crisp contrast, use scale, color, spacing or a `Medium` face.
- **Standalone `Medium`**: `Noto Serif SC Medium` and `Noto Sans SC Medium` export at weight 500 with `font-weight="normal"`. Never stack `font-weight="bold"` onto `Medium`; switch to the base family for 700.
- **Latin-first stacks** — Put one Latin face (`a:latin`, including digits) before one CJK face (`a:ea`). In SVG, single-quote each named family and leave generics unquoted, e.g. `font-family="'Source Serif 4', 'Noto Serif SC'"`, `font-family="'Inter', 'Noto Sans SC'"` or `font-family="'Arial', sans-serif"`. An unquoted numeric word like `4` invalidates the entire stack in browsers.
- **KPI numeral separation**: Latin digits look optically smaller than CJK glyphs at equal `font-size`. On hero KPIs/timelines (`240 余幅`, `960–1279 年`), split figure and unit with `<tspan>` — enlarge the figure in a display Latin/mono face and set the unit smaller and lighter.

## 4. Non-Binding Register Pairings

| Register | Heading / Display | Body & copy | Data / accents |
|---|---|---|---|
| Cultural / humanities | `'Source Serif 4', 'Noto Serif SC'` · `'Playfair Display', 'Noto Serif SC Medium'` · `'Cambria', 'STZhongsong'` | `'Source Serif 4', 'LXGW WenKai'` · `'Inter', 'Noto Sans SC'` | `'Ma Shan Zheng'` (sparse) · `'Source Serif 4'` figures |
| Editorial / finance | `'Playfair Display', 'Noto Serif SC'` · `'Source Serif 4', 'Noto Serif SC Medium'` | `'Inter', 'Noto Sans SC'` · `'Calibri', 'DengXian'` | `'IBM Plex Mono'` / `'Source Serif 4'` |
| Business / product | `'Inter', 'Noto Sans SC'` · `'Aptos Display', 'Microsoft YaHei'` · `'Calibri', 'Microsoft YaHei'` | `'Inter', 'Noto Sans SC'` · `'Aptos', 'Microsoft YaHei'` | `'Inter'` / `'IBM Plex Mono'` |
| Tech / architecture | `'Space Grotesk', 'Noto Sans SC'` · `'Inter', 'Noto Sans SC Medium'` · `'Arial', 'Microsoft YaHei'` | `'Inter', 'Noto Sans SC'` · `'Calibri', 'DengXian'` | `'IBM Plex Mono'` / `'Consolas'` |
| Kids / playful / friendly | `'Fredoka', 'ZCOOL KuaiLe'` · `'Fredoka', 'LXGW Marker Gothic'` | `'Inter', 'Swei Gothic CJK SC'` | `'Fredoka'` figures |
| Youth / poster | `'Space Grotesk', 'Smiley Sans'` | `'Inter', 'Noto Sans SC'` | `'Swei Gothic CJK SC'` bold |
| Hant / Jpan / Hang | `'Source Serif 4', 'Noto Serif TC'` · `'Source Serif 4', 'Noto Serif JP'` · `'Inter', 'Noto Sans KR'` | `'Microsoft JhengHei'` · `'Yu Gothic'` / `'Yu Mincho'` · `'Malgun Gothic'` | `'IBM Plex Mono'` / `'Source Serif 4'` |
