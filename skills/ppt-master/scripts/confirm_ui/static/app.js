/* PPT Master - Guided Mode confirmation
 * Keep the confirmed Stage 1 contract across transitions. Only explicit edits
 * and profile locks travel with the Stage 2 visual constraints.
 */
(function () {
    "use strict";

    var MESSAGES = {
        en: {
            page_title: "PPT Master · Preferences",
            canvas: "Canvas size",
            custom_canvas: "Custom size",
            canvas_invalid: "Choose a preset or enter width × height in whole pixels (96–5376 per side).",
            primary_language: "Content language",
            reference_doc: "Reference document (optional)",
            reference_placeholder: "Local Markdown, design_spec.md or brand guidelines path. Leave blank for no restriction.",
            reference_linked: "Reference",
            sec_common: "Common constraints",
            custom_requirements: "Requirements and exclusions",
            requirements_placeholder: "Avoid dark backgrounds, keep the case study in section 3, follow the reference style…",
            pages_required: "Enter a positive number or an ordered range such as 12-15.",
            image_settings: "Image notes and AI settings",
            browse: "Browse",
            browse_presets: "Browse {count} presets",
            preset_custom: "Custom",
            preset_all: "All",
            preset_zoom: "Enlarge preview",
            preset_close: "Close preview",
            suggested: "Suggested",
            suggestion_heading: "Suggested for your content",
            general_palettes: "General palettes",
            suggested_pages: "Suggested · {count} slides",
            font_specimen_title: "Ideas in focus",
            font_specimen_body: "Read the details at a glance.",
            rendering_optional: "Applies only to AI-generated images.",
            rendering_inactive: "Enable AI images in Image sources to apply this style.",
            rendering_disabled: "No images selected. Change Image sources to choose a style.",
            color_required: "Pick a palette, fill all six HEX values or describe your colors.",
            font_required: "Select a font or change a size. Each font name and a positive size are required.",
            icons_required: "Choose an icon library or No icons.",
            sec_production: "Delivery and workflow",
            advanced_flow: "Advanced workflow",
            topbar_hint: "Set only what matters. Leave the rest to AI.",
            stage_anchors: "Presentation brief",
            stage_final_plan: "Design and delivery",
            loading: "Loading…",
            load_error: "Could not load the current recommendation stage. The AI must write it before launch.",
            btn_confirm: "Confirm",
            btn_confirm_contract: "Continue →",
            btn_confirm_final_plan: "Confirm settings →",
            deriving: "Checking templates and loading your settings…",
            template_selection_required: "Choose free design or use templates. When using templates, select at least one workspace.",
            template_selection_conflict: "Choose at most one workspace per kind.",
            connection_lost: "Connection to the confirm server was interrupted; retrying. If this keeps failing, return to the chat for confirmation.",
            confirmed_title: "✓ Confirmed",
            confirmed_hint: "Your choices are saved. You can close this page and return to the chat.",
            lang_toggle_title: "Switch language",
            sec_template_choice: "Design basis",
            template_free_title: "Free design",
            template_free_desc: "Use the content and your instructions.",
            template_use_title: "Use templates",
            template_use_desc: "Choose reusable template workspaces.",
            template_library_hint: "Choose at most one workspace per kind. All four kinds can combine; Layout takes structural precedence over Deck.",
            template_explicit_hint: "Choose exact workspaces supplied for this run with non-overlapping kinds; every kind in each selected root is applied. Source paths are shown for verification.",
            template_kind_brand: "Brand",
            template_kind_style: "Style",
            template_kind_layout: "Layout",
            template_kind_deck: "Deck",
            template_source_explicit: "Specified path",
            template_select_none: "None",
            template_none_explicit: "No specified templates for this run",
            sec_canvas: "Canvas and language",
            sec_pages: "Slide count",
            sec_audience: "Target audience",
            sec_communication: "What this presentation must accomplish",
            sec_narrative: "Narrative mode",
            sec_visual: "Visual settings",
            sec_color: "Color palette",
            sec_icons: "Icons",
            sec_type: "Typography",
            sec_images: "Image sources",
            sec_proactive_execution: "Deliverables",
            sec_refine: "Review Design Spec",
            sec_outline_mode: "Outline Mode",
            design_spec_depth_locked: "Design Spec review requires a complete slide-by-slide outline.",
            profile_locked: "This setting is locked by the current profile.",
            sec_design_directions: "Provided designs",
            direction_restore: "Restore authored direction",
            sec_template_application: "Template application",
            placeholder_template_application: "Name exact SVG files for page-specific rules; describe what to use, skip, repeat, or reorder, what stays fixed, and what may be replaced or reorganized.",
            sub_visual: "Visual style",
            sub_divergence: "Material divergence (how freely to reshape vs. stay close to the source)",
            placeholder_divergence: "In your words — e.g. \"stick closely to the document\" / \"freely restructure and expand within the source\". Leave blank for a balanced default.",
            communication_intent: "What should this presentation accomplish?",
            placeholder_communication_intent: "e.g. Report progress and surface risk first, then secure a decision on the next investment.",
            audience_outcome: "Desired audience outcome / success condition",
            placeholder_audience_outcome: "What should the audience know, understand, believe, decide, or do afterward?",
            core_message: "Core message / decision ask / action",
            placeholder_core_message: "Which claims, requests, or actions must land even if little else is remembered?",
            delivery_context: "Delivery context (name the primary)",
            placeholder_delivery_context: "e.g. Presenter-led 20-min review; or standalone print handout, mobile swipe cards, cropped social cover, or 3 m exhibition signage.",
            artifact_afterlife: "Artifact afterlife",
            placeholder_artifact_afterlife: "e.g. approval, review, audit, archive, hand-off, or reuse; leave blank when no later use is expected.",
            stage1_current_value_hint: "Keep, change or clear any optional field.",
            content_divergence_locked_hint: "This profile preserves the source wording and page structure, so this field is fixed.",
            custom_behavior_required: "Describe each custom choice or set the field to Unrestricted.",
            mode_behavior_placeholder: "e.g. Start with the decision, then show the evidence",
            visual_style_behavior_placeholder: "e.g. Wide margins, fine lines and quiet backgrounds",
            placeholder_audience: "Who is this deck for?",
            placeholder_pages: "e.g. 12-15",
            hex_override: "Edit HEX values",
            image_ai_path: "AI image path",
            image_strategy: "Image style",
            image_strategy_custom_placeholder: "e.g. Natural light and documentary photography",
            image_usage_notes: "Image notes (optional)",
            image_usage_notes_placeholder: "e.g. realistic handwashing scenes; avoid cartoon germs; keep product photos untouched.",
            image_usage_required: "Select at least one image usage option.",
            image_usage_none_exclusive: "Choose unrestricted or no images on its own.",
            proactive_speaker_notes: "Speaker notes",
            proactive_speaker_notes_desc: "On by default for slide decks; static non-slide surfaces (print, cards, covers, standees) default off. Adjust freely for your channel.",
            proactive_custom_animations: "Custom animations",
            proactive_custom_animations_desc: "On by default for slide decks and auto-running LED loops; static non-slide surfaces default off (existing sidecars and Strategist suggestions remain unaffected).",
            proactive_narration_audio: "Narration audio",
            proactive_narration_audio_desc: "Off by default. This raw choice does not rewrite the speaker-notes toggle; the Strategist resolves narration's effective notes dependency in the Design Spec.",
            font_heading: "Heading",
            font_body: "Body",
            primary_language_font: "Primary-language font",
            english_font: "English font",
            font_picker_hint: "Choose a font or enter an installed font name.",
            other_installed_font: "Other installed font…",
            other_font_placeholder: "Exact installed font name",
            font_body_size: "Body baseline size",
            font_body_size_hint: "All type sizes derive from this body baseline.",
            body_size_range: "Suggested {range} px",
            body_size_outside: "Outside the suggested {range} px",
            role_size_pt_hint: "≈ {pt} pt",
            delivery_purpose: "Reading mode",
            size_role_title: "title",
            size_role_subtitle: "subtitle",
            size_role_annotation: "annotation",
            custom_color: "Custom color",
            custom_color_placeholder: "Describe your colors in words, e.g. deep navy primary, warm orange accent, white background — or paste HEX values…",
            role_background: "bg",
            role_secondary_bg: "2nd bg",
            role_primary: "primary",
            role_accent: "accent",
            role_secondary_accent: "2nd accent",
            role_body_text: "body text",
            refine_off_desc: "Write the Design Spec and execution lock in sequence, then auto-proceed.",
            refine_on_desc: "Stop after the Design Spec. A review page opens: edit any page directly or leave comments; approval in chat then creates the execution lock and continues generation.",
            off_default: "Off",
            on: "On",
            error_retry: "Error - retry"
        },
        ja: {
            page_title: "PPT Master · 設定の確認",
            canvas: "画面サイズ",
            custom_canvas: "サイズを指定",
            canvas_invalid: "プリセットを選ぶか、幅 × 高さを各 96～5376 px の整数で入力してください。",
            primary_language: "資料の言語",
            reference_doc: "参考資料（任意）",
            reference_placeholder: "ローカルの Markdown、design_spec.md、ブランドガイドラインのパス。空欄は制限なし。",
            reference_linked: "参考資料",
            sec_common: "基本の指定",
            custom_requirements: "要望・禁止事項",
            requirements_placeholder: "暗い背景は使わず、第3節の事例は残し、参考資料のスタイルに合わせる…",
            pages_required: "正の整数か、12-15 のような範囲を指定してください。",
            image_settings: "画像の補足と AI 設定",
            browse: "選択肢を見る",
            browse_presets: "{count} 種のプリセットを見る",
            preset_custom: "カスタム",
            preset_all: "すべて",
            preset_zoom: "プレビューを拡大",
            preset_close: "プレビューを閉じる",
            suggested: "おすすめ",
            suggestion_heading: "今回の内容に合うおすすめ",
            general_palettes: "基本の配色",
            suggested_pages: "おすすめ · {count} ページ",
            font_specimen_title: "伝えたいこと",
            font_specimen_body: "要点と背景をわかりやすく。",
            rendering_optional: "AI で生成する画像にのみ適用されます。",
            rendering_inactive: "画像の入手元で AI 画像生成を有効にすると適用されます。",
            rendering_disabled: "画像なしのため、スタイルを選ぶには画像の入手元を変更してください。",
            color_required: "配色を選ぶか、6 色の HEX 値または配色の説明を入力してください。",
            font_required: "フォントを選ぶか文字サイズを変更してください。各フォント名と正のサイズが必要です。",
            icons_required: "アイコンの種類または「アイコンなし」を選択してください。",
            sec_production: "成果物と作業手順",
            advanced_flow: "詳細な作業設定",
            topbar_hint: "必要な項目だけ指定してください。残りは AI に任せられます。",
            stage_anchors: "プレゼンの基本情報",
            stage_final_plan: "デザインと納品設定",
            loading: "読み込み中…",
            load_error: "現在のステージの提案を読み込めませんでした。起動前にAIが書き込んでおく必要があります。",
            btn_confirm: "確定",
            btn_confirm_contract: "次へ →",
            btn_confirm_final_plan: "設定を確定 →",
            deriving: "テンプレートを確認し、設定を読み込んでいます…",
            template_selection_required: "自由デザインまたはテンプレート利用を選んでください。テンプレート利用時は、1つ以上のワークスペースを選択してください。",
            template_selection_conflict: "種類ごとにワークスペースを1件まで選択してください。",
            connection_lost: "確認サーバーへの接続が中断されました。再試行しています。失敗が続く場合は、チャットに戻って確定してください。",
            confirmed_title: "✓ 確定しました",
            confirmed_hint: "選択内容を保存しました。このページを閉じてチャットに戻れます。",
            lang_toggle_title: "言語を切り替え",
            sec_template_choice: "デザインの基準",
            template_free_title: "自由にデザイン",
            template_free_desc: "内容と指定した条件に合わせます。",
            template_use_title: "テンプレートを使用",
            template_use_desc: "テンプレートのワークスペースを選択します。",
            template_library_hint: "種類ごとにワークスペースを1件まで選択できます。4種類はすべて組み合わせ可能で、構造は Layout が Deck より優先されます。",
            template_explicit_hint: "今回の実行で指定されたワークスペースを、種類が重複しない範囲で複数選択できます。選択したワークスペースに含まれるすべての種類が適用されます。確認用に参照元パスを表示します。",
            template_kind_brand: "Brand",
            template_kind_style: "Style",
            template_kind_layout: "Layout",
            template_kind_deck: "Deck",
            template_source_explicit: "指定パス",
            template_select_none: "なし",
            template_none_explicit: "今回の実行で指定されたテンプレートはありません",
            sec_canvas: "画面と言語",
            sec_pages: "ページ数",
            sec_audience: "対象者",
            sec_communication: "このプレゼンで何を実現するか",
            sec_narrative: "ストーリー構成",
            sec_visual: "デザイン設定",
            sec_color: "配色",
            sec_icons: "アイコンの使用",
            sec_type: "タイポグラフィ",
            sec_images: "画像の入手元",
            sec_proactive_execution: "成果物",
            sec_refine: "設計仕様のレビュー",
            sec_outline_mode: "構成案の作成モード",
            design_spec_depth_locked: "設計仕様のレビューには、ページごとの詳細な構成案が必要です。",
            profile_locked: "この設定は現在のプロファイルで固定されています。",
            sec_design_directions: "指定されたデザイン案",
            direction_restore: "元の案に戻す",
            sec_template_application: "テンプレートの適用方法",
            placeholder_template_application: "ページ固有の規則は正確なSVGファイル名で示し、使用・省略・反復・並べ替え、固定する要素、差し替え・再構成できる内容を記述してください。",
            sub_visual: "ビジュアルスタイル",
            sub_divergence: "元資料からの自由度（どこまで自由に再構成するか、原文に忠実か）",
            placeholder_divergence: "自分の言葉で入力してください（例：「文書に忠実に」「元資料の範囲内で自由に再構成・展開」）。空欄の場合はバランス型になります。",
            communication_intent: "このプレゼンで何を実現したいですか？",
            placeholder_communication_intent: "例：まず進捗とリスクを報告し、そのうえで次の投資判断を得る。",
            audience_outcome: "対象者に期待する変化・成功条件",
            placeholder_audience_outcome: "終了後、対象者は何を知り、理解し、信じ、決め、行動できる状態になるべきですか？",
            core_message: "コアメッセージ／意思決定の依頼／行動",
            placeholder_core_message: "ほかの内容が忘れられても、必ず残すべき主張・依頼・行動は何ですか？",
            delivery_context: "利用状況（主な使い方を明記）",
            placeholder_delivery_context: "例：発表者主導の20分経営レビュー、または印刷配布資料・SNSスワイプカード・サムネイル頭図・遠距離展示パネルなど。",
            artifact_afterlife: "資料の利用後の扱い",
            placeholder_artifact_afterlife: "例：承認、レビュー、監査、保管、引き継ぎ、再利用。後で使う予定がなければ空欄で構いません。",
            stage1_current_value_hint: "任意の項目は変更したり空欄にしたりできます。",
            content_divergence_locked_hint: "このプロファイルは原文とページ構成を保持するため、この項目は固定されています。",
            custom_behavior_required: "カスタムを選んだ項目に説明を入力するか、制限なしに戻してください。",
            mode_behavior_placeholder: "例：結論の後に根拠を示す",
            visual_style_behavior_placeholder: "例：広い余白、細い線、落ち着いた背景",
            placeholder_audience: "この資料は誰に向けたものですか？",
            placeholder_pages: "例：12-15",
            hex_override: "HEX 値を調整",
            image_ai_path: "AI画像の生成経路",
            image_strategy: "画像のスタイル",
            image_strategy_custom_placeholder: "例：自然光のドキュメンタリー写真",
            image_usage_notes: "画像の補足（任意）",
            image_usage_notes_placeholder: "例：リアルな手洗いシーンを優先、漫画調の菌のイラストは避ける、製品写真はそのまま使う。",
            image_usage_required: "画像の使用方法を少なくとも1つ選択してください。",
            image_usage_none_exclusive: "制限なし、または画像なしは単独で選択してください。",
            proactive_speaker_notes: "発表者ノート",
            proactive_speaker_notes_desc: "スライド資料では既定でオン、印刷・カード・カバー・スタンド等の静止媒体では既定でオフです。用途に応じて変更できます。",
            proactive_custom_animations: "カスタムアニメーション",
            proactive_custom_animations_desc: "スライド資料や自動再生LEDでは既定でオン、静止媒体では既定でオフです（既存の sidecar と Strategist の提案は維持されます）。",
            proactive_narration_audio: "ナレーション音声",
            proactive_narration_audio_desc: "初期設定はオフです。ここでの選択は発表者ノートの設定を書き換えません。ナレーションに実際に必要なノートの扱いは、Strategist が設計仕様の中で決定します。",
            font_heading: "見出し",
            font_body: "本文",
            primary_language_font: "主要言語のフォント",
            english_font: "英語フォント",
            font_picker_hint: "フォントを選ぶか、インストール済みの名前を入力します。",
            other_installed_font: "その他のインストール済みフォント…",
            other_font_placeholder: "インストール済みフォントの正確な名前",
            font_body_size: "本文の基準サイズ",
            font_body_size_hint: "すべての文字サイズは、この本文の基準サイズをもとに決まります。",
            body_size_range: "推奨 {range} px",
            body_size_outside: "推奨範囲（{range} px）外です",
            role_size_pt_hint: "約{pt}pt",
            delivery_purpose: "閲覧モード",
            size_role_title: "タイトル",
            size_role_subtitle: "サブタイトル",
            size_role_annotation: "注釈",
            custom_color: "カスタム配色",
            custom_color_placeholder: "配色を言葉で入力（例：濃紺をメインに、暖色オレンジをアクセントに、背景は白）、またはHEX値を貼り付け…",
            role_background: "背景",
            role_secondary_bg: "第2背景",
            role_primary: "メイン",
            role_accent: "アクセント",
            role_secondary_accent: "第2アクセント",
            role_body_text: "本文テキスト",
            refine_off_desc: "設計仕様と実行ロックを順番に作成し、そのまま自動で進みます。",
            refine_on_desc: "設計仕様の作成後に停止します。レビューページが開き、各ページを直接編集するかコメントを残せます。チャットで承認すると実行ロックを作成して生成を続けます。",
            off_default: "オフ",
            on: "オン",
            error_retry: "エラーが発生しました。再試行してください"
        },
        zh: {
            page_title: "PPT Master · 制作偏好",
            canvas: "画布尺寸",
            custom_canvas: "自定义尺寸",
            canvas_invalid: "请选择预设，或按“宽 × 高”输入整数像素，每边 96–5376。",
            primary_language: "内容主语言",
            reference_doc: "指定参考文档（可选）",
            reference_placeholder: "填写本地 Markdown、design_spec.md 或品牌规范文档路径，留空即不设限",
            reference_linked: "已关联参考文档",
            sec_common: "常用设限",
            custom_requirements: "自定义要求与禁止项",
            requirements_placeholder: "例如：不要深色背景、第 3 节案例必须保留、按参考文档风格来…",
            pages_required: "请填写正整数或从小到大的区间，如 12-15。",
            image_settings: "图片补充要求与 AI 设置",
            browse: "查看选项",
            browse_presets: "浏览 {count} 种预设",
            preset_custom: "自定义",
            preset_all: "全部",
            preset_zoom: "放大预览",
            preset_close: "关闭预览",
            suggested: "推荐",
            suggestion_heading: "契合本次内容的推荐",
            general_palettes: "通用基础色板",
            suggested_pages: "建议 {count} 页",
            font_specimen_title: "聚焦关键观点",
            font_specimen_body: "在细节中读懂变化的脉络。",
            rendering_optional: "仅在使用 AI 生图时生效。",
            rendering_inactive: "在图片来源中启用 AI 生图后，此风格才会生效。",
            rendering_disabled: "已选择无图。如需设置配图风格，请先更改图片来源。",
            color_required: "请选择色板、填写完整的 6 色 HEX，或用文字描述配色。",
            font_required: "请指定字体或修改字号，确保字体名完整且字号大于 0。",
            icons_required: "请选择图标库或“不使用图标”。",
            sec_production: "交付与流程选项",
            advanced_flow: "高级流程",
            topbar_hint: "只设定你关心的部分，其他交给 AI。",
            stage_anchors: "沟通契约",
            stage_final_plan: "设计与交付设限",
            loading: "加载中…",
            load_error: "无法加载当前阶段的推荐内容。需由 AI 在启动页面前先写入。",
            btn_confirm: "确认",
            btn_confirm_contract: "确认并继续 →",
            btn_confirm_final_plan: "确认设限并继续 →",
            deriving: "正在核验模板并加载设限选项…",
            template_selection_required: "请选择自由设计或使用模板；选择使用模板时，至少选择一个工作区。",
            template_selection_conflict: "每种类型最多选择一个工作区。",
            connection_lost: "与确认服务的连接已中断，正在重试；若持续失败，请回到对话窗口，在对话中确认。",
            confirmed_title: "✓ 已确认",
            confirmed_hint: "选择已保存，可关闭此页并回到对话窗口。",
            lang_toggle_title: "切换语言",
            sec_template_choice: "设计依据",
            template_free_title: "自由设计",
            template_free_desc: "根据内容和你的要求设计。",
            template_use_title: "使用模板",
            template_use_desc: "选择已有的模板工作区。",
            template_library_hint: "每种类型最多选择一个工作区；四种类型可任意组合，结构上 Layout 优先于 Deck。",
            template_explicit_hint: "可多选本次运行指定的工作区，但各工作区的模板类型不得重叠；所选工作区中的全部类型都会被应用，来源路径仅供核对。",
            template_kind_brand: "Brand",
            template_kind_style: "Style",
            template_kind_layout: "Layout",
            template_kind_deck: "Deck",
            template_source_explicit: "指定路径",
            template_select_none: "无",
            template_none_explicit: "本次运行没有指定模板",
            sec_canvas: "画布与语言",
            sec_pages: "页数范围",
            sec_audience: "目标受众",
            sec_communication: "这份演示要完成什么",
            sec_narrative: "叙事模式",
            sec_visual: "视觉设置",
            sec_color: "配色方案",
            sec_icons: "图标",
            sec_type: "字体方案",
            sec_images: "图片来源",
            sec_proactive_execution: "产物开关",
            sec_refine: "规范评审",
            sec_outline_mode: "大纲模式",
            design_spec_depth_locked: "设计规范评审需要先拟定完整的逐页大纲。",
            profile_locked: "当前模式已锁定此项。",
            sec_design_directions: "已有设计方案",
            direction_restore: "恢复原方案",
            sec_template_application: "模板应用方式",
            placeholder_template_application: "页面级规则请写明精确 SVG 文件名；说明使用、跳过、重复或重排哪些原型，哪些内容固定，哪些可以替换或重组。",
            sub_visual: "视觉风格",
            sub_divergence: "材料发散度（多大程度重塑，还是贴近源材料）",
            placeholder_divergence: "用你自己的话写，例如“严格贴着文档来”/“在源材料范围内自由重组并展开”。留空则按平衡处理。",
            communication_intent: "这份演示文稿需要完成什么？",
            placeholder_communication_intent: "例如：先汇报进展并暴露风险，再推动管理层决定下一阶段投入。",
            audience_outcome: "期望的受众变化 / 成功条件",
            placeholder_audience_outcome: "结束后，受众应该知道、理解、相信、决定或采取什么行动？",
            core_message: "核心信息 / 决策请求 / 行动",
            placeholder_core_message: "即使其他内容都没被记住，哪些主张、请求或行动也必须传达到位？",
            delivery_context: "使用场景（明确主要模式）",
            placeholder_delivery_context: "例如：主讲 20 分钟管理层评审；或用于独立印刷阅读、手机滑动图集、平台裁切封面、3 米远距展架/大屏等。",
            artifact_afterlife: "演示后的成果用途",
            placeholder_artifact_afterlife: "例如：审批、评审、审计、留档、交接或复用；没有后续用途时可留空。",
            stage1_current_value_hint: "以下内容均可修改或清空，留空即不设限。",
            content_divergence_locked_hint: "当前模式会保留原文措辞和页面结构，因此该字段已锁定。",
            custom_behavior_required: "请为每个自定义选项填写说明，或改回不设限。",
            mode_behavior_placeholder: "例如：先给结论，再用案例和数据论证",
            visual_style_behavior_placeholder: "例如：留白充足，少用装饰线条",
            placeholder_audience: "这份演示文稿面向谁？",
            placeholder_pages: "例如：12-15",
            hex_override: "微调 HEX 色值",
            image_ai_path: "AI 生成图路径",
            image_strategy: "配图风格",
            image_strategy_custom_placeholder: "例如：自然光下的纪实摄影",
            image_usage_notes: "图片补充要求（可选）",
            image_usage_notes_placeholder: "例如：优先真实洗手场景；不要卡通病菌；产品照片保持原样。",
            image_usage_required: "请至少选择一种图片使用方式。",
            image_usage_none_exclusive: "“不设限”和“无图”都只能单独选择。",
            proactive_speaker_notes: "演讲稿",
            proactive_speaker_notes_desc: "演示文稿默认开启，印刷品、静态卡片、封面、展架等静态媒介默认关闭；可按需自由切换。",
            proactive_custom_animations: "自定义动画",
            proactive_custom_animations_desc: "演示文稿与自动轮播大屏默认开启，印刷与静态卡片/封面/展架默认关闭（已有 sidecar 与策略师建议仍会保留）。",
            proactive_narration_audio: "旁白音频",
            proactive_narration_audio_desc: "默认关闭。这里保留原始选择，不改写演讲者备注开关；策略师会在设计规范中解析旁白所需的最终备注状态。",
            font_heading: "标题",
            font_body: "正文",
            primary_language_font: "主要语言字体",
            english_font: "英文字体",
            font_picker_hint: "可从列表中选择，或输入本机已安装的字体名。",
            other_installed_font: "其他已安装字体…",
            other_font_placeholder: "输入精确的已安装字体名称",
            font_body_size: "正文基准字号",
            font_body_size_hint: "所有字号按这个正文基准推导。",
            body_size_range: "建议 {range} px",
            body_size_outside: "当前字号超出建议范围 {range} px",
            role_size_pt_hint: "约 {pt} pt",
            delivery_purpose: "阅读模式",
            size_role_title: "标题",
            size_role_subtitle: "副标题",
            size_role_annotation: "注释",
            custom_color: "自定义配色",
            custom_color_placeholder: "用文字描述配色，例如：深蓝主色、暖橙强调、白色背景——或直接粘贴 HEX 值…",
            role_background: "背景",
            role_secondary_bg: "次级背景",
            role_primary: "主色",
            role_accent: "强调色",
            role_secondary_accent: "次强调色",
            role_body_text: "正文文字",
            refine_off_desc: "依次生成设计规范和执行锁，然后自动继续。",
            refine_on_desc: "生成设计规范后暂停，并打开评审页面：可逐页直接修改或留下修改意见；在对话中明确确认后再生成执行锁并继续制作。",
            off_default: "关",
            on: "开",
            error_retry: "出错，请重试"
        },
        "zh-TW": {
            page_title: "PPT Master · 製作偏好",
            canvas: "畫布尺寸",
            custom_canvas: "自訂尺寸",
            canvas_invalid: "請選擇預設，或以「寬 × 高」輸入整數像素，每邊 96–5376。",
            primary_language: "內容主要語言",
            reference_doc: "指定參考文件（選填）",
            reference_placeholder: "輸入本機 Markdown、design_spec.md 或品牌規範文件路徑，留空即不設限",
            reference_linked: "已關聯參考文件",
            sec_common: "常用設限",
            custom_requirements: "自訂要求與禁止項",
            requirements_placeholder: "例如：不要深色背景、保留第 3 節案例、依照參考文件的風格…",
            pages_required: "請填寫正整數或由小到大的範圍，例如 12-15。",
            image_settings: "圖片補充要求與 AI 設定",
            browse: "查看選項",
            browse_presets: "瀏覽 {count} 種預設",
            preset_custom: "自訂",
            preset_all: "全部",
            preset_zoom: "放大預覽",
            preset_close: "關閉預覽",
            suggested: "推薦",
            suggestion_heading: "符合本次內容的推薦",
            general_palettes: "通用基本色盤",
            suggested_pages: "建議 {count} 頁",
            font_specimen_title: "聚焦關鍵觀點",
            font_specimen_body: "在細節中讀懂變化的脈絡。",
            rendering_optional: "僅在使用 AI 生成圖片時生效。",
            rendering_inactive: "在圖片來源中啟用 AI 生成圖片後，此風格才會生效。",
            rendering_disabled: "已選擇無圖。如需設定配圖風格，請先變更圖片來源。",
            color_required: "請選擇色盤、填寫完整的 6 色 HEX，或用文字描述配色。",
            font_required: "請指定字型或修改字級，確保字型名稱完整且字級大於 0。",
            icons_required: "請選擇圖示庫或「不用圖示」。",
            sec_production: "交付與流程選項",
            advanced_flow: "進階流程",
            topbar_hint: "只設定你在意的部分，其他交給 AI。",
            stage_anchors: "溝通契約",
            stage_final_plan: "設計與交付設限",
            loading: "載入中…",
            load_error: "無法載入目前的推薦階段。AI 必須在啟動前先寫入。",
            btn_confirm: "確認",
            btn_confirm_contract: "確認並繼續 →",
            btn_confirm_final_plan: "確認設定並繼續 →",
            deriving: "正在核驗範本並載入設定…",
            template_selection_required: "請選擇自由設計或使用範本；選擇使用範本時，至少選擇一個工作區。",
            template_selection_conflict: "每種類型最多選擇一個工作區。",
            connection_lost: "與確認伺服器的連線已中斷，正在重試；若持續失敗，請回到對話視窗，改在對話中確認。",
            confirmed_title: "✓ 已確認",
            confirmed_hint: "選擇已儲存，可關閉此頁並回到對話視窗。",
            lang_toggle_title: "切換語言",
            sec_template_choice: "設計基礎",
            template_free_title: "自由設計",
            template_free_desc: "依內容與你的要求設計。",
            template_use_title: "使用範本",
            template_use_desc: "選擇現有的範本工作區。",
            template_library_hint: "每種類型最多選擇一個工作區；四種類型均可組合，其中 Layout 的結構優先於 Deck。",
            template_explicit_hint: "可選擇本次執行提供的多個指定工作區，各工作區的範本類型不得重疊；選取的工作區會套用其全部類型，來源路徑供你核對。",
            template_kind_brand: "Brand",
            template_kind_style: "Style",
            template_kind_layout: "Layout",
            template_kind_deck: "Deck",
            template_source_explicit: "指定路徑",
            template_select_none: "無",
            template_none_explicit: "本次執行沒有指定範本",
            sec_canvas: "畫布與語言",
            sec_pages: "頁數範圍",
            sec_audience: "目標受眾",
            sec_communication: "這份簡報要完成什麼",
            sec_narrative: "敘事模式",
            sec_visual: "視覺設定",
            sec_color: "色彩方案",
            sec_icons: "圖示",
            sec_type: "字型方案",
            sec_images: "圖片來源",
            sec_proactive_execution: "產物開關",
            sec_refine: "規範審閱",
            sec_outline_mode: "大綱模式",
            design_spec_depth_locked: "設計規範審閱需要先擬定完整的逐頁大綱。",
            profile_locked: "目前的設定檔已鎖定此項。",
            sec_design_directions: "現有設計方案",
            direction_restore: "還原原始方案",
            sec_template_application: "範本套用方式",
            placeholder_template_application: "頁面級規則請寫明精確 SVG 檔名；說明使用、略過、重複或重排哪些原型，哪些內容固定，哪些可以替換或重組。",
            sub_visual: "視覺風格",
            sub_divergence: "素材發散度（要多自由地重塑，還是貼近來源素材）",
            placeholder_divergence: "用你自己的話寫，例如「嚴格貼著文件來」/「在來源素材範圍內自由重組並展開」。留空則採平衡處理。",
            communication_intent: "這份簡報需要完成什麼？",
            placeholder_communication_intent: "例如：先報告進度並揭露風險，再爭取管理階層決定下一階段投入。",
            audience_outcome: "期望的受眾變化 / 成功條件",
            placeholder_audience_outcome: "結束後，受眾應該知道、理解、相信、決定或採取什麼行動？",
            core_message: "核心資訊 / 決策請求 / 行動",
            placeholder_core_message: "即使其他內容都沒被記住，受眾至少要記得哪些主張、請求或行動？",
            delivery_context: "傳遞場景（明確主要模式）",
            placeholder_delivery_context: "例如：主講 20 分鐘管理階層評審；或用於獨立印刷閱讀、手機滑動圖集、平台裁切封面、3 公尺遠距展架/大螢幕等。",
            artifact_afterlife: "簡報後的成果用途",
            placeholder_artifact_afterlife: "例如：簽核、評審、稽核、留檔、交接或重複使用；沒有後續用途時可留空。",
            stage1_current_value_hint: "以下內容均可修改或清空，留空即不設限。",
            content_divergence_locked_hint: "目前流程要求原文和頁面結構保持不變，因此該欄位已鎖定。",
            custom_behavior_required: "請為每個自訂選項填寫說明，或改回不設限。",
            mode_behavior_placeholder: "例如：先給結論，再用案例和數據論證",
            visual_style_behavior_placeholder: "例如：保留充足留白，少用裝飾線條",
            placeholder_audience: "這份簡報是給誰看的？",
            placeholder_pages: "如：12-15",
            hex_override: "微調 HEX 色碼",
            image_ai_path: "AI 生成圖片路徑",
            image_strategy: "配圖風格",
            image_strategy_custom_placeholder: "例如：自然光下的紀實攝影",
            image_usage_notes: "圖片補充要求（選填）",
            image_usage_notes_placeholder: "例如：優先真實洗手場景；不要卡通病菌；產品照片保持原樣。",
            image_usage_required: "請至少選擇一種圖片使用方式。",
            image_usage_none_exclusive: "「不設限」與「無圖」都只能單獨選擇。",
            proactive_speaker_notes: "演講稿",
            proactive_speaker_notes_desc: "簡報預設開啟，印刷品、靜態卡片、封面、展架等靜態媒介預設關閉；可依需求自由切換。",
            proactive_custom_animations: "自訂動畫",
            proactive_custom_animations_desc: "簡報與自動輪播大螢幕預設開啟，印刷與靜態卡片/封面/展架預設關閉（已有 sidecar 與策略師建議仍會保留）。",
            proactive_narration_audio: "旁白音訊",
            proactive_narration_audio_desc: "預設關閉。這裡保留原始選擇，不改寫講者備忘稿開關；策略師會在設計規範中解析旁白所需的最終備忘稿狀態。",
            font_heading: "標題",
            font_body: "正文",
            primary_language_font: "主要語言字型",
            english_font: "英文字型",
            font_picker_hint: "可從清單中選擇，或輸入本機已安裝的字型名稱。",
            other_installed_font: "其他已安裝字型…",
            other_font_placeholder: "輸入精確的已安裝字型名稱",
            font_body_size: "正文基準字級",
            font_body_size_hint: "所有字級按這個正文基準推導。",
            body_size_range: "建議 {range} px",
            body_size_outside: "目前字級超出建議範圍 {range} px",
            role_size_pt_hint: "約 {pt} pt",
            delivery_purpose: "閱讀模式",
            size_role_title: "標題",
            size_role_subtitle: "副標題",
            size_role_annotation: "註解",
            custom_color: "自訂配色",
            custom_color_placeholder: "用文字描述配色，如：深藍主色、暖橙強調、白色背景——或直接貼上 HEX 值…",
            role_background: "背景",
            role_secondary_bg: "次級背景",
            role_primary: "主色",
            role_accent: "強調",
            role_secondary_accent: "次強調",
            role_body_text: "正文文字",
            refine_off_desc: "依次生成設計規範和執行鎖，然後自動繼續。",
            refine_on_desc: "生成設計規範後暫停，並開啟審閱頁面：可逐頁直接修改或留下修改意見；在對話中明確確認後再生成執行鎖並繼續製作。",
            off_default: "關",
            on: "開",
            error_retry: "出錯，請重試"
        }
    };

    var LANG = (function () {
        try {
            var stored = window.localStorage.getItem("ppt_lang");
            if (stored === "zh" || stored === "en" || stored === "ja" ||
                    stored === "zh-TW") return stored;
        } catch (e) { /* ignore */ }
        var nav = (navigator.language || navigator.userLanguage || "en").toLowerCase();
        if (nav.indexOf("zh") === 0) {
            if (/\bhans\b/.test(nav)) return "zh";
            if (/\bhant\b/.test(nav) || /\b(tw|hk|mo)\b/.test(nav)) return "zh-TW";
            return "zh";
        }
        if (nav.indexOf("ja") === 0) return "ja";
        return "en";
    })();

    function t(key) {
        var dict = MESSAGES[LANG] || MESSAGES.en;
        return dict[key] != null ? dict[key] : key;
    }

    // Preserve the existing locale order, then accept zh_tw-only candidate
    // prose from any persisted UI language so browser and server validation agree.
    // Entries are FIELD SUFFIXES, not BCP-47 tags: "zh-TW" data lives in
    // `<base>_zh_tw` keys, so a hyphenless suffix is used here and in langField().
    var LANG_FALLBACK = {
        zh: ["zh", "en", "ja", "zh_tw"],
        en: ["en", "zh", "ja", "zh_tw"],
        ja: ["ja", "en", "zh", "zh_tw"],
        "zh-TW": ["zh_tw", "zh", "en", "ja"]
    };
    // Suffix used to look up localized catalog/recommendation fields.
    var LANG_FIELD = { "zh-TW": "zh_tw" };

    function langField(lang) {
        return LANG_FIELD[lang] || lang;
    }
    function localized(obj, base) {
        if (!obj) return "";
        var langKey = base + "_" + langField(LANG);
        if (obj[langKey] != null) return obj[langKey];
        var order = LANG_FALLBACK[LANG] || LANG_FALLBACK.en;
        var i;
        if (obj[base] != null) {
            if (typeof obj[base] === "object") {
                for (i = 0; i < order.length; i++) {
                    if (obj[base][order[i]]) return obj[base][order[i]];
                }
                return "";
            }
            return obj[base];
        }
        for (i = 0; i < order.length; i++) {
            if (obj[base + "_" + order[i]]) return obj[base + "_" + order[i]];
        }
        return "";
    }

    function optionLabel(option) {
        return localized(option, "label") || String(option && option.id);
    }

    function optionDesc(option) {
        return localized(option, "desc");
    }

    function applyStaticTranslations() {
        document.documentElement.setAttribute("lang", LANG === "zh" ? "zh-CN" : (LANG === "zh-TW" ? "zh-TW" : (LANG === "ja" ? "ja" : "en")));
        document.querySelectorAll("[data-i18n]").forEach(function (node) {
            node.textContent = t(node.getAttribute("data-i18n"));
        });
    }

    var LANG_NAMES = { zh: "中文", en: "English", ja: "日本語", "zh-TW": "繁體中文" };

    function refreshLangToggle(toggleBtn) {
        // Custom dropdown (OS-independent): button shows the CURRENT language.
        var cur = document.getElementById("lang-current");
        if (cur) cur.textContent = LANG_NAMES[LANG] || LANG;
        toggleBtn.title = t("lang_toggle_title");
        document.querySelectorAll("#lang-menu li").forEach(function (li) {
            var selected = li.getAttribute("data-lang") === LANG;
            li.classList.toggle("selected", selected);
            li.setAttribute("aria-selected", selected ? "true" : "false");
        });
    }

    // ---- state -----------------------------------------------------------
    var CAT = null;     // catalogs.json — finite option universe
    var REC = null;     // current recommendation stage
    var STATE = {};
    var EDITING_CUSTOM_CANVAS = false;
    var VISUAL_FIELDS = ["mode", "visual_style", "color", "typography", "icons", "image_strategy"];
    var ACTIVE_DIRECTION = "unrestricted";
    var VISUAL_EDITS = new Set();
    var STAGE = 1;
    var STYLE_FIELDS = ["visual_style", "image_strategy", "mode"];
    var PRESET_FILTERS = {};
    var EDITORS = new Set();
    var OPEN_DRAWERS = new Set();

    var TEMPLATE_KINDS = ["brand", "style", "layout", "deck"];
    var TEMPLATE_OPTIONS = null;
    var TEMPLATE_CANDIDATES = [];
    var TEMPLATE_SELECTED_KEYS = [];
    var TEMPLATE_SELECTIONS = { brand: "", style: "", layout: "", deck: "", explicit: "" };
    var TEMPLATE_MODE = "";
    var REC_ALIASES = {
        icons: {
            line: "tabler-outline",
            filled: "tabler-filled",
            monochrome: "chunk-filled"
        },
        image_usage: {
            search: "web"
        },
        image_ai_path: {
            default: "auto",
            builtin: "host-native"
        }
    };

    // ---- DOM helpers -----------------------------------------------------
    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    }


    function section(host, titleKey) {
        var sec = el("section", "section");
        var head = el("h2", "section-head");
        head.appendChild(el("span", "section-num", String(host.children.length + 1)));
        head.appendChild(el("span", "section-title", t(titleKey)));
        sec.appendChild(head);
        host.appendChild(sec);
        return sec;
    }

    function setting(host, key, titleKey) {
        var row = el("div", "setting");
        row.dataset.field = key;
        var label = el("div", "setting-label", t(titleKey || key));
        label.id = "label-" + key;
        row.setAttribute("role", "group");
        row.setAttribute("aria-labelledby", label.id);
        row.appendChild(label);
        var body = el("div", "setting-content");
        row.appendChild(body);
        host.appendChild(row);
        return body;
    }

    function clearStatus() {
        document.getElementById("confirm-status").textContent = "";
    }

    function markSelected(button, selected) {
        button.classList.toggle("selected", selected);
        button.setAttribute("aria-pressed", String(selected));
    }

    function markChoice(group, id) {
        group.querySelectorAll(".chip").forEach(function (button) {
            markSelected(button, button.dataset.value === id);
        });
    }

    // Suggestions are display data. Only a click enters the normal choice path.
    function suggestion(key) {
        if (visualFieldLocked(key)) return;
        var value = REC.suggestions && REC.suggestions[key];
        if (value === "unrestricted" || (key === "image_usage" && value && value[0] === "unrestricted")) return;
        return value;
    }

    function suggestedIds(key) {
        var entries = suggestion(key) || [];
        if (!Array.isArray(entries)) entries = [entries];
        return new Map(entries.map(function (item) {
            return typeof item === "string" ? [item, ""] : [item.id, localized(item, "note")];
        }));
    }

    function suggestionBadge(host) {
        host.appendChild(el("span", "suggestion-badge", t("suggested")));
    }

    function badgeChoices(group, key) {
        var suggested = suggestedIds(key);
        if (!suggested.size) return;
        group.querySelectorAll(".chip").forEach(function (button) {
            var id = button.dataset.value;
            if (!suggested.has(id)) return;
            suggestionBadge(button);
            if (suggested.get(id)) button.title = suggested.get(id);
        });
    }

    function suggestionHint(host, label, onApply) {
        var button = el("button", "suggestion-hint", label);
        button.type = "button";
        button.addEventListener("click", function () {
            clearStatus();
            onApply();
        });
        host.appendChild(button);
    }

    function suggestionShelf(host) {
        var title = t("suggestion_heading");
        host.appendChild(el("h3", "suggestion-heading", title));
        var grid = el("div", "suggestion-shelf");
        grid.setAttribute("role", "group");
        grid.setAttribute("aria-label", title);
        host.appendChild(grid);
        return grid;
    }

    function choices(host, list, selected, onSelect, disabled) {
        var row = el("div", "chips");
        list.forEach(function (item) {
            var active = Array.isArray(selected) ? selected.includes(item.id) : selected === item.id;
            var button = el("button", "chip" + (active ? " selected" : ""));
            button.type = "button";
            button.dataset.value = item.id;
            button.disabled = !!disabled;
            button.title = disabled ? t("profile_locked") : optionDesc(item);
            button.setAttribute("aria-pressed", String(active));
            button.appendChild(el("span", "chip-text", optionLabel(item)));
            button.addEventListener("click", function () {
                clearStatus();
                onSelect(item.id);
            });
            row.appendChild(button);
        });
        host.appendChild(row);
        return row;
    }

    function selectField(host, key, options, onChange, locked) {
        var slot = el("div", "choice-slot");
        function paint() {
            slot.innerHTML = "";
            var group = choices(slot, options, STATE[key], function (value) {
                STATE[key] = value;
                if (onChange) onChange(value);
                paint();
            }, locked || recommendationFieldLocked(key));
            badgeChoices(group, key);
        }
        paint();
        host.appendChild(slot);
    }

    function drawer(host, key, titleKey, expanded) {
        var details = el("details", "drawer");
        details.dataset.field = key;
        details.open = expanded || OPEN_DRAWERS.has(key);
        details.appendChild(el("summary", "", t(titleKey)));
        details.addEventListener("toggle", function () {
            if (details.open) OPEN_DRAWERS.add(key);
            else OPEN_DRAWERS.delete(key);
        });
        host.appendChild(details);
        return details;
    }

    function inputField(host, key, labelKey, placeholder, rows) {
        var field = el("label", "input-field");
        if (labelKey) field.appendChild(el("span", "subfield-label", t(labelKey)));
        var input = el(rows ? "textarea" : "input", "text-input");
        if (rows) input.rows = rows;
        else input.type = "text";
        input.name = key;
        input.dir = "auto";
        input.placeholder = placeholder ? t(placeholder) : "";
        input.value = STATE[key] || "";
        input.readOnly = recommendationFieldLocked(key);
        input.addEventListener("input", function () {
            STATE[key] = input.value;
            clearStatus();
        });
        field.appendChild(input);
        host.appendChild(field);
        return input;
    }

    // ---- Stage 1 template selection --------------------------------------
    function normalizeTemplateCandidates(raw, source, kind) {
        if (!Array.isArray(raw)) return [];
        return raw.filter(function (candidate) {
            return candidate && candidate.key != null && String(candidate.key).trim();
        }).map(function (candidate) {
            var normalized = Object.assign({}, candidate);
            normalized.key = String(candidate.key);
            normalized.source = source;
            if (kind) normalized.kind = kind;
            return normalized;
        });
    }

    function initTemplateOptions(data) {
        var library = data && data.library && typeof data.library === "object"
            ? data.library : {};
        var defaultMode = data && data.default_mode;
        if (defaultMode !== "free_design" && defaultMode !== "templates") {
            throw new Error("template_options.default_mode must be free_design or templates");
        }
        var normalized = {
            options_sha256: data && data.options_sha256,
            lang: data && data.lang,
            default_mode: defaultMode,
            library: {},
            explicit: [],
            preselected_keys: Array.isArray(data && data.preselected_keys)
                ? data.preselected_keys.map(String) : []
        };
        TEMPLATE_CANDIDATES = [];
        TEMPLATE_KINDS.forEach(function (kind) {
            var candidates = normalizeTemplateCandidates(library[kind], "library", kind);
            normalized.library[kind] = candidates;
            TEMPLATE_CANDIDATES = TEMPLATE_CANDIDATES.concat(candidates);
        });
        normalized.explicit = normalizeTemplateCandidates(data && data.explicit, "explicit", "");
        TEMPLATE_CANDIDATES = TEMPLATE_CANDIDATES.concat(normalized.explicit);
        var candidatesByKey = Object.create(null);
        TEMPLATE_CANDIDATES.forEach(function (candidate) {
            if (candidatesByKey[candidate.key]) {
                throw new Error("Duplicate template option key: " + candidate.key);
            }
            candidatesByKey[candidate.key] = candidate;
        });
        TEMPLATE_SELECTIONS = emptyTemplateSelections();
        normalized.preselected_keys.filter(function (key, index, all) {
            return all.indexOf(key) === index;
        }).forEach(function (key) {
            var candidate = candidatesByKey[key];
            var slot = templateSelectionSlot(candidate);
            if (!candidate || !slot) {
                throw new Error("Invalid preselected template key: " + key);
            }
            if (slot === "explicit") {
                if (TEMPLATE_SELECTIONS.explicit.indexOf(candidate.workspace_root) < 0) {
                    TEMPLATE_SELECTIONS.explicit.push(candidate.workspace_root);
                }
                return;
            }
            if (TEMPLATE_SELECTIONS[slot] && TEMPLATE_SELECTIONS[slot] !== key) {
                throw new Error("Multiple preselected templates for slot: " + slot);
            }
            TEMPLATE_SELECTIONS[slot] = key;
        });
        // Publish options before syncing: expanding an explicit root into its
        // kinds reads TEMPLATE_OPTIONS, so a preselected root would otherwise
        // resolve to zero keys on first load.
        TEMPLATE_OPTIONS = normalized;
        syncTemplateSelectionState();
        TEMPLATE_MODE = normalized.default_mode;
    }

    function emptyTemplateSelections() {
        return { brand: "", style: "", layout: "", deck: "", explicit: [] };
    }

    function templateSelectionSlot(candidate) {
        if (!candidate) return "";
        if (candidate.source === "explicit") return "explicit";
        if (candidate.source === "library" && TEMPLATE_KINDS.indexOf(candidate.kind) >= 0) {
            return candidate.kind;
        }
        return "";
    }

    function templateCandidateByKey(key) {
        key = String(key || "");
        for (var i = 0; i < TEMPLATE_CANDIDATES.length; i += 1) {
            if (TEMPLATE_CANDIDATES[i].key === key) return TEMPLATE_CANDIDATES[i];
        }
        return null;
    }

    function explicitCandidatesForRoot(workspaceRoot) {
        var root = String(workspaceRoot || "");
        if (!root) return [];
        return ((TEMPLATE_OPTIONS && TEMPLATE_OPTIONS.explicit) || [])
            .filter(function (candidate) { return candidate.workspace_root === root; });
    }

    // One supplied path is one workspace, and its kinds compose rather than
    // compete. Selecting that root therefore takes every kind it exposes.
    function explicitRootOptions() {
        var roots = [];
        var seen = Object.create(null);
        ((TEMPLATE_OPTIONS && TEMPLATE_OPTIONS.explicit) || []).forEach(function (candidate) {
            var root = candidate.workspace_root || "";
            if (!root || seen[root]) return;
            seen[root] = true;
            var kinds = explicitCandidatesForRoot(root).map(function (item) {
                return templateKindLabel(item.kind);
            });
            roots.push({
                key: root,
                label: candidate.label || root,
                summary: kinds.join(" + "),
                workspace_root: root
            });
        });
        return roots;
    }

    function syncTemplateSelectionState() {
        TEMPLATE_SELECTED_KEYS = TEMPLATE_KINDS.map(function (kind) {
            return TEMPLATE_SELECTIONS[kind];
        });
        TEMPLATE_SELECTIONS.explicit.forEach(function (root) {
            explicitCandidatesForRoot(root).forEach(function (candidate) {
                TEMPLATE_SELECTED_KEYS.push(candidate.key);
            });
        });
        TEMPLATE_SELECTED_KEYS = TEMPLATE_SELECTED_KEYS.filter(Boolean);
    }

    function templateCandidateTitle(candidate) {
        return localized(candidate, "label") || candidate.label || candidate.id || candidate.key;
    }

    function templateCandidateSummary(candidate) {
        return localized(candidate, "summary") || candidate.summary || "";
    }

    function templateKindLabel(kind) {
        return t("template_kind_" + kind);
    }

    function chooseFreeDesign() {
        TEMPLATE_SELECTIONS = emptyTemplateSelections();
        syncTemplateSelectionState();
        TEMPLATE_MODE = "free_design";
        updateTemplateSelectionControls();
    }

    function chooseTemplateMode() {
        TEMPLATE_MODE = "templates";
        updateTemplateSelectionControls();
    }

    function chooseTemplateForSlot(slot, key) {
        TEMPLATE_SELECTIONS[slot] = String(key || "");
        syncTemplateSelectionState();
        TEMPLATE_MODE = "templates";
        updateTemplateSelectionControls();
    }

    function chooseExplicitTemplateRoot(root, selected) {
        TEMPLATE_SELECTIONS.explicit = TEMPLATE_SELECTIONS.explicit.filter(function (value) {
            return value !== root;
        });
        if (selected) TEMPLATE_SELECTIONS.explicit.push(root);
        syncTemplateSelectionState();
        TEMPLATE_MODE = "templates";
        updateTemplateSelectionControls();
    }

    function templateOptionTitle(candidate) {
        var details = [];
        var summary = templateCandidateSummary(candidate);
        if (summary) details.push(summary);
        if (candidate.workspace_root) details.push(candidate.workspace_root);
        return details.join(" · ");
    }

    function renderTemplateSelectField(slot, label, candidates) {
        var field = el("div", "template-select-field template-select-field-" + slot);
        var selectId = "template-select-" + slot;
        var fieldLabel = el("label", "template-select-label", label);
        fieldLabel.setAttribute("for", selectId);
        field.appendChild(fieldLabel);

        var select = el("select", "template-select");
        select.id = selectId;
        select.setAttribute("data-template-slot", slot);
        var none = el("option", "", t("template_select_none"));
        none.value = "";
        select.appendChild(none);
        candidates.forEach(function (candidate) {
            var option = el("option", "", templateCandidateTitle(candidate));
            option.value = candidate.key;
            var title = templateOptionTitle(candidate);
            if (title) option.title = title;
            select.appendChild(option);
        });
        select.value = TEMPLATE_SELECTIONS[slot] || "";
        select.disabled = !candidates.length;
        select.addEventListener("change", function () {
            chooseTemplateForSlot(slot, select.value);
        });
        field.appendChild(select);

        return field;
    }

    function renderExplicitTemplateChoices() {
        var field = el("div", "template-select-field template-select-field-explicit");
        field.appendChild(el("div", "template-select-label", t("template_source_explicit")));
        var roots = explicitRootOptions();
        field.appendChild(el("div", "template-select-help",
            roots.length ? t("template_explicit_hint") : t("template_none_explicit")));
        roots.forEach(function (candidate) {
            var label = el("label", "template-select-help");
            var checkbox = el("input", "template-explicit-choice");
            checkbox.type = "checkbox";
            checkbox.value = candidate.workspace_root;
            checkbox.checked = TEMPLATE_SELECTIONS.explicit.indexOf(checkbox.value) >= 0;
            checkbox.addEventListener("change", function () {
                chooseExplicitTemplateRoot(checkbox.value, checkbox.checked);
            });
            label.appendChild(checkbox);
            label.appendChild(el("span", "", templateCandidateTitle(candidate) + " · " + candidate.summary));
            label.appendChild(el("code", "template-selected-path-value", candidate.workspace_root));
            field.appendChild(label);
        });
        return field;
    }

    function renderTemplateModeChoice(id, mode, titleKey, descKey, onSelect) {
        var selected = TEMPLATE_MODE === mode;
        var choice = el("button", "template-mode-choice" + (selected ? " selected" : ""));
        choice.id = id;
        choice.type = "button";
        choice.setAttribute("aria-pressed", selected ? "true" : "false");
        choice.appendChild(el("span", "template-choice-radio"));
        var copy = el("span", "template-choice-copy");
        copy.appendChild(el("span", "template-choice-title", t(titleKey)));
        copy.appendChild(el("span", "template-choice-desc", t(descKey)));
        choice.appendChild(copy);
        choice.addEventListener("click", onSelect);
        return choice;
    }

    function renderTemplateSelection(host) {
        if (!TEMPLATE_OPTIONS) return;
        var sec = section(host, "sec_template_choice");
        var choices = el("div", "template-mode-choices");
        choices.appendChild(renderTemplateModeChoice(
            "template-free-choice", "free_design", "template_free_title",
            "template_free_desc", chooseFreeDesign
        ));
        var useChoice = renderTemplateModeChoice(
            "template-use-choice", "templates", "template_use_title",
            "template_use_desc", chooseTemplateMode
        );
        useChoice.setAttribute("aria-controls", "template-selector-panel");
        choices.appendChild(useChoice);
        sec.appendChild(choices);

        var panel = el("div", "template-selector-panel");
        panel.id = "template-selector-panel";
        panel.appendChild(el("div", "template-selector-hint", t("template_library_hint")));
        var grid = el("div", "template-select-grid");
        TEMPLATE_KINDS.forEach(function (kind) {
            var candidates = TEMPLATE_OPTIONS.library[kind] || [];
            grid.appendChild(renderTemplateSelectField(kind, templateKindLabel(kind), candidates));
        });
        grid.appendChild(renderExplicitTemplateChoices());
        panel.appendChild(grid);
        sec.appendChild(panel);
        inputField(sec, "reference_doc", "reference_doc", "reference_placeholder");
        updateTemplateSelectionControls();
    }

    function updateTemplateSelectionControls() {
        var freeChoice = document.getElementById("template-free-choice");
        var useChoice = document.getElementById("template-use-choice");
        var selectorPanel = document.getElementById("template-selector-panel");
        var freeSelected = TEMPLATE_MODE === "free_design";
        var templatesSelected = TEMPLATE_MODE === "templates";
        if (freeChoice) {
            freeChoice.classList.toggle("selected", freeSelected);
            freeChoice.setAttribute("aria-pressed", freeSelected ? "true" : "false");
        }
        if (useChoice) {
            useChoice.classList.toggle("selected", templatesSelected);
            useChoice.setAttribute("aria-pressed", templatesSelected ? "true" : "false");
            useChoice.setAttribute("aria-expanded", templatesSelected ? "true" : "false");
        }
        if (selectorPanel) selectorPanel.hidden = !templatesSelected;
        TEMPLATE_KINDS.forEach(function (slot) {
            var select = document.getElementById("template-select-" + slot);
            if (select) select.value = TEMPLATE_SELECTIONS[slot] || "";
        });
        document.querySelectorAll(".template-explicit-choice").forEach(function (checkbox) {
            checkbox.checked = TEMPLATE_SELECTIONS.explicit.indexOf(checkbox.value) >= 0;
        });
        var status = document.getElementById("confirm-status");
        if (status) status.textContent = "";
    }

    function normalizeRecId(field, value) {
        if (Array.isArray(value)) return normalizeRecId(field, value[0]);
        if (value == null || value === "") return value;
        var aliases = REC_ALIASES[field] || {};
        return aliases[value] || value;
    }

    function normalizeRecIds(field, value) {
        if (Array.isArray(value)) {
            return value.map(function (item) { return normalizeRecId(field, item); })
                .filter(function (item, idx, arr) { return item && arr.indexOf(item) === idx; });
        }
        var normalized = normalizeRecId(field, value);
        return normalized ? [normalized] : [];
    }

    function recValue(key) {
        if (recommendationFieldLocked(key)) return REC[key].value;
        var recommend = REC.recommend || {};
        if (key in recommend) return recommend[key];
        var field = REC[key];
        return field && typeof field === "object" && !Array.isArray(field) ? field.value : field;
    }

    function booleanRecommendation(field, fallback) {
        if (!REC || !Object.prototype.hasOwnProperty.call(REC, field)) return fallback;
        var spec = REC[field];
        var value = spec && typeof spec === "object" ? spec.value : spec;
        return typeof value === "boolean" ? value : fallback;
    }

    function recommendationFieldLocked(field) {
        return !!(REC && REC[field] && typeof REC[field] === "object" && REC[field].locked === true);
    }

    function normPalette(c) {
        function read(src, keys) {
            if (!src) return undefined;
            for (var i = 0; i < keys.length; i += 1) {
                if (src[keys[i]] != null) return src[keys[i]];
            }
            return undefined;
        }
        function collect(src) {
            return {
                background: read(src, ["background", "bg"]),
                secondary_bg: read(src, ["secondary_bg", "secondary_background", "card_bg", "card_background"]),
                primary: read(src, ["primary"]),
                accent: read(src, ["accent"]),
                secondary_accent: read(src, ["secondary_accent", "secondary"]),
                body_text: read(src, ["body_text", "text"])
            };
        }
        if (c && c.palette) {
            return collect(c.palette);
        }
        if (!c) return {};
        return collect(c);
    }

    function recommendationLanguage() {
        // `lang` controls the Confirm UI language; it is not evidence of the
        // deck's content language. New staged files carry `primary_language`.
        var raw = REC && (REC.primary_language || REC.content_language || REC.language);
        if (raw && typeof raw === "object") {
            raw = raw.value || raw.id || raw.code || "";
        }
        // The API is the single normalizer; the browser consumes its canonical
        // value instead of maintaining a second alias table.
        return String(raw || "und").trim().replace(/_/g, "-");
    }

    function isEnglishProject() {
        return /^en(?:-|$)/i.test(recommendationLanguage());
    }

    function stringList(value) {
        if (Array.isArray(value)) return value.map(String);
        if (value == null || value === "") return [];
        return [String(value)];
    }

    function normalizedFontToken(value) {
        return String(value || "").trim().toLowerCase().replace(/[_\s]+/g, "-");
    }

    function fontScriptTokens(language) {
        var parts = normalizedFontToken(language).split("-");
        var base = parts[0];
        if (!base || base === "und") return [];
        var explicitScript = parts.filter(function (part) {
            return /^[a-z]{4}$/.test(part);
        })[0];
        if (explicitScript) return [explicitScript];
        if (base === "en") return ["latin", "latn", "english"];
        if (base === "zh") {
            if (parts.indexOf("cn") >= 0 || parts.indexOf("sg") >= 0) {
                return ["han", "hans", "cjk", "chinese", "zh"];
            }
            if (parts.indexOf("tw") >= 0 || parts.indexOf("hk") >= 0 ||
                    parts.indexOf("mo") >= 0) {
                return ["han", "hant", "cjk", "chinese", "zh"];
            }
            return ["han", "hans", "cjk", "chinese", "zh"];
        }
        if (base === "ja") return ["han", "jpan", "kana", "hiragana", "katakana", "cjk", "japanese", "ja"];
        if (base === "ko") return ["hang", "hangul", "kore", "han", "cjk", "korean", "ko"];
        if (["ru", "uk", "bg", "sr", "mk"].indexOf(base) >= 0) return ["cyrl", "cyrillic"];
        if (["ar", "fa", "ur"].indexOf(base) >= 0) return ["arab", "arabic"];
        if (base === "he" || base === "iw") return ["hebr", "hebrew"];
        if (base === "el") return ["grek", "greek"];
        if (base === "th") return ["thai"];
        if (base === "hi" || base === "mr" || base === "ne") return ["deva", "devanagari"];
        // Most remaining presentation locales use Latin script. Locale metadata
        // still wins before this fallback.
        return ["latin", "latn"];
    }

    function fontSupportsLanguage(font, language) {
        var target = normalizedFontToken(language);
        var targetBase = target.split("-")[0];
        var locales = stringList(font && font.locales).map(normalizedFontToken);
        if (locales.some(function (locale) {
            return locale === "*" || locale === target ||
                (target !== targetBase && locale === targetBase);
        })) return true;

        var supportedScripts = stringList(font && font.scripts).map(normalizedFontToken);
        var wantedScripts = fontScriptTokens(language);
        if (supportedScripts.some(function (script) {
            return wantedScripts.indexOf(script) >= 0;
        })) return true;

        // A catalog entry without language metadata remains usable. Once either
        // metadata field is present, filtering follows it.
        return !locales.length && !supportedScripts.length;
    }

    function fontCatalogEntries(field) {
        var fonts = (CAT && Array.isArray(CAT.fonts)) ? CAT.fonts : [];
        var language = field === "english" ? "en" : recommendationLanguage();
        if (field === "primary" && language === "und") {
            return fonts.filter(function (font) { return font && font.id; });
        }
        var matching = fonts.filter(function (font) {
            return font && font.id && fontSupportsLanguage(font, language);
        });
        return matching;
    }

    function findFontCatalogEntry(id) {
        var fonts = (CAT && Array.isArray(CAT.fonts)) ? CAT.fonts : [];
        var target = String(id || "").trim().toLowerCase();
        for (var i = 0; i < fonts.length; i += 1) {
            if (String(fonts[i].id || "").trim().toLowerCase() === target) return fonts[i];
        }
        return null;
    }

    function derivedFontCss(font) {
        var primary = findFontCatalogEntry(font && font.primary);
        return String((primary && primary.css) || "sans-serif").trim() ||
            "sans-serif";
    }

    function normalizedFontRole(font, samples) {
        font = (font && typeof font === "object") ? Object.assign({}, font) : {};
        samples = samples || {};
        var primary = font.primary;
        var english = font.english;
        if (isEnglishProject()) {
            primary = primary || font.latin || font.cjk || "";
            english = "";
        } else {
            primary = primary || font.cjk || "";
            english = english || font.latin || "";
        }
        font.primary = primary;
        if (isEnglishProject()) delete font.english;
        else font.english = english;
        font.sample_primary = font.sample_primary ||
            (isEnglishProject() ? font.sample_latin : font.sample_cjk) ||
            samples.primary || "";
        if (isEnglishProject()) {
            delete font.sample_english;
        } else {
            font.sample_english = font.sample_english || font.sample_latin ||
                samples.english || "";
        }
        delete font.cjk;
        delete font.latin;
        delete font.sample_cjk;
        delete font.sample_latin;
        if (!String(font.css || "").trim()) font.css = derivedFontCss(font);
        return font;
    }

    function normTypography(c) {
        c = c || {};
        var normalized = Object.assign({}, c);
        var objectShape = c.heading && typeof c.heading === "object" &&
            c.body && typeof c.body === "object";
        var heading = objectShape ? c.heading : {
            primary: isEnglishProject() ? (c.heading_latin || c.heading || "") : (c.heading || ""),
            english: isEnglishProject() ? "" : (c.heading_latin || ""),
            css: c.heading_css || ""
        };
        var body = objectShape ? c.body : {
            primary: isEnglishProject() ? (c.body_latin || c.body || "") : (c.body || ""),
            english: isEnglishProject() ? "" : (c.body_latin || ""),
            css: c.body_css || ""
        };
        normalized.name = c.name || "";
        normalized.note = c.note || "";
        normalized.custom = c.custom || "";
        normalized.body_size = typographyBodySize(c);
        normalized.heading = normalizedFontRole(heading, {
            primary: isEnglishProject()
                ? (c.sample_heading_latin || c.sample_heading || "")
                : (c.sample_heading || ""),
            english: c.sample_heading_latin || ""
        });
        normalized.body = normalizedFontRole(body, {
            primary: isEnglishProject()
                ? (c.sample_body_latin || c.sample_body || "")
                : (c.sample_body || ""),
            english: c.sample_body_latin || ""
        });
        delete normalized.heading_latin;
        delete normalized.body_latin;
        delete normalized.heading_css;
        delete normalized.body_css;
        delete normalized.sample_heading;
        delete normalized.sample_heading_latin;
        delete normalized.sample_body;
        delete normalized.sample_body_latin;
        return normalized;
    }

    function typographyBodySize(c) {
        c = c || {};
        var value = c.body_size || c.body_baseline || c.body_px ||
            (c.sizes && c.sizes.body) ||
            (c.size && c.size.body) ||
            (c.body && typeof c.body === "object" && (c.body.size || c.body.font_size));
        return value == null ? "" : String(value).replace(/px$/i, "");
    }

    function designDirectionSpec() {
        return (REC && REC.design_directions) ||
            (REC && REC.design && REC.design.directions) ||
            {};
    }

    function designDirectionCandidates() {
        var spec = designDirectionSpec();
        return spec.candidates || spec.options || [];
    }

    function selectedDesignDirectionIndex() {
        var candidates = designDirectionCandidates();
        if (!candidates.length) return "unrestricted";
        if (designDirectionSpec().selected === "unrestricted") return "unrestricted";
        var selected = Number(designDirectionSpec().selected);
        if (!isFinite(selected) || selected < 0) selected = 0;
        return Math.min(Math.floor(selected), Math.max(candidates.length - 1, 0));
    }

    function directionBehavior(candidate, field) {
        return String(localized(candidate, field + "_behavior") ||
            (candidate && candidate[field + "_behavior"]) || "");
    }

    function componentCandidates(key) {
        var spec = REC[key] || {};
        var direct = spec.candidates || spec.options;
        if (!Array.isArray(direct)) direct = [];
        if (direct.length) return direct;
        return designDirectionCandidates().map(function (candidate) {
            return candidate && candidate[key];
        }).filter(Boolean);
    }

    function normalizedImageStrategy(candidate) {
        candidate = candidate || {};
        var out = {
            name: localized(candidate, "name") || candidate.name || "",
            rendering: candidate.rendering || "",
            visual: localized(candidate, "visual") || "",
            mood: localized(candidate, "mood") || ""
        };
        var behavior = localized(candidate, "behavior") || candidate.behavior || candidate.custom || "";
        if (behavior) out.behavior = behavior;
        return out;
    }

    function visualFieldLocked(field) {
        return recommendationFieldLocked(field) ||
            ((field === "mode" || field === "visual_style") && recommendationFieldLocked(field + "_behavior"));
    }

    function visualFieldFree(field) {
        return ACTIVE_DIRECTION === "unrestricted" && !visualFieldLocked(field) && !VISUAL_EDITS.has(field);
    }

    function restoreVisualLocks(target) {
        VISUAL_FIELDS.concat(["mode_behavior", "visual_style_behavior"]).forEach(function (field) {
            if (recommendationFieldLocked(field)) {
                target[field] = JSON.parse(JSON.stringify(REC[field].value));
            }
        });
    }

    // ---- Stage 1 ----------------------------------------------------------
    var CONTRACT_FIELDS = [
        "audience", "communication_intent", "audience_outcome", "core_message",
        "delivery_context", "artifact_afterlife", "content_divergence", "reference_doc"
    ];

    function canvasPreset(id) {
        return CAT.canvas.find(function (item) { return item.id === id; });
    }

    // Aliases take precedence over sizes, especially "16x10".
    function normalizeCanvas(value) {
        if (typeof value !== "string") return null;
        var key = value.trim().toLowerCase();
        var aliases = CAT.canvas_aliases || {};
        if (Object.prototype.hasOwnProperty.call(aliases, key)) key = aliases[key];
        if (!key || canvasPreset(key)) return key;
        var size = /^([0-9]{2,4})[ \t]*[x×][ \t]*([0-9]{2,4})$/.exec(key);
        if (!size) return null;
        var width = Number(size[1]), height = Number(size[2]);
        if (width < 96 || width > 5376 || height < 96 || height > 5376) return null;
        return width + "x" + height;
    }

    function initStage1State() {
        STATE.primary_language = recommendationLanguage();
        if (STATE.primary_language === "und") STATE.primary_language = "";
        var canvas = recValue("canvas");
        STATE.canvas = normalizeCanvas(canvas === undefined ? "ppt169" : canvas);
        EDITING_CUSTOM_CANVAS = STATE.canvas !== "" && !canvasPreset(STATE.canvas);
        CONTRACT_FIELDS.forEach(function (key) {
            STATE[key] = (REC[key] && REC[key].value) || "";
        });
    }

    function renderCanvas(host) {
        var sec = section(host, "sec_canvas");
        var grid = el("div", "contract-grid");
        var field = el("label", "input-field");
        field.appendChild(el("span", "subfield-label", t("canvas")));
        var select = el("select", "text-input");
        select.name = "canvas";
        select.disabled = recommendationFieldLocked("canvas");
        function addOption(parent, item) {
            var label = optionLabel(item) + (item.dim ? " · " + item.dim : "");
            var option = el("option", "", label);
            option.value = item.id;
            parent.appendChild(option);
        }
        addOption(select, {id: "", label: unrestrictedLabel()});
        var grouped = new Set();
        (CAT.canvas_groups || []).forEach(function (group) {
            var optgroup = el("optgroup");
            optgroup.label = localized(group, "group");
            group.ids.forEach(function (id) {
                var item = canvasPreset(id);
                if (!item) return;
                addOption(optgroup, item);
                grouped.add(id);
            });
            if (optgroup.children.length) select.appendChild(optgroup);
        });
        CAT.canvas.forEach(function (item) {
            if (!grouped.has(item.id)) addOption(select, item);
        });
        addOption(select, {id: "custom", label: t("custom_canvas")});
        select.value = EDITING_CUSTOM_CANVAS ? "custom" : STATE.canvas;
        field.appendChild(select);
        var hint = el("span", "toggle-desc canvas-use");
        hint.id = "canvas-use";
        hint.setAttribute("aria-live", "polite");
        select.setAttribute("aria-describedby", hint.id);
        field.appendChild(hint);
        var scale = el("span", "toggle-desc canvas-print-scale", localized(CAT.canvas_print_scale, "desc"));
        field.appendChild(scale);
        function updateHint() {
            hint.textContent = localized(canvasPreset(select.value), "use");
            hint.hidden = !hint.textContent;
            scale.hidden = !CAT.canvas_print_scale || !CAT.canvas_print_scale.ids.includes(select.value);
        }
        updateHint();
        var custom = el("input", "text-input");
        custom.readOnly = select.disabled;
        custom.placeholder = "1280 × 720";
        custom.setAttribute("aria-label", t("custom_canvas"));
        custom.hidden = select.value !== "custom";
        custom.value = custom.hidden ? "" : STATE.canvas || "";
        custom.addEventListener("input", function () {
            STATE.canvas = custom.value;
            clearStatus();
        });
        select.addEventListener("change", function () {
            EDITING_CUSTOM_CANVAS = select.value === "custom";
            custom.hidden = !EDITING_CUSTOM_CANVAS;
            STATE.canvas = custom.hidden ? select.value : custom.value;
            updateHint();
            clearStatus();
            if (!custom.hidden) custom.focus();
        });
        field.appendChild(custom);
        grid.appendChild(field);
        inputField(grid, "primary_language", "primary_language", "zh-CN / en-US / ja-JP");
        sec.appendChild(grid);
    }

    function renderCommunication(host) {
        var sec = section(host, "sec_communication");
        var grid = el("div", "contract-grid");
        inputField(grid, "audience", "sec_audience", "placeholder_audience", 2);
        inputField(grid, "communication_intent", "communication_intent", "placeholder_communication_intent", 2);
        inputField(grid, "audience_outcome", "audience_outcome", "placeholder_audience_outcome", 2);
        inputField(grid, "core_message", "core_message", "placeholder_core_message", 2);
        inputField(grid, "delivery_context", "delivery_context", "placeholder_delivery_context", 2);
        inputField(grid, "artifact_afterlife", "artifact_afterlife", "placeholder_artifact_afterlife", 2);
        sec.appendChild(grid);
        inputField(sec, "content_divergence", "sub_divergence", "placeholder_divergence", 2);
        if (recommendationFieldLocked("content_divergence")) {
            sec.appendChild(el("div", "toggle-desc", t("content_divergence_locked_hint")));
        }
    }

    // ---- Stage 2 common constraints --------------------------------------
    function unrestrictedLabel() {
        return optionLabel(CAT.design_direction_mode[0]);
    }

    function renderPages(host) {
        var body = setting(host, "page_count", "sec_pages");
        var locked = recommendationFieldLocked("page_count");
        var count = suggestion("page_count");
        function paint() {
            var free = STATE.page_count === "unrestricted";
            body.innerHTML = "";
            choices(body, CAT.page_count, free ? "unrestricted" : "specified", function (id) {
                if (free === (id === "unrestricted")) return;
                STATE.page_count = free ? "" : "unrestricted";
                paint();
                if (free) body.querySelector("input").focus();
            }, locked);
            if (!free) {
                var input = inputField(body, "page_count", null, "placeholder_pages");
                input.setAttribute("aria-label", t("sec_pages"));
            }
            if (count) {
                var label = t("suggested_pages").replace("{count}", String(count).replace("-", "–"));
                suggestionHint(body, label, function () {
                    STATE.page_count = String(count);
                    paint();
                    body.querySelector("input").focus();
                });
            }
        }
        paint();
    }

    function exclusiveSource(id) {
        return id === "none" || id === "unrestricted";
    }

    function renderImages(host) {
        var body = setting(host, "image_usage", "sec_images");
        var sources = suggestion("image_usage");
        function paint() {
            body.innerHTML = "";
            var current = STATE.image_usage;
            var chips = choices(body, CAT.image_usage, current, function (id) {
                var next = current.filter(function (item) { return !exclusiveSource(item) && item !== id; });
                if (exclusiveSource(id)) next = [id];
                else if (!current.includes(id)) next.push(id);
                STATE.image_usage = next.length ? next : ["unrestricted"];
                renderAll();
            }, recommendationFieldLocked("image_usage"));
            if (sources && sources.length) {
                var labels = sources.map(function (id) {
                    return optionLabel(CAT.image_usage.find(function (item) { return item.id === id; }));
                });
                suggestionHint(chips, t("suggested") + " · " + labels.join(" + "), function () {
                    STATE.image_usage = sources.slice();
                    renderAll();
                });
            }
            if (current.includes("none")) return;
            var ai = current.includes("ai");
            var path = ai || current.includes("unrestricted");
            var advanced = drawer(body, "image_options", path ? "image_settings" : "image_usage_notes",
                ai || !!STATE.image_notes || (path && STATE.image_ai_path !== "auto"));
            if (path) {
                advanced.appendChild(el("div", "subfield-label", t("image_ai_path")));
                selectField(advanced, "image_ai_path", CAT.image_ai_path);
            }
            inputField(advanced, "image_notes", "image_usage_notes", "image_usage_notes_placeholder", 2);
        }
        paint();
    }

    function renderCommon(host) {
        var sec = section(host, "sec_common");
        if (STATE.reference_doc) {
            var badge = el("div", "reference-badge", t("reference_linked"));
            badge.appendChild(el("code", "", STATE.reference_doc));
            sec.appendChild(badge);
        }
        inputField(sec, "custom_requirements", "custom_requirements", "requirements_placeholder", 3);
        if (REC.template_application) {
            inputField(sec, "template_application", "sec_template_application", "placeholder_template_application", 3);
        }
        renderPages(sec);
        renderImages(sec);
        selectField(setting(sec, "delivery_purpose"), "delivery_purpose", CAT.delivery_purpose, function () {
            if (STATE.typography) syncUnpinnedTypographySizes(true);
        });
    }

    // ---- Optional visual controls ----------------------------------------
    // An open editor has no effect on a receipt until it contains a choice.
    function resetField(field) {
        if (visualFieldLocked(field)) return;
        VISUAL_EDITS.delete(field);
        delete STATE[field];
        if (field === "mode" || field === "visual_style") delete STATE[field + "_behavior"];
        if (field === "typography") {
            resetTypographySizeOverrides();
            refreshSizeInputs = function () {};
        }
    }

    function applyDesignDirection(index) {
        ACTIVE_DIRECTION = index;
        EDITORS.clear();
        PRESET_FILTERS = {};
        VISUAL_FIELDS.forEach(resetField);
        var candidate = designDirectionCandidates()[index];
        if (candidate) {
            STATE.color = { name: localized(candidate.color, "name"), palette: normPalette(candidate.color) };
            STATE.typography = normTypography(candidate.typography);
            STATE.typography.sizes = Object.assign({}, STATE.typography.sizes);
            STATE.icons = normalizeRecId("icons", candidate.icons);
            STATE.mode = candidate.mode;
            STATE.mode_behavior = directionBehavior(candidate, "mode");
            STATE.visual_style = candidate.visual_style;
            STATE.visual_style_behavior = directionBehavior(candidate, "visual_style");
            STATE.image_strategy = normalizedImageStrategy(candidate.image_strategy);
            syncUnpinnedTypographySizes(false);
            ["color", "typography", "icons"].forEach(function (key) { EDITORS.add(key); });
        }
        restoreVisualLocks(STATE);
    }

    function renderDesignDirections(host) {
        var row = setting(host, "design_directions", "sec_design_directions");
        var locked = recommendationFieldLocked("design_directions");
        var candidates = designDirectionCandidates();
        var grid = el("div", "color-grid");
        function card(index, title, candidate) {
            var active = ACTIVE_DIRECTION === index;
            var button = el("button", "design-direction-card" + (active ? " selected" : ""), title);
            button.type = "button";
            button.disabled = locked && !active;
            button.setAttribute("aria-pressed", String(active));
            if (candidate) {
                button.appendChild(colorStrip(normPalette(candidate.color)));
                button.appendChild(el("span", "color-note",
                    localized(candidate, "note") || directionBehavior(candidate, "visual_style")));
            }
            button.addEventListener("click", function () {
                if (active) return;
                applyDesignDirection(index);
                renderAll();
            });
            grid.appendChild(button);
        }
        card("unrestricted", unrestrictedLabel());
        candidates.forEach(function (candidate, index) {
            card(index, localized(candidate, "name"), candidate);
        });
        row.appendChild(grid);
        if (ACTIVE_DIRECTION !== "unrestricted") {
            var reset = el("button", "direction-reset-button", t("direction_restore"));
            reset.type = "button";
            reset.addEventListener("click", function () {
                applyDesignDirection(ACTIVE_DIRECTION);
                renderAll();
            });
            row.appendChild(reset);
        }
    }

    function releaseVisualField(key) {
        // Releasing one field of a legacy direction keeps the other five choices.
        if (ACTIVE_DIRECTION !== "unrestricted") {
            ACTIVE_DIRECTION = "unrestricted";
            VISUAL_FIELDS.forEach(function (field) { VISUAL_EDITS.add(field); });
        }
        EDITORS.delete(key);
        delete PRESET_FILTERS[key];
        resetField(key);
    }

    function selectedPreset(key) {
        return key === "image_strategy" ? (STATE[key] || {}).rendering : STATE[key];
    }

    function choosePreset(key, id, candidate) {
        resetField(key);
        VISUAL_EDITS.add(key);
        if (key === "image_strategy") {
            STATE[key] = candidate ? normalizedImageStrategy(candidate.image_strategy) : { rendering: id };
        } else {
            STATE[key] = id;
            if (id === "custom") STATE[key + "_behavior"] = directionBehavior(candidate, key);
        }
    }

    function renderCustomStyle(host, key, label, locked) {
        var image = key === "image_strategy";
        var input = el("textarea", "text-input");
        input.rows = 2;
        input.name = image ? key : key + "_behavior";
        input.dir = "auto";
        input.setAttribute("aria-label", t(label) + " · " + t("preset_custom"));
        input.placeholder = t(image ? "image_strategy_custom_placeholder" : key + "_behavior_placeholder");
        input.readOnly = locked;
        input.value = image ? (STATE[key].behavior || STATE[key].custom || "") : (STATE[input.name] || "");
        input.addEventListener("input", function () {
            clearStatus();
            if (image) STATE[key] = {rendering: "custom", behavior: input.value};
            else STATE[input.name] = input.value;
        });
        host.appendChild(input);
        return input;
    }

    function imageStyleNote() {
        if (STATE.image_usage.includes("none")) return t("rendering_disabled");
        if (STATE.image_usage.includes("unrestricted")) return t("rendering_optional");
        return STATE.image_usage.includes("ai") ? "" : t("rendering_inactive");
    }

    function visualSummary(key, presets) {
        var value = STATE[key];
        if (key === "color") return value.name === "custom" ? t("preset_custom") : value.name;
        if (key === "typography") {
            var fonts = new Set([value.heading.primary, value.body.primary]);
            return Array.from(fonts).join(" · ");
        }
        var id = selectedPreset(key);
        if (id === "custom") return "";
        var match = (presets || CAT.icons).find(function (item) { return item.id === id; });
        return match ? optionLabel(match) : id;
    }

    function visualEditor(host, key, title, render, groups) {
        var panel = el("div", "visual-panel");
        host.appendChild(panel);
        var presets = groups && groups.flatMap(function (group) { return group.items; });
        var locked = visualFieldLocked(key) ||
            (ACTIVE_DIRECTION !== "unrestricted" && recommendationFieldLocked("design_directions"));
        var disabled = key === "image_strategy" && STATE.image_usage.includes("none");
        var options = [
            {id: "unrestricted", label: unrestrictedLabel()},
            {id: "browse", label: presets ? t("browse_presets").replace("{count}", presets.length) : t("browse")}
        ];
        if (presets) options.push({id: "custom", label: t("preset_custom")});

        function paint(focus) {
            panel.innerHTML = "";
            var row = setting(panel, key, title);
            var open = !disabled && (EDITORS.has(key) || (locked && !presets));
            var current = presets && selectedPreset(key);
            var controls = choices(row, options, null, function (id) {
                if (id === "unrestricted") {
                    var wasDirection = ACTIVE_DIRECTION !== "unrestricted";
                    releaseVisualField(key);
                    if (wasDirection) return renderAll();
                } else if (id === "custom") {
                    if (current !== id) choosePreset(key, id);
                    EDITORS.delete(key);
                } else if (open) EDITORS.delete(key);
                else EDITORS.add(key);
                paint(id);
            }, locked);
            var clear = controls.children[0], browse = controls.children[1], custom = controls.children[2];
            browse.setAttribute("aria-expanded", String(open));
            browse.removeAttribute("aria-pressed");
            if (disabled) {
                browse.disabled = custom.disabled = true;
                clear.disabled = locked || visualFieldFree(key);
            }
            var summary = el("span", "visual-choice");
            controls.appendChild(summary);
            function refresh() {
                var free = visualFieldFree(key);
                markSelected(clear, free);
                if (custom) markSelected(custom, current === "custom");
                summary.textContent = free ? "" : visualSummary(key, presets);
            }
            if (locked) row.appendChild(el("span", "lock-note", t("profile_locked")));
            var note = key === "image_strategy" && imageStyleNote();
            if (note) row.appendChild(el("span", "toggle-desc", note));
            var input;
            if (current === "custom") input = renderCustomStyle(row, key, title, locked || disabled);
            if (open) {
                var body = el("div", "visual-editor");
                body.dataset.field = key;
                body.inert = locked;
                body.id = "picker-" + key;
                body.setAttribute("role", "group");
                body.setAttribute("aria-labelledby", "label-" + key);
                browse.setAttribute("aria-controls", body.id);
                if (presets) {
                    renderPresets(body, key, groups, function (id, candidate) {
                        choosePreset(key, id, candidate);
                        EDITORS.delete(key);
                        paint("browse");
                    });
                } else render(body, refresh);
                panel.appendChild(body);
            }
            refresh();
            if (focus === "custom") input.focus();
            else if (focus) (focus === "browse" ? browse : clear).focus();
        }
        paint();
    }

    function renderVisual(host) {
        var sec = section(host, "sec_visual");
        if (designDirectionCandidates().length) renderDesignDirections(sec);
        visualEditor(sec, "color", "sec_color", renderColor);
        visualEditor(sec, "typography", "sec_type", renderTypography);
        visualEditor(sec, "icons", "sec_icons", renderIcons);
        visualEditor(sec, "visual_style", "sub_visual", null, CAT.visual_styles);
        visualEditor(sec, "image_strategy", "image_strategy", null, CAT.image_renderings);
        visualEditor(sec, "mode", "sec_narrative", null, [{items: CAT.modes}]);
    }

    var iconPreviews;
    function renderIcons(host, refresh) {
        if (!iconPreviews) {
            iconPreviews = fetchJson("/api/icon-previews", "icon previews").catch(function () {
                iconPreviews = null;  // Keep text choices available and retry on the next open.
                return {};
            });
        }
        var grid = choices(host, CAT.icons, STATE.icons, function (id) {
            STATE.icons = id;
            VISUAL_EDITS.add("icons");
            markChoice(grid, id);
            refresh();
        });
        grid.classList.add("icon-grid");
        badgeChoices(grid, "icons");
        iconPreviews.then(function (samples) {
            CAT.icons.forEach(function (item, index) {
                var preview = el("span", "icon-samples", item.id === "emoji" ? "🏠 📈 👥 💡" : "");
                preview.setAttribute("aria-hidden", "true");
                (samples[item.id] || []).forEach(function (sample) {
                    var icon = el("img");
                    icon.alt = "";
                    icon.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(sample.svg);
                    preview.appendChild(icon);
                });
                if (item.id !== "none") grid.children[index].appendChild(preview);
            });
        });
    }

    function showPresetPreview(item) {
        var dialog = document.getElementById("preset-preview");
        var image = document.getElementById("preset-image");
        image.src = item.preview;
        image.alt = optionDesc(item);
        document.getElementById("preset-title").textContent = optionLabel(item);
        dialog.showModal();
    }

    // Modes describe a sequence, so their shelf thumbnails sketch the structure.
    function modeThumbnail(id) {
        var paths = {
            pyramid: "M71 18h18M56 33h48M41 48h78",
            narrative: "M26 47C57 47 59 15 86 15S109 37 134 37",
            instructional: "M26 47H62V32H98V17H134",
            showcase: "M32 14H84V50H32ZM101 22H128M101 38H119",
            briefing: "M36 16h2m15 0h71M36 32h2m15 0h71M36 48h2m15 0h71"
        };
        if (!paths[id]) return "";
        return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 64">' +
            '<path fill="none" stroke="#665ad6" stroke-width="7" stroke-linecap="round" ' +
            'stroke-linejoin="round" d="' + paths[id] + '"/></svg>'
        );
    }

    function presetCard(item, key, onChoose, suggested, note) {
        var tile = el("div", "preset-tile");
        var selected = selectedPreset(key) === item.id;
        var card = el("button", "preset-card" + (selected ? " selected" : ""));
        card.type = "button";
        card.dataset.value = item.id;
        card.setAttribute("aria-pressed", String(selected));
        card.addEventListener("click", function () {
            clearStatus();
            onChoose(item.id);
        });
        tile.appendChild(card);
        if (item.preview) {
            var zoom = el("button", "preset-zoom", "⤢");
            zoom.type = "button";
            zoom.title = t("preset_zoom") + " · " + optionLabel(item);
            zoom.setAttribute("aria-label", zoom.title);
            zoom.setAttribute("aria-haspopup", "dialog");
            zoom.addEventListener("click", function () { showPresetPreview(item); });
            tile.appendChild(zoom);
            var img = el("img", "preset-thumbnail");
            img.alt = "";
            img.loading = "lazy";
            img.addEventListener("error", function () { img.hidden = zoom.hidden = true; });
            img.src = item.preview;
            card.appendChild(img);
        }
        var name = el("span", "preset-name", optionLabel(item));
        if (suggested) suggestionBadge(name);
        card.appendChild(name);
        card.appendChild(el("span", "preset-desc", note || optionDesc(item)));
        return tile;
    }

    function renderPresets(host, key, groups, onChoose) {
        var suggested = suggestedIds(key);
        if (suggested.size) {
            var shelf = suggestionShelf(host);
            var catalog = groups.flatMap(function (group) { return group.items; });
            suggested.forEach(function (note, id) {
                var item = catalog.find(function (entry) { return entry.id === id; });
                if (!item) return;
                if (key === "mode") item = Object.assign({preview: modeThumbnail(id)}, item);
                shelf.appendChild(presetCard(item, key, function () {
                    delete PRESET_FILTERS[key];
                    onChoose(id);
                }, true, note));
            });
        }
        var candidates = designDirectionCandidates();
        if (candidates.length) {
            var list = el("div", "chips");
            candidates.forEach(function (candidate) {
                var button = el("button", "scheme-component-card", localized(candidate, "name"));
                button.type = "button";
                button.title = key === "image_strategy" ? localized(candidate.image_strategy, "behavior") :
                    directionBehavior(candidate, key);
                button.addEventListener("click", function () {
                    clearStatus();
                    onChoose("custom", candidate);
                });
                list.appendChild(button);
            });
            host.appendChild(list);
        }
        var grid = el("div", key === "mode" ? "mode-list" : "preset-grid");
        function paint() {
            grid.innerHTML = "";
            groups.forEach(function (group) {
                if (PRESET_FILTERS[key] && PRESET_FILTERS[key] !== group.group) return;
                group.items.forEach(function (item) {
                    grid.appendChild(presetCard(item, key, onChoose, suggested.has(item.id)));
                });
            });
        }
        if (groups.length > 1) {
            var filters = [{id: "", label: t("preset_all")}].concat(groups.map(function (group) {
                return {id: group.group, label: localized(group, "group")};
            }));
            var tabs = choices(host, filters, PRESET_FILTERS[key] || "", function (id) {
                PRESET_FILTERS[key] = id;
                markChoice(tabs, id);
                paint();
            });
            tabs.classList.add("preset-filters");
            tabs.addEventListener("keydown", function (event) {
                if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
                var buttons = Array.from(tabs.children);
                var index = buttons.indexOf(event.target);
                if (index < 0) return;
                event.preventDefault();
                var delta = event.key === "ArrowLeft" ? -1 : 1;
                var next = buttons[(index + delta + buttons.length) % buttons.length];
                next.focus();
                next.click();
            });
        }
        host.appendChild(grid);
        paint();
    }

    var PALETTE_ROLES = [
        "background",
        "secondary_bg",
        "primary",
        "accent",
        "secondary_accent",
        "body_text"
    ];

    function normHex(val) {
        var v = (val || "").trim();
        if (!/^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$/.test(v)) return null;
        return v.charAt(0) === "#" ? v : "#" + v;
    }

    function colorStrip(palette) {
        var strip = el("span", "swatches");
        PALETTE_ROLES.forEach(function (role) {
            var value = normHex(palette[role]);
            var swatch = el("span", "swatch");
            if (value) swatch.style.backgroundColor = value;
            swatch.title = t("role_" + role) + " " + (value || "");
            strip.appendChild(swatch);
        });
        return strip;
    }

    function renderColor(host, refresh) {
        var candidates = componentCandidates("color");
        var suggestions = suggestion("color") || [];
        var cards = [];
        var grid = el("div", "color-grid");
        var preview = el("div", "palette-preview");
        var row = el("div", "hex-row");
        row.setAttribute("role", "group");
        row.setAttribute("aria-label", t("hex_override"));
        var inputs = {};
        var description = el("textarea", "text-input custom-color-input");
        description.rows = 2;
        description.name = "color_description";
        description.placeholder = t("custom_color_placeholder");
        description.setAttribute("aria-label", t("custom_color"));
        description.dir = "auto";

        function paint() {
            var value = STATE.color || {};
            var palette = normPalette(value);
            var prose = value.name === "custom" && value.custom != null;
            description.hidden = !prose;
            row.hidden = preview.hidden = prose;
            preview.innerHTML = "";
            if (!prose && PALETTE_ROLES.some(function (role) { return normHex(palette[role]); })) {
                preview.appendChild(colorStrip(palette));
            }
            PALETTE_ROLES.forEach(function (role) {
                var input = inputs[role];
                if (input.value !== (palette[role] || "")) input.value = palette[role] || "";
                input.setAttribute("aria-invalid", String(!!input.value && !normHex(input.value)));
            });
            markSelected(custom, prose);
            cards.forEach(function (card) {
                markSelected(card.button, !prose && PALETTE_ROLES.every(function (role) {
                    return palette[role] === card.palette[role];
                }));
            });
        }

        function choose(value) {
            STATE.color = value;
            VISUAL_EDITS.add("color");
            refresh();
            clearStatus();
            paint();
        }
        function addPalette(container, candidate, suggested) {
            var button = el("button", "color-card");
            button.type = "button";
            var name = localized(candidate, "name") || localized(candidate, "label") || t("sec_color");
            var palette = normPalette(candidate);
            var title = el("span", "color-name", name);
            if (suggested) suggestionBadge(title);
            button.appendChild(colorStrip(palette));
            button.appendChild(title);
            var note = suggested && localized(candidate, "note");
            if (note) button.appendChild(el("span", "color-note", note));
            button.addEventListener("click", function () {
                choose({name: name, palette: palette});
            });
            cards.push({button: button, palette: palette});
            container.appendChild(button);
        }
        if (suggestions.length) {
            var shelf = suggestionShelf(host);
            suggestions.forEach(function (candidate) { addPalette(shelf, candidate, true); });
            host.appendChild(el("h3", "palette-heading", t("general_palettes")));
        }
        if (!candidates.length || suggestions.length) candidates = candidates.concat(CAT.palettes);
        candidates.forEach(function (candidate) { addPalette(grid, candidate, false); });
        var custom = el("button", "color-card color-card-custom", t("custom_color"));
        custom.type = "button";
        custom.addEventListener("click", function () {
            choose({name: "custom", custom: description.value});
            description.focus();
        });
        grid.appendChild(custom);
        description.value = (STATE.color && STATE.color.custom) || "";
        description.addEventListener("input", function () {
            choose({name: "custom", custom: description.value});
        });
        PALETTE_ROLES.forEach(function (role) {
            var cell = el("label", "hex-cell");
            cell.appendChild(el("span", "hex-cell-label", t("role_" + role)));
            var line = el("span", "hex-input-line");
            var input = el("input");
            input.name = role;
            input.type = "text";
            input.placeholder = "#RRGGBB";
            input.maxLength = 7;
            input.addEventListener("input", function () {
                var palette = normPalette(STATE.color);
                palette[role] = input.value;
                choose({name: "custom", palette: palette});
            });
            inputs[role] = input;
            line.appendChild(input);
            cell.appendChild(line);
            row.appendChild(cell);
        });
        host.appendChild(grid);
        host.appendChild(description);
        host.appendChild(preview);
        host.appendChild(row);
        paint();
    }

    var refreshSizeInputs = function () {};

    // Derive unpinned sizes from the body baseline in px.
    var SIZE_ROLES = ["title", "subtitle", "annotation"];
    var SIZE_RATIO = { title: 1.75, subtitle: 1.35, annotation: 0.78 };
    var TYPOGRAPHY_SIZE_OVERRIDES = {
        body: false,
        title: false,
        subtitle: false,
        annotation: false
    };

    function resetTypographySizeOverrides() {
        Object.keys(TYPOGRAPHY_SIZE_OVERRIDES).forEach(function (role) {
            TYPOGRAPHY_SIZE_OVERRIDES[role] = false;
        });
    }

    function deriveSize(role, bodyVal) {
        var raw = (bodyVal || 0) * (SIZE_RATIO[role] || 1);
        // PPT rounds to even pixels (body 20 → title 36, subtitle 28, annotation 16).
        // Other canvases round to the nearest pixel.
        if (isPptCanvas(STATE.canvas)) return Math.round(raw / 2) * 2;
        return Math.round(raw);
    }

    // Resolve dimensions only for a registered preset or a validated custom size.
    function canvasDimensions(canvasVal) {
        var key = normalizeCanvas(canvasVal);
        if (!key) return null;
        var preset = canvasPreset(key);
        var m = (preset ? preset.dim : key).match(/^(\d+)[×x](\d+)$/);
        return m ? { width: parseInt(m[1], 10), height: parseInt(m[2], 10) } : null;
    }

    // PPT canvases (16:9 / 4:3 / 16:10) take the fixed per-reading-mode body px;
    // other canvases use the canvas-owned effective-span rule below.
    function isPptCanvas(canvasVal) {
        var id = normalizeCanvas(canvasVal);
        return id === "ppt169" || id === "ppt43" || id === "ppt1610";
    }

    // Mirror references/canvas-formats.md. Unrestricted uses the balanced
    // editor baseline. Values stay local until the user edits typography.
    function bodySizeBandForCanvas(canvasVal, purposeId) {
        var dims = canvasDimensions(canvasVal);
        if (!dims || isPptCanvas(canvasVal)) {
            if (purposeId === "text") return {low: 16, start: 18, high: 20};
            if (purposeId === "presentation") return {low: 24, start: 26, high: 28};
            return {low: 18, start: 20, high: 22};
        }
        var shortSide = Math.min(dims.width, dims.height);
        var longSide = Math.max(dims.width, dims.height);
        var span = Math.min(longSide, 3 * shortSide);
        return {low: Math.round(span * 0.025), start: Math.round(span * 0.029), high: Math.round(span * 0.033)};
    }

    function defaultBodySizeForCanvas(canvasVal, purposeId) {
        return bodySizeBandForCanvas(canvasVal, purposeId).start;
    }

    // Resolve the only deterministic same-stage size dependency locally. The
    // backend authors Stage 2 once; changing reading mode or body size updates
    // only unpinned values already visible in this page.
    function syncUnpinnedTypographySizes(resetBodyFromReadingMode) {
        if (recommendationFieldLocked("typography")) return refreshSizeInputs();
        if (!STATE.typography) STATE.typography = { name: "", heading: {}, body: {} };
        if (!STATE.typography.sizes) STATE.typography.sizes = {};
        if (resetBodyFromReadingMode && !TYPOGRAPHY_SIZE_OVERRIDES.body) {
            STATE.typography.body_size = defaultBodySizeForCanvas(
                STATE.canvas, STATE.delivery_purpose
            );
        }
        var body = parseFloat(STATE.typography.body_size);
        if (!isFinite(body)) {
            body = defaultBodySizeForCanvas(STATE.canvas, STATE.delivery_purpose);
        }
        SIZE_ROLES.forEach(function (role) {
            if (!TYPOGRAPHY_SIZE_OVERRIDES[role]) {
                STATE.typography.sizes[role] = deriveSize(role, body);
            }
        });
        refreshSizeInputs();
    }

    function roundSize(value) {
        return Math.round(value * 100) / 100;
    }

    function formatPtFromPx(value) {
        var px = parseFloat(value);
        if (!isFinite(px)) return "";
        var pt = Math.round(px * 0.75 * 10) / 10;
        return pt % 1 === 0 ? String(Math.round(pt)) : String(pt);
    }

    function normalizeTypographyForSubmit(payload) {
        if (!payload.typography || typeof payload.typography !== "object") return;
        var typ = normTypography(payload.typography);
        payload.typography = typ;
        var body = parseFloat(typ.body_size);
        // px is the only unit — round and submit as-is. No pt conversion, no
        // body_size_pt / sizes_pt provenance (the system never carries pt).
        typ.body_size = roundSize(body);
        typ.body_size_unit = "px";
        if (typ.sizes && typeof typ.sizes === "object") {
            Object.keys(typ.sizes).forEach(function (role) {
                var raw = parseFloat(typ.sizes[role]);
                if (isFinite(raw)) typ.sizes[role] = roundSize(raw);
            });
        }
        if (typographyFamiliesComplete(typ)) delete typ.custom;
    }

    function typographyFamiliesComplete(typography) {
        typography = normTypography(typography || {});
        return ["heading", "body"].every(function (role) {
            var font = typography[role] || {};
            var fields = isEnglishProject() ? ["primary", "css"] :
                ["primary", "english", "css"];
            return fields.every(function (field) {
                return !!String(font[field] || "").trim();
            });
        });
    }

    function fontChoiceLabel(font) {
        var label = localized(font, "label") || font.id;
        if (String(label).toLowerCase() === String(font.id).toLowerCase()) {
            return String(font.id);
        }
        return label + " · " + font.id;
    }

    function typographyFieldLabel(field) {
        if (field === "english") return t("english_font");
        return t("primary_language_font");
    }

    function typographyChoiceConfigs() {
        var configs = [];
        ["heading", "body"].forEach(function (role) {
            configs.push([role, "primary"]);
            if (!isEnglishProject()) configs.push([role, "english"]);
        });
        return configs;
    }

    function editorTypography() {
        var fonts = {};
        ["primary", "english"].forEach(function (field) {
            if (field === "english" && /^zh(?:-|$)/i.test(recommendationLanguage())) {
                fonts.english = "Arial";
                return;
            }
            var list = fontCatalogEntries(field);
            var safe = list.find(function (font) { return font.availability === "office-safe"; });
            fonts[field] = (safe || list[0] || {}).id || "";
        });
        return normTypography({
            name: "custom", heading: fonts, body: fonts,
            body_size: defaultBodySizeForCanvas(STATE.canvas, STATE.delivery_purpose)
        });
    }

    // Match either stack order using the same language metadata as the pickers.
    // A single suggested face leaves the user's English selection untouched.
    function suggestedFontRole(stack, english) {
        var names = stack.split(",").map(function (name) {
            return name.trim().replace(/^(['"])(.*)\1$/, "$2");
        }).filter(function (name) {
            return name && !/^(sans-serif|serif|monospace|system-ui|cursive|fantasy)$/i.test(name);
        });
        function faceFor(language) {
            return names.find(function (name) {
                var font = findFontCatalogEntry(name);
                return font && fontSupportsLanguage(font, language);
            });
        }
        var first = names[0] || stack.split(",")[0].trim();
        if (isEnglishProject()) return {primary: faceFor("en") || first};
        if (names.length < 2) return {primary: first, english: english};
        var latin = faceFor("en");
        var primary = faceFor(recommendationLanguage()) ||
            names.find(function (name) { return name !== latin; }) || first;
        if (!latin || latin === primary) latin = names.find(function (name) { return name !== primary; });
        return {primary: primary, english: english || latin};
    }

    function renderFontSuggestions(host, typography) {
        var entries = suggestion("typography") || [];
        if (!entries.length) return;
        var shelf = suggestionShelf(host);
        var defaults = editorTypography();
        var language = recommendationLanguage();
        var script = fontScriptTokens(language);
        var samples = MESSAGES[script.includes("hant") ? "zh-TW" : language.split("-")[0]] || MESSAGES[LANG];
        entries.forEach(function (entry) {
            var name = localized(entry, "name") || entry.title_font;
            var size = entry.body_size;
            var fonts = {
                heading: suggestedFontRole(entry.title_font, entry.title_english),
                body: suggestedFontRole(entry.body_font, entry.body_english)
            };
            var button = el("button", "font-card");
            button.type = "button";
            var title = el("span", "font-card-name", name);
            suggestionBadge(title);
            button.appendChild(title);
            function specimen(role, family, text) {
                var font = fonts[role];
                if (font.english) family = font.english + ", " + font.primary;
                var line = el("span", "font-specimen-" + role, text);
                line.style.fontFamily = family + ", " + derivedFontCss(font);
                button.appendChild(line);
                return family;
            }
            var heading = specimen("heading", entry.title_font, samples.font_specimen_title);
            var body = specimen("body", entry.body_font, samples.font_specimen_body);
            var families = heading + " · " + body + (size ? " · " + size + " px" : "");
            button.appendChild(el("span", "font-families", families));
            var note = localized(entry, "note");
            if (note) button.appendChild(el("span", "color-note", note));
            markSelected(button, !visualFieldFree("typography") && typography.name === name &&
                Object.keys(fonts).every(function (role) {
                    return typography[role].primary === fonts[role].primary &&
                        (!fonts[role].english || typography[role].english === fonts[role].english);
                }) &&
                (!size || Number(typography.body_size) === size));
            button.addEventListener("click", function () {
                VISUAL_EDITS.add("typography");
                typography.name = name;
                Object.keys(fonts).forEach(function (role) {
                    typography[role] = normalizedFontRole({
                        primary: fonts[role].primary,
                        english: fonts[role].english || typography[role].english || defaults[role].english
                    });
                });
                if (size) {
                    typography.body_size = size;
                    TYPOGRAPHY_SIZE_OVERRIDES.body = true;
                }
                SIZE_ROLES.forEach(function (role) {
                    if (entry.sizes && entry.sizes[role]) {
                        typography.sizes[role] = entry.sizes[role];
                        TYPOGRAPHY_SIZE_OVERRIDES[role] = true;
                    }
                });
                syncUnpinnedTypographySizes(false);
                renderAll();
            });
            shelf.appendChild(button);
        });
    }

    function renderTypography(host, refresh) {
        if (!STATE.typography) {
            STATE.typography = editorTypography();
            syncUnpinnedTypographySizes(false);
        }
        var typography = normTypography(STATE.typography);
        STATE.typography = typography;
        renderFontSuggestions(host, typography);
        var candidates = componentCandidates("typography").filter(typographyFamiliesComplete);
        if (candidates.length) {
            var cards = el("div", "color-grid");
            candidates.forEach(function (candidate) {
                var font = normTypography(candidate);
                var button = el("button", "font-card");
                button.type = "button";
                button.appendChild(el("span", "font-card-name", localized(candidate, "name") || font.heading.primary));
                var text = el("span", "font-sample-heading-box", font.heading.primary + " · " + font.body.primary);
                text.style.fontFamily = font.heading.primary + ", " + font.heading.css;
                button.appendChild(text);
                button.addEventListener("click", function () {
                    VISUAL_EDITS.add("typography");
                    typography.name = localized(candidate, "name");
                    typography.heading = font.heading;
                    typography.body = font.body;
                    renderAll();
                });
                cards.appendChild(button);
            });
            host.appendChild(cards);
        }

        function edited() {
            VISUAL_EDITS.add("typography");
            typography.name = "custom";
            host.querySelectorAll(".font-card").forEach(function (button) { markSelected(button, false); });
            clearStatus();
        }
        var grid = el("div", "font-picker-fields");
        grid.title = t("font_picker_hint");
        typographyChoiceConfigs().forEach(function (config) {
            var role = config[0], key = config[1];
            var label = t("font_" + role) + " · " + typographyFieldLabel(key);
            var field = el("div", "input-field");
            field.appendChild(el("span", "hex-cell-label", label));
            var options = fontCatalogEntries(key);
            var select = el("select", "font-select text-input");
            select.setAttribute("aria-label", label);
            var slot = typography[role];
            var value = slot[key] || "";
            options.forEach(function (font) {
                var option = el("option", "", fontChoiceLabel(font));
                option.value = font.id;
                select.appendChild(option);
            });
            var other = el("option", "", t("other_installed_font"));
            other.value = "__other__";
            select.appendChild(other);
            var match = options.find(function (font) { return font.id.toLowerCase() === value.toLowerCase(); });
            select.value = match ? match.id : other.value;
            var input = el("input", "text-input other-font-input");
            input.type = "text";
            input.placeholder = t("other_font_placeholder");
            input.setAttribute("aria-label", label + " · " + input.placeholder);
            input.hidden = !!match;
            input.value = match ? "" : value;
            function change() {
                edited();
                slot[key] = input.hidden ? select.value : input.value;
                slot.css = derivedFontCss(slot);
                select.style.fontFamily = slot[key] || "";
                refresh();
            }
            select.addEventListener("change", function () {
                input.hidden = select.value !== other.value;
                change();
                if (!input.hidden) input.focus();
            });
            input.addEventListener("input", change);
            field.appendChild(select);
            field.appendChild(input);
            grid.appendChild(field);
        });
        host.appendChild(grid);
        var sizes = el("div", "font-picker-fields");
        sizes.title = t("font_body_size_hint");
        var controls = {};
        ["body"].concat(SIZE_ROLES).forEach(function (role) {
            var field = el("label", "input-field");
            var label = t(role === "body" ? "font_body_size" : "size_role_" + role);
            field.appendChild(el("span", "hex-cell-label", label + " (px)"));
            var input = el("input", "text-input font-size-input");
            input.type = "number";
            input.min = "1";
            input.step = "any";
            input.name = role === "body" ? "body_size" : role;
            var hint = el("span", "toggle-desc");
            if (role === "body") hint.setAttribute("aria-live", "polite");
            input.addEventListener("input", function () {
                edited();
                TYPOGRAPHY_SIZE_OVERRIDES[role] = true;
                refresh();
                if (role === "body") {
                    typography.body_size = input.value;
                    syncUnpinnedTypographySizes(false);
                } else {
                    typography.sizes[role] = input.value;
                    refreshSizeInputs();
                }
            });
            controls[role] = { input: input, hint: hint };
            field.appendChild(input);
            field.appendChild(hint);
            sizes.appendChild(field);
        });
        host.appendChild(sizes);
        refreshSizeInputs = function () {
            Object.keys(controls).forEach(function (role) {
                var control = controls[role];
                var value = role === "body" ? typography.body_size : typography.sizes[role];
                if (document.activeElement !== control.input) control.input.value = value;
                var pt = formatPtFromPx(value);
                var text = pt ? t("role_size_pt_hint").replace("{pt}", pt) : "";
                if (role === "body") {
                    var band = bodySizeBandForCanvas(STATE.canvas, STATE.delivery_purpose);
                    var px = Number(value);
                    var outside = px > 0 && (px < band.low || px > band.high);
                    control.hint.classList.toggle("outside-range", outside);
                    text += (text ? " · " : "") + t(outside ? "body_size_outside" : "body_size_range")
                        .replace("{range}", band.low + "–" + band.high);
                }
                control.hint.textContent = text;
            });
        };
        refreshSizeInputs();
    }

    // ---- Delivery and workflow -------------------------------------------
    function completeOutlineBlocked() {
        return (recommendationFieldLocked("design_spec_depth") && REC.design_spec_depth.value === "brief") ||
            (recommendationFieldLocked("outline_mode") && REC.outline_mode.value === "unrestricted");
    }

    function syncOutlineMode() {
        if (STATE.refine_spec) {
            STATE.outline_mode = "planned";
            STATE.design_spec_depth = "complete";
            return;
        }
        if (recommendationFieldLocked("outline_mode")) STATE.outline_mode = REC.outline_mode.value;
        if (recommendationFieldLocked("design_spec_depth")) {
            STATE.design_spec_depth = REC.design_spec_depth.value;
            if (STATE.design_spec_depth === "complete") STATE.outline_mode = "planned";
        }
        if (STATE.outline_mode === "unrestricted") STATE.design_spec_depth = "brief";
    }

    function renderProduction(host) {
        var sec = section(host, "sec_production");
        var outline = setting(sec, "outline_mode", "sec_outline_mode");
        outline.className += " design-spec-depth-body";
        function paintOutline() {
            syncOutlineMode();
            var forced = STATE.refine_spec;
            var depthLocked = forced || recommendationFieldLocked("design_spec_depth");
            var outlineLocked = recommendationFieldLocked("outline_mode") ||
                (depthLocked && STATE.design_spec_depth === "complete");
            outline.innerHTML = "";
            choices(outline, CAT.outline_mode, STATE.outline_mode, function (value) {
                STATE.outline_mode = value;
                paintOutline();
            }, outlineLocked);
            if (STATE.outline_mode === "planned") {
                selectField(outline, "design_spec_depth", CAT.design_spec_depth, null, depthLocked);
            }
            if (outlineLocked || depthLocked) {
                outline.appendChild(el("span", "toggle-desc", t(forced ? "design_spec_depth_locked" : "profile_locked")));
            }
        }
        var switches = setting(sec, "deliverables", "sec_proactive_execution");
        ["proactive_speaker_notes", "proactive_custom_animations", "proactive_narration_audio"].forEach(function (key) {
            var label = el("label", "toggle-row", t(key));
            label.title = t(key + "_desc");
            var input = el("input", "switch");
            input.type = "checkbox";
            input.name = key;
            input.setAttribute("role", "switch");
            input.checked = STATE[key];
            input.disabled = recommendationFieldLocked(key);
            input.addEventListener("change", function () { STATE[key] = input.checked; });
            label.appendChild(input);
            switches.appendChild(label);
        });

        var advanced = drawer(sec, "workflow", "advanced_flow", false);
        var refine = setting(advanced, "refine_spec", "sec_refine");
        var refineHint = el("span", "toggle-desc");
        function refresh() {
            paintOutline();
            refineHint.textContent = t(STATE.refine_spec ? "refine_on_desc" : "refine_off_desc");
        }
        var blocked = completeOutlineBlocked();
        selectField(refine, "refine_spec", [
            {id: false, label: t("off_default")}, {id: true, label: t("on")}
        ], refresh, blocked);
        refine.appendChild(refineHint);
        refresh();
    }

    function stageNumber(data) {
        var raw = data && data.stage;
        raw = String(raw == null ? "" : raw).toLowerCase();
        if (raw === "stage1") return 1;
        if (raw === "stage2") return 2;
        return 0;
    }

    function stageTitle(stage) {
        if (stage === 1) return t("stage_anchors");
        if (stage === 2) return t("stage_final_plan");
        return t("page_title");
    }

    function renderForStage(stage) {
        var host = document.getElementById("sections");
        host.innerHTML = "";
        var heading = document.querySelector("#topbar .topbar-titles h1");
        if (heading) heading.textContent = stageTitle(stage);
        document.getElementById("stage-progress").textContent = stage + " / 2";
        document.getElementById("topbar-hint").textContent =
            t(stage === 1 ? "stage1_current_value_hint" : "topbar_hint");
        clearStatus();
        if (stage === 1) {
            renderCanvas(host);
            renderCommunication(host);
            renderTemplateSelection(host);
        } else {
            renderCommon(host);
            renderVisual(host);
            renderProduction(host);
        }
        updateActionBar(stage);
    }

    function renderAll() { renderForStage(STAGE); }

    function updateActionBar(stage) {
        var btn = document.getElementById("btn-confirm");
        btn.disabled = false;
        if (stage === 1) btn.textContent = t("btn_confirm_contract");
        else if (stage === 2) btn.textContent = t("btn_confirm_final_plan");
        else btn.textContent = t("btn_confirm");
    }

    function initStage2State() {
        initStage1State();
        if (REC.template_application) STATE.template_application = REC.template_application.value;
        STATE.delivery_purpose = recValue("delivery_purpose") || "unrestricted";
        STATE.page_count = recValue("page_count") || "unrestricted";
        STATE.custom_requirements = recValue("custom_requirements") || "";
        STATE.image_usage = normalizeRecIds("image_usage", recValue("image_usage") || "unrestricted");
        STATE.image_notes = recValue("image_notes") || "";
        applyDesignDirection(selectedDesignDirectionIndex());
        if (ACTIVE_DIRECTION !== "unrestricted") return;
        VISUAL_FIELDS.forEach(function (key) {
            if (visualFieldLocked(key)) return;
            var value = recValue(key);
            if (!value || value === "unrestricted") return;
            STATE[key] = JSON.parse(JSON.stringify(value));
            VISUAL_EDITS.add(key);
            if (!STYLE_FIELDS.includes(key)) EDITORS.add(key);
            if (key === "mode" || key === "visual_style") {
                var behavior = recValue(key + "_behavior");
                if (behavior) STATE[key + "_behavior"] = behavior;
            }
            if (key === "typography") {
                STATE.typography = normTypography(STATE.typography);
                TYPOGRAPHY_SIZE_OVERRIDES.body = !!STATE.typography.body_size;
                SIZE_ROLES.forEach(function (role) {
                    TYPOGRAPHY_SIZE_OVERRIDES[role] = !!(value.sizes && value.sizes[role]);
                });
                syncUnpinnedTypographySizes(false);
            }
        });
    }

    function initProductionState() {
        STATE.image_ai_path = normalizeRecId("image_ai_path", recValue("image_ai_path")) || "auto";
        STATE.proactive_speaker_notes = booleanRecommendation("proactive_speaker_notes", true);
        STATE.proactive_custom_animations = booleanRecommendation("proactive_custom_animations", true);
        STATE.proactive_narration_audio = booleanRecommendation("proactive_narration_audio", false);

        STATE.refine_spec = booleanRecommendation("refine_spec", !!(REC.recommend && REC.recommend.refine_spec));
        STATE.outline_mode = recValue("outline_mode") || "unrestricted";
        STATE.design_spec_depth = recValue("design_spec_depth") || "brief";
        syncOutlineMode();
    }

    // ---- confirm + close -------------------------------------------------
    function showConfirmedOverlay() {
        var ov = document.getElementById("confirmed-overlay");
        ov.querySelector(".cf-title").textContent = t("confirmed_title");
        ov.querySelector(".cf-hint").textContent = t("confirmed_hint");
        ov.style.display = "flex";
    }

    // ---- staged submit + next-stage transitions -------------------------
    function stage1Payload() {
        var payload = Object.assign({}, STATE);
        payload.canvas = normalizeCanvas(STATE.canvas);
        payload.reference_doc = payload.reference_doc.trim();
        payload.primary_language = payload.primary_language.trim();
        payload.stage = "stage1";
        payload.options_sha256 = TEMPLATE_OPTIONS.options_sha256;
        payload.template_selection = {
            mode: TEMPLATE_MODE,
            selection_keys: TEMPLATE_MODE === "templates"
                ? TEMPLATE_SELECTED_KEYS.slice() : []
        };
        return payload;
    }

    function normalizeCreativePayload(payload) {
        ["mode", "visual_style"].forEach(function (field) {
            var behavior = field + "_behavior";
            if (payload[field] !== "custom") delete payload[behavior];
            else if (payload[behavior]) payload[behavior] = payload[behavior].trim();
        });
        var imageStrategy = payload.image_strategy;
        if (imageStrategy && imageStrategy.rendering === "custom") {
            imageStrategy.behavior = (imageStrategy.behavior || imageStrategy.custom || "").trim();
            delete imageStrategy.custom;
        } else if (imageStrategy) {
            delete imageStrategy.behavior;
            delete imageStrategy.custom;
        }
        delete payload.image_strategy_custom;
        return payload;
    }

    function validationMessage(payload) {
        if (payload.page_count !== "unrestricted") {
            var range = /^([1-9][0-9]*)(?:-([1-9][0-9]*))?$/.exec(payload.page_count);
            if (!range || (range[2] && Number(range[1]) > Number(range[2]))) return "pages_required";
        }
        if (!payload.image_usage.length) return "image_usage_required";
        if (payload.image_usage.length > 1 && payload.image_usage.some(exclusiveSource)) {
            return "image_usage_none_exclusive";
        }
        if (!visualFieldFree("color")) {
            var color = payload.color || {};
            var palette = normPalette(color);
            if (!String(color.custom || "").trim() &&
                    !PALETTE_ROLES.every(function (role) { return normHex(palette[role]); })) return "color_required";
        }
        if (!visualFieldFree("typography")) {
            var typ = payload.typography;
            if (!typ || !typographyFamiliesComplete(typ) || !(Number(typ.body_size) > 0) ||
                !SIZE_ROLES.every(function (role) { return Number(typ.sizes[role]) > 0; })) return "font_required";
        }
        if (!visualFieldFree("icons") && !payload.icons) return "icons_required";
        if (STYLE_FIELDS.some(function (key) {
            if (!payload[key]) return false;
            if (key === "image_strategy") {
                return payload[key].rendering === "custom" && !String(payload[key].behavior || "").trim();
            }
            return payload[key] === "custom" && !String(payload[key + "_behavior"] || "").trim();
        })) return "custom_behavior_required";
        return "";
    }

    function templateSelectionValid() {
        var valid = TEMPLATE_MODE === "free_design" ||
            (TEMPLATE_MODE === "templates" && TEMPLATE_SELECTED_KEYS.length > 0);
        if (!valid) {
            document.getElementById("confirm-status").textContent =
                t("template_selection_required");
            return false;
        }
        if (TEMPLATE_MODE === "templates") {
            var seenKinds = Object.create(null);
            for (var i = 0; i < TEMPLATE_SELECTED_KEYS.length; i += 1) {
                var candidate = templateCandidateByKey(TEMPLATE_SELECTED_KEYS[i]);
                if (!candidate) continue;
                if (seenKinds[candidate.kind]) {
                    document.getElementById("confirm-status").textContent =
                        t("template_selection_conflict");
                    return false;
                }
                seenKinds[candidate.kind] = true;
            }
        }
        return true;
    }

    function showDeriving() {
        document.getElementById("sections").style.display = "none";
        document.getElementById("actionbar").style.display = "none";
        var l = document.getElementById("loading");
        l.setAttribute("data-i18n", "deriving");
        l.textContent = t("deriving");
        l.style.display = "block";
    }

    // Poll session state first. It is derived from recommendation stage files
    // and result.json, so a recovered server can tell the existing page exactly when
    // the next stage is ready.
    function pollForStage(nextStage) {
        fetchJson("/api/session", "session")
            .then(function (session) {
                var readyStage = Number(session && session.recommendation_stage_number || 0);
                if (readyStage < nextStage || session.status !== "ready_user") {
                    setTimeout(function () { pollForStage(nextStage); }, 1200);
                    return null;
                }
                return fetchJson("/api/recommendations", "recommendations").then(function (data) {
                    var serverStage = stageNumber(data);
                    if (data && typeof serverStage === "number" && serverStage >= nextStage) {
                        applyServerLanguage(data);
                        enterStage(data, serverStage);
                    }
                    else { setTimeout(function () { pollForStage(nextStage); }, 1200); }
                    return null;
                });
            }).catch(function (err) {
                var l = document.getElementById("loading");
                if (l) l.textContent = t("connection_lost") + " " + (err && err.message ? err.message : "");
                setTimeout(function () { pollForStage(nextStage); }, 1500);
            });
    }

    function enterStage(data, stage) {
        REC = data;
        if (stage === 1) initStage1State();
        if (stage === 2) {
            initStage2State();
            initProductionState();
        }
        STAGE = stage;
        document.getElementById("loading").style.display = "none";
        document.getElementById("sections").style.display = "block";
        document.getElementById("actionbar").style.display = "flex";
        document.getElementById("confirm-status").textContent = "";
        renderForStage(stage);
        if (window.scrollTo) window.scrollTo(0, 0);
    }

    function finalPayload() {
        syncOutlineMode();
        var payload = JSON.parse(JSON.stringify(STATE));
        payload.canvas = normalizeCanvas(STATE.canvas);
        payload.stage = "final";
        payload.selection_sha256 = REC.selection_sha256;
        payload.custom_requirements = payload.custom_requirements.trim();
        payload.page_count = payload.page_count.trim();
        payload.reference_doc = payload.reference_doc.trim();
        if (!payload.image_notes.trim() || payload.image_usage.includes("none")) delete payload.image_notes;
        if (!payload.image_usage.includes("ai") && !payload.image_usage.includes("unrestricted")) {
            delete payload.image_ai_path;
        }
        normalizeTypographyForSubmit(payload);
        restoreVisualLocks(payload);
        if (designDirectionCandidates().length) payload.design_directions = { selected: ACTIVE_DIRECTION };
        payload.design_direction_mode = ACTIVE_DIRECTION === "unrestricted" ? "unrestricted" : "direction";
        payload.restricted_fields = [];
        payload.unrestricted_fields = [];
        VISUAL_FIELDS.forEach(function (field) {
            if (visualFieldFree(field)) {
                payload.unrestricted_fields.push(field);
                delete payload[field];
            } else {
                payload.restricted_fields.push(field);
            }
        });
        ["page_count", "image_usage", "delivery_purpose"].forEach(function (key) {
            var value = key === "image_usage" ? payload[key][0] : payload[key];
            if (value === "unrestricted") payload.unrestricted_fields.push(key);
            else payload.restricted_fields.push(key);
        });
        if (payload.custom_requirements) payload.restricted_fields.push("custom_requirements");
        return normalizeCreativePayload(payload);
    }

    function confirm() {
        var btn = document.getElementById("btn-confirm");
        if (btn.disabled || (STAGE === 1 && !templateSelectionValid())) return;
        var payload = STAGE === 1 ? stage1Payload() : finalPayload();
        var message = payload.canvas === null ? "canvas_invalid" : STAGE === 2 && validationMessage(payload);
        if (message) {
            document.getElementById("confirm-status").textContent = t(message);
            return;
        }
        btn.disabled = true;
        fetch("/api/confirm", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        }).then(function (r) {
            if (!r.ok) return r.json().then(function (data) { throw new Error(data.error); });
            if (payload.stage === "stage1") {
                showDeriving();
                pollForStage(2);
                return;
            }
            showConfirmedOverlay();
            fetch("/api/shutdown", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ reason: "confirmed" })
            }).catch(function () { /* server already gone — fine */ });
            setTimeout(function () { try { window.close(); } catch (e) { /* ignore */ } }, 400);
        }).catch(function (err) {
            btn.disabled = false;
            document.getElementById("confirm-status").textContent = t("error_retry") + " · " + err.message;
        });
    }

    // ---- boot ------------------------------------------------------------
    function showError(msg) {
        document.getElementById("loading").style.display = "none";
        var e = document.getElementById("error");
        e.style.display = "block";
        e.textContent = msg;
    }

    function fetchJson(url, label) {
        return fetch(url, { cache: "no-store" }).then(function (r) {
            return r.text().then(function (text) {
                var data = null;
                if (text) {
                    try { data = JSON.parse(text); }
                    catch (e) {
                        if (r.ok) throw new Error((label || url) + ": invalid JSON");
                    }
                }
                if (!r.ok) {
                    var serverMsg = data && data.error ? data.error : (text || r.statusText || r.status);
                    throw new Error((label || url) + ": " + serverMsg);
                }
                return data || {};
            });
        });
    }

    function loadCatalogs() {
        return fetchJson("/api/catalogs", "catalogs")
            .catch(function () { return fetchJson("/static/catalogs.json", "static catalogs"); });
    }

    function applyServerLanguage(data) {
        var requested = data && data.lang;
        if (requested !== "zh" && requested !== "en" && requested !== "ja" &&
                requested !== "zh-TW") return;
        var hasStored = false;
        try { hasStored = ["zh", "en", "ja", "zh-TW"].indexOf(window.localStorage.getItem("ppt_lang")) >= 0; } catch (e) { /* ignore */ }
        if (hasStored) return;
        LANG = requested;
        applyStaticTranslations();
        var toggleBtn = document.getElementById("btn-lang-toggle");
        if (toggleBtn) refreshLangToggle(toggleBtn);
    }

    function loadStrategistUi(session) {
        if (session.status === "waiting_agent" && session.result_stage === "stage1") {
            showDeriving();
            return loadCatalogs().then(function (catalogs) {
                CAT = catalogs;
                pollForStage(2);
            });
        }
        return Promise.all([
            loadCatalogs(),
            fetchJson("/api/recommendations", "recommendations")
        ]).then(function (res) {
            CAT = res[0];
            REC = res[1];
            applyServerLanguage(REC);
            var activeStage = stageNumber(REC);
            if (activeStage === 1) {
                if (!REC.template_options || typeof REC.template_options !== "object" ||
                        Array.isArray(REC.template_options)) {
                    throw new Error("Stage 1 recommendations must include template_options");
                }
                initTemplateOptions(REC.template_options);
            }
            enterStage(REC, activeStage);
            return REC;
        });
    }

    function boot() {
        applyStaticTranslations();
        var toggleBtn = document.getElementById("btn-lang-toggle");
        var langMenu = document.getElementById("lang-menu");
        refreshLangToggle(toggleBtn);
        var setMenuOpen = function (open) {
            langMenu.hidden = !open;
            toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");
            if (open) {
                var sel = langMenu.querySelector("li.selected") || langMenu.querySelector("li[data-lang]");
                if (sel) sel.focus();
            }
        };
        var chooseLang = function (v) {
            setMenuOpen(false);
            toggleBtn.focus();
            if (v !== "ja" && v !== "en" && v !== "zh" && v !== "zh-TW") return;
            try { window.localStorage.setItem("ppt_lang", v); } catch (e2) { /* ignore */ }
            if (v === LANG) return;
            LANG = v;
            applyStaticTranslations();
            refreshLangToggle(toggleBtn);
            document.getElementById("confirm-status").textContent = "";
            if (REC && CAT) {
                renderAll();   // STATE persists → selections preserved
            }
        };
        toggleBtn.addEventListener("click", function (e) {
            e.stopPropagation();
            setMenuOpen(langMenu.hidden);
        });
        toggleBtn.addEventListener("keydown", function (e) {
            if (e.key === "Escape" && !langMenu.hidden) {
                e.stopPropagation();
                setMenuOpen(false);
            } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && langMenu.hidden) {
                e.preventDefault();
                e.stopPropagation();
                setMenuOpen(true);
            }
        });
        langMenu.addEventListener("click", function (e) {
            e.stopPropagation();
            var li = e.target && e.target.closest ? e.target.closest("li[data-lang]") : null;
            if (li) chooseLang(li.getAttribute("data-lang"));
            else setMenuOpen(false);
        });
        langMenu.addEventListener("keydown", function (e) {
            e.stopPropagation();   // page-level shortcuts must not fire while the menu is open
            var items = Array.prototype.slice.call(langMenu.querySelectorAll("li[data-lang]"));
            var idx = items.indexOf(document.activeElement);
            if (e.key === "Escape") {
                setMenuOpen(false);
                toggleBtn.focus();
            } else if (e.key === "ArrowDown") {
                e.preventDefault();
                (items[idx + 1] || items[0]).focus();
            } else if (e.key === "ArrowUp") {
                e.preventDefault();
                (items[idx - 1] || items[items.length - 1]).focus();
            } else if (e.key === "Home") {
                e.preventDefault();
                items[0].focus();
            } else if (e.key === "End") {
                e.preventDefault();
                items[items.length - 1].focus();
            } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                e.preventDefault();
            } else if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                if (idx >= 0) chooseLang(items[idx].getAttribute("data-lang"));
            }
        });
        toggleBtn.parentElement.addEventListener("focusout", function (e) {
            if (!langMenu.hidden && !toggleBtn.parentElement.contains(e.relatedTarget)) setMenuOpen(false);
        });
        document.addEventListener("click", function () {
            if (!langMenu.hidden) setMenuOpen(false);
        });
        document.getElementById("btn-confirm").addEventListener("click", confirm);

        // Session remains the first network read so completed runs can close
        // cleanly. Active runs always load the current Strategist stage; Stage 1
        // carries its template catalog inside the recommendation payload.
        fetchJson("/api/session", "session").catch(function () {
            return { phase: "strategist" };
        }).then(function (session) {
            if (session && session.status === "done") {
                document.getElementById("loading").style.display = "none";
                showConfirmedOverlay();
                return null;
            }
            return loadStrategistUi(session).catch(function (err) {
                showError(t("load_error") + " " + (err && err.message ? err.message : ""));
                return null;
            });
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
