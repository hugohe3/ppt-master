# Typography & Curated Font Catalog

On-demand typography specialist for curated OFL-1.1 faces, real-bold facts, and bilingual craft. Delivery-target authority: [`shared-standards-core.md`](./shared-standards-core.md) §4.1; role anchors: [`plan-core.md`](./plan-core.md) §6.2 and [`executor-base.md`](./executor-base.md) §2.

## 1. Delivery Tiers

Pick freely by subject, style, and script — no tier is banned and no family has a quota (`Microsoft YaHei` stays valid wherever clean sans fits).

| Tier | Export behavior | Examples |
|---|---|---|
| `curated-ofl` | Cached outside Git; auto-embedded as EOT v2.1 subsets (`--font-embed subset`, default; `editable`/`full`/`none`) | 12 families in §2 below |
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
| `Noto Serif TC` | Hant, Latn | 200–900 (real 700) | Traditional Chinese editorial and cultural decks |
| `Noto Serif JP` | Jpan, Latn | 200–900 (real 700) | Japanese editorial, architectural, and heritage decks |
| `Noto Sans KR` | Hang, Latn | 100–900 (real 700) | Korean product, technology, and contemporary decks |
| `Source Serif 4` | Latn, Cyrl, Grek | 200–900 (real 700) | Editorial Latin headings, lining figures, CJK serif partner |
| `Inter` | Latn, Cyrl, Grek | 100–900 (real 700) | Neo-grotesque Latin, KPI figures, CJK sans partner |
| `Playfair Display` | Latn, Cyrl | 400–900 (real 700) | High-contrast magazine display titles, dates, hero numerals |
| `Space Grotesk` | Latn | 300–700 (real 700) | Geometric tech/design display titles and modern numerals |
| `IBM Plex Mono` | Latn, Cyrl | 400, 700 | Code, coordinates, dates, tabular metrics, callouts |

## 3. Weight & Bilingual Craft

- **Real bold vs regular-only**: native 700 exists on `Noto Serif SC`, `Noto Sans SC`, `Source Serif 4`, `Inter`, `Playfair Display`, `Space Grotesk`, `IBM Plex Mono`, `Microsoft YaHei`, `DengXian`, `Aptos`, `Cambria`, `Georgia`, `Arial`, `Segoe UI`. Regular-only faces (`SimSun`, `KaiTi`, `FangSong`, `STZhongsong`, `STKaiti`, `LXGW WenKai`, `Ma Shan Zheng`) faux-bold when bolded — use scale, color, spacing, or a real-bold / `Medium` face for crisp heading contrast.
- **Standalone `Medium`**: `Noto Serif SC Medium` and `Noto Sans SC Medium` export at weight 500 with `font-weight="normal"`. Never stack `font-weight="bold"` onto `Medium`; switch to the base family for 700.
- **Latin-first stacks**: order `Latin, CJK` (`Source Serif 4, Noto Serif SC`, `Inter, Noto Sans SC Medium`, `Playfair Display, LXGW WenKai`, `Cambria, STZhongsong`) so Latin/digits bind to `a:latin` and CJK to `a:ea`. Keep one named face per slot.
- **KPI numeral separation**: Latin digits look optically smaller than CJK glyphs at equal `font-size`. On hero KPIs/timelines (`240 余幅`, `960–1279 年`), split figure and unit with `<tspan>` — enlarge the figure in a display Latin/mono face and set the unit smaller and lighter.

## 4. Non-Binding Register Pairings

| Register | Heading / Display | Body & copy | Data / accents |
|---|---|---|---|
| Cultural / humanities | `Source Serif 4, Noto Serif SC` · `Playfair Display, Noto Serif SC Medium` · `Cambria, STZhongsong` | `Source Serif 4, LXGW WenKai` · `Inter, Noto Sans SC` | `Ma Shan Zheng` (sparse) · `Source Serif 4` figures |
| Editorial / finance | `Playfair Display, Noto Serif SC` · `Source Serif 4, Noto Serif SC Medium` | `Inter, Noto Sans SC` · `Calibri, DengXian` | `IBM Plex Mono` / `Source Serif 4` |
| Business / product | `Inter, Noto Sans SC` · `Aptos Display, Microsoft YaHei` · `Calibri, Microsoft YaHei` | `Inter, Noto Sans SC` · `Aptos, Microsoft YaHei` | `Inter` / `IBM Plex Mono` |
| Tech / architecture | `Space Grotesk, Noto Sans SC` · `Inter, Noto Sans SC Medium` · `Arial, Microsoft YaHei` | `Inter, Noto Sans SC` · `Calibri, DengXian` | `IBM Plex Mono` / `Consolas` |
| Hant / Jpan / Hang | `Source Serif 4, Noto Serif TC` · `Source Serif 4, Noto Serif JP` · `Inter, Noto Sans KR` | `Microsoft JhengHei` · `Yu Gothic` / `Yu Mincho` · `Malgun Gothic` | `IBM Plex Mono` / `Source Serif 4` |
