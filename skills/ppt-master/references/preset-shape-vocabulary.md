# Native Preset Shape Vocabulary

Complete map of the 187 registered DrawingML presets. Strategist reads this for capability awareness only ([`plan-core.md`](./plan-core.md) §5). Executor selects contours at composition time ([`executor-base.md`](./executor-base.md) §3.0). Read once with the Executor core before P01 or at authored-mode entry in Create Template.

**Visual roles** — §2 corner treatments for recurring card or photo identity · §3 tapered tiers for hierarchy and brackets for grouping · §4 pointed stages and curved arrows for direction · §8 leader callouts for annotations.

**Hard rule — registered identities and behavior boundaries**:

- `flowChart*` names carry conventional flowchart meanings; they are not generic decorative nodes.
- `actionButton*` names provide visual button geometry only; they create no action, hyperlink, or navigation target.
- For endpoint binding see [native shape authoring](./native-shape-authoring.md) §1.
- `chartX`, `chartStar`, and `chartPlus` are partition symbols, not data charts.
- Literal pictograms and mathematical operators retain the identity named here.

For DrawingML text layout references, adjustments, connection sites and authoring examples see [`native-shape-authoring.md`](./native-shape-authoring.md) §1.

## 1. Lines

| Family | Exact preset names |
|---|---|
| Straight lines & connectors | `line`, `lineInv`, `straightConnector1` |
| Bent connectors (1–4 bends) | `bentConnector2`, `bentConnector3`, `bentConnector4`, `bentConnector5` |
| Curved connectors | `curvedConnector2`, `curvedConnector3`, `curvedConnector4`, `curvedConnector5` |

## 2. Rectangles

| Family | Exact preset names |
|---|---|
| Neutral rectangles | `rect`, `roundRect` |
| Corner-inflected (1/2-side, diagonal, clipped/mixed) | `round1Rect`, `round2SameRect`, `round2DiagRect`, `snipRoundRect`, `snip1Rect`, `snip2SameRect`, `snip2DiagRect` |

## 3. Basic Shapes

| Family | Exact preset names |
|---|---|
| Triangles | `triangle`, `rtTriangle` |
| Slanted quadrilaterals | `diamond`, `parallelogram`, `trapezoid`, `nonIsoscelesTrapezoid` |
| Regular polygons (5–12 sides) | `pentagon`, `hexagon`, `heptagon`, `octagon`, `decagon`, `dodecagon` |
| Organic carriers | `ellipse`, `teardrop` |
| Ornamental (concave plaque, bevel) | `plaque`, `bevel` |
| Radial segments (wedge, thick arc, ring, chord, open arc) | `pieWedge`, `pie`, `blockArc`, `donut`, `chord`, `arc` |
| Frames, corners & edge pieces | `foldedCorner`, `frame`, `halfFrame`, `corner`, `diagStripe` |
| Brackets & braces | `leftBracket`, `rightBracket`, `bracketPair`, `leftBrace`, `rightBrace`, `bracePair` |
| Literal pictograms | `cube`, `can`, `lightningBolt`, `heart`, `sun`, `moon`, `smileyFace`, `noSmoking`, `cloud` |
| Functional pictograms & plus | `gear6`, `gear9`, `funnel`, `plus` |
| Corner & edge tabs | `cornerTabs`, `squareTabs`, `plaqueTabs` |
| Partition symbols (4/6-region rectangles, not data charts) | `chartX`, `chartStar`, `chartPlus` |

## 4. Block Arrows

| Family | Exact preset names |
|---|---|
| Pointed & V-notched stages | `homePlate`, `chevron` |
| Cardinal & stylized forward arrows | `rightArrow`, `leftArrow`, `upArrow`, `downArrow`, `stripedRightArrow`, `notchedRightArrow` |
| Multi-axis arrows | `leftRightArrow`, `upDownArrow`, `leftUpArrow`, `leftRightUpArrow`, `quadArrow` |
| Bent, return & circular arrows | `bentUpArrow`, `bentArrow`, `uturnArrow`, `circularArrow`, `leftCircularArrow`, `leftRightCircularArrow` |
| Curved & swoosh arrows | `curvedRightArrow`, `curvedLeftArrow`, `curvedUpArrow`, `curvedDownArrow`, `swooshArrow` |
| Arrow callouts | `leftArrowCallout`, `rightArrowCallout`, `upArrowCallout`, `downArrowCallout`, `leftRightArrowCallout`, `upDownArrowCallout`, `quadArrowCallout` |

## 5. Equation Shapes

| Family | Exact preset names |
|---|---|
| Mathematical operators | `mathPlus`, `mathMinus`, `mathMultiply`, `mathDivide`, `mathEqual`, `mathNotEqual` |

## 6. Flowchart

| Family | Exact preset names |
|---|---|
| Operations | `flowChartProcess`, `flowChartPredefinedProcess`, `flowChartAlternateProcess`, `flowChartPreparation`, `flowChartManualOperation`, `flowChartDelay` |
| Decisions & routing | `flowChartDecision`, `flowChartConnector`, `flowChartOffpageConnector`, `flowChartSummingJunction`, `flowChartOr`, `flowChartCollate`, `flowChartSort`, `flowChartExtract`, `flowChartMerge` |
| Input & output | `flowChartInputOutput`, `flowChartManualInput`, `flowChartPunchedCard`, `flowChartPunchedTape`, `flowChartDisplay` |
| Documents | `flowChartDocument`, `flowChartMultidocument` |
| Storage | `flowChartInternalStorage`, `flowChartOfflineStorage`, `flowChartOnlineStorage`, `flowChartMagneticTape`, `flowChartMagneticDisk`, `flowChartMagneticDrum` |
| Terminator | `flowChartTerminator` |

## 7. Stars and Banners

| Family | Exact preset names |
|---|---|
| Stars & irregular seals | `star4`, `star5`, `star6`, `star7`, `star8`, `star10`, `star12`, `star16`, `star24`, `star32`, `irregularSeal1`, `irregularSeal2` |
| Straight & curved ribbons | `ribbon`, `ribbon2`, `leftRightRibbon`, `ellipseRibbon`, `ellipseRibbon2` |
| Scrolls & waves | `verticalScroll`, `horizontalScroll`, `wave`, `doubleWave` |

## 8. Callouts

| Family | Exact preset names |
|---|---|
| Leader-line (plain, accent-bar, bordered, 1–3 segment) | `callout1`, `callout2`, `callout3`, `accentCallout1`, `accentCallout2`, `accentCallout3`, `borderCallout1`, `borderCallout2`, `borderCallout3`, `accentBorderCallout1`, `accentBorderCallout2`, `accentBorderCallout3` |
| Wedge & thought callouts | `wedgeRectCallout`, `wedgeRoundRectCallout`, `wedgeEllipseCallout`, `cloudCallout` |

## 9. Action Buttons

| Family | Exact preset names |
|---|---|
| Visual navigation controls (assign click links separately) | `actionButtonBlank`, `actionButtonHome`, `actionButtonHelp`, `actionButtonInformation`, `actionButtonForwardNext`, `actionButtonBackPrevious`, `actionButtonEnd`, `actionButtonBeginning`, `actionButtonReturn`, `actionButtonDocument`, `actionButtonSound`, `actionButtonMovie` |
