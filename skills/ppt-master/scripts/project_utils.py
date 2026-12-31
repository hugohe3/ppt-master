#!/usr/bin/env python3
"""
PPT Master - Project Utilities Module

Provides common functions for project information parsing and validation,
reusable by other tools.
"""

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from console_encoding import configure_utf8_stdio
from project_management.spec_blocks import (
    field_rows,
    is_reference_heading,
    markdown_lines,
    outline_mode,
    page_count_bounds,
    project_information,
    split_spec_blocks,
)
from slide_roster import discover_slide_svgs
from svg_to_pptx.canvas_contract import (
    CanvasContractError,
    parse_project_viewbox,
    read_project_viewbox,
)

configure_utf8_stdio()

# Canvas format definitions (unified source)
try:
    from config import CANVAS_FORMATS
except ImportError:
    # Fallback: maintain minimal usable configuration to avoid runtime crashes
    CANVAS_FORMATS = {
        'ppt169': {
            'name': 'PPT 16:9',
            'dimensions': '1280×720',
            'viewbox': '0 0 1280 720',
            'aspect_ratio': '16:9'
        },
        'ppt43': {
            'name': 'PPT 4:3',
            'dimensions': '1024×768',
            'viewbox': '0 0 1024 768',
            'aspect_ratio': '4:3'
        },
        'ppt1610': {
            'name': 'PPT 16:10',
            'dimensions': '1280×800',
            'viewbox': '0 0 1280 800',
            'aspect_ratio': '16:10'
        },
        'ig_portrait': {
            'name': 'Instagram Portrait 4:5',
            'dimensions': '1080×1350',
            'viewbox': '0 0 1080 1350',
            'aspect_ratio': '4:5'
        },
        'xiaohongshu': {
            'name': 'Xiaohongshu (RED)',
            'dimensions': '1242×1660',
            'viewbox': '0 0 1242 1660',
            'aspect_ratio': '3:4'
        },
        'moments': {
            'name': 'WeChat Moments / IG',
            'dimensions': '1080×1080',
            'viewbox': '0 0 1080 1080',
            'aspect_ratio': '1:1'
        },
        'story': {
            'name': 'Story / TikTok',
            'dimensions': '1080×1920',
            'viewbox': '0 0 1080 1920',
            'aspect_ratio': '9:16'
        },
        'pinterest': {
            'name': 'Pinterest Pin / Poster 2:3',
            'dimensions': '1000×1500',
            'viewbox': '0 0 1000 1500',
            'aspect_ratio': '2:3'
        },
        'wechat': {
            'name': 'WeChat Article Header',
            'dimensions': '900×383',
            'viewbox': '0 0 900 383',
            'aspect_ratio': '2.35:1'
        },
        'og_card': {
            'name': 'Social Link Card (OG)',
            'dimensions': '1200×630',
            'viewbox': '0 0 1200 630',
            'aspect_ratio': '1.91:1'
        },
        'fb_cover': {
            'name': 'Facebook Cover',
            'dimensions': '820×312',
            'viewbox': '0 0 820 312',
            'aspect_ratio': '2.63:1'
        },
        'banner': {
            'name': 'Landscape Banner',
            'dimensions': '1920×1080',
            'viewbox': '0 0 1920 1080',
            'aspect_ratio': '16:9'
        },
        'youtube_banner': {
            'name': 'YouTube Channel Art',
            'dimensions': '2560×1440',
            'viewbox': '0 0 2560 1440',
            'aspect_ratio': '16:9'
        },
        'social_header': {
            'name': 'Social / Email Header 3:1',
            'dimensions': '1500×500',
            'viewbox': '0 0 1500 500',
            'aspect_ratio': '3:1'
        },
        'linkedin_banner': {
            'name': 'LinkedIn Banner 4:1',
            'dimensions': '1584×396',
            'viewbox': '0 0 1584 396',
            'aspect_ratio': '4:1'
        },
        'a4': {
            'name': 'A4 Print',
            'dimensions': '1240×1754',
            'viewbox': '0 0 1240 1754',
            'aspect_ratio': '1:√2'
        },
        'a4_landscape': {
            'name': 'A4 Landscape',
            'dimensions': '1754×1240',
            'viewbox': '0 0 1754 1240',
            'aspect_ratio': '√2:1'
        },
        'letter': {
            'name': 'US Letter Portrait',
            'dimensions': '1275×1650',
            'viewbox': '0 0 1275 1650',
            'aspect_ratio': '17:22'
        },
        'letter_landscape': {
            'name': 'US Letter Landscape',
            'dimensions': '1650×1275',
            'viewbox': '0 0 1650 1275',
            'aspect_ratio': '22:17'
        },
        'invitation': {
            'name': 'Invitation / Card 5:7',
            'dimensions': '1050×1470',
            'viewbox': '0 0 1050 1470',
            'aspect_ratio': '5:7'
        },
        'business_card': {
            'name': 'Business Card',
            'dimensions': '1050×600',
            'viewbox': '0 0 1050 600',
            'aspect_ratio': '7:4'
        },
        'ecommerce_detail': {
            'name': 'E-Commerce Detail 1:2',
            'dimensions': '750×1500',
            'viewbox': '0 0 750 1500',
            'aspect_ratio': '1:2'
        },
        'cinema219': {
            'name': 'Cinema / Wide 21:9',
            'dimensions': '1680×720',
            'viewbox': '0 0 1680 720',
            'aspect_ratio': '21:9'
        },
        'ultrawide': {
            'name': 'Ultra-Wide LED 32:9',
            'dimensions': '2560×720',
            'viewbox': '0 0 2560 720',
            'aspect_ratio': '32:9'
        },
        'rollup': {
            'name': 'Roll-Up Standee / Infographic 2:5',
            'dimensions': '800×2000',
            'viewbox': '0 0 800 2000',
            'aspect_ratio': '2:5'
        }
    }

CANVAS_FORMAT_ALIASES = {
    '16:9': 'ppt169',
    '16x9': 'ppt169',
    '4:3': 'ppt43',
    '4x3': 'ppt43',
    '16:10': 'ppt1610',
    '16x10': 'ppt1610',
    'ig_45': 'ig_portrait',
    'ig45': 'ig_portrait',
    'ig_feed': 'ig_portrait',
    'instagram_portrait': 'ig_portrait',
    'instagram_feed': 'ig_portrait',
    'ins竖图': 'ig_portrait',
    'xhs': 'xiaohongshu',
    'rednote': 'xiaohongshu',
    '小红书': 'xiaohongshu',
    'wechat_moment': 'moments',
    'wechat-moment': 'moments',
    'ig_square': 'moments',
    'instagram_square': 'moments',
    'taobao_main': 'moments',
    'ecommerce_square': 'moments',
    '电商主图': 'moments',
    '朋友圈': 'moments',
    '方图': 'moments',
    'reels': 'story',
    'tiktok': 'story',
    'douyin': 'story',
    'shorts': 'story',
    'ig_story': 'story',
    'instagram_story': 'story',
    '抖音': 'story',
    '视频号': 'story',
    '竖屏': 'story',
    'pinterest_pin': 'pinterest',
    'poster_23': 'pinterest',
    'wechat_header': 'wechat',
    'wechat_cover': 'wechat',
    '公众号': 'wechat',
    '公众号头图': 'wechat',
    'opengraph': 'og_card',
    'og_image': 'og_card',
    'link_card': 'og_card',
    'twitter_card': 'og_card',
    'facebook_cover': 'fb_cover',
    'fb_banner': 'fb_cover',
    'youtube_thumbnail': 'banner',
    'yt_thumb': 'banner',
    'bilibili_cover': 'banner',
    '横幅': 'banner',
    'youtube_art': 'youtube_banner',
    'yt_banner': 'youtube_banner',
    'youtube_channel': 'youtube_banner',
    'x_header': 'social_header',
    'twitter_header': 'social_header',
    'weibo_header': 'social_header',
    'email_header': 'social_header',
    'linkedin_cover': 'linkedin_banner',
    'li_banner': 'linkedin_banner',
    'a4_portrait': 'a4',
    'a4_resume': 'a4',
    'a4_flyer': 'a4',
    'a4竖版': 'a4',
    '简历': 'a4',
    'a4-landscape': 'a4_landscape',
    'a4横版': 'a4_landscape',
    'us_letter': 'letter',
    'letter_portrait': 'letter',
    'us_letter_landscape': 'letter_landscape',
    'letter-landscape': 'letter_landscape',
    'greeting_card': 'invitation',
    'postcard_57': 'invitation',
    '邀请函': 'invitation',
    '贺卡': 'invitation',
    'name_card': 'business_card',
    'business-card': 'business_card',
    '名片': 'business_card',
    'taobao_detail': 'ecommerce_detail',
    'tmall_detail': 'ecommerce_detail',
    '电商详情': 'ecommerce_detail',
    '详情页': 'ecommerce_detail',
    '21:9': 'cinema219',
    '21x9': 'cinema219',
    'widescreen_219': 'cinema219',
    '32:9': 'ultrawide',
    '32x9': 'ultrawide',
    'led_ultrawide': 'ultrawide',
    '超宽屏': 'ultrawide',
    'standee': 'rollup',
    'roll_up': 'rollup',
    'roll-up': 'rollup',
    'infographic': 'rollup',
    '易拉宝': 'rollup',
    '长图': 'rollup',
}

# These describe common project subjects as well as explicit CLI formats.
_TOPIC_ALIASES = {'简历', '名片', '长图', '横幅', '方图', '竖屏', '详情页'}
_DIRECTORY_FORMATS = sorted(
    CANVAS_FORMATS.keys() | (CANVAS_FORMAT_ALIASES.keys() - _TOPIC_ALIASES),
    key=len, reverse=True,
)
# Display names used in older design specs and locks.
_CANVAS_NAMES = {
    **{item['name']: key for key, item in CANVAS_FORMATS.items()},
    '小红书': 'xiaohongshu',
    'Moments/Instagram': 'moments',
    'Story/Vertical': 'story',
    'Horizontal Banner': 'banner',
    'E-Commerce Detail / Rack 1:2': 'ecommerce_detail',
}
_DEFERRED_CANVAS_PREFIX = "Canvas is determined during authoring and recorded in spec_lock.md"
DEFERRED_CANVAS_MESSAGE = f"{_DEFERRED_CANVAS_PREFIX} (Guided Mode) or the first SVG (Quick Mode)."

_DESIGN_SPEC_NAMES = (
    'design_spec.md',
    '设计规范与内容大纲.md',
    'design_specification.md',
    '设计规范.md',
)
_COMMUNICATION_TRACE_KEYS = (
    'audience',
    'objective',
    'core_message',
)


def normalize_canvas_format(format_key: str) -> str:
    """Normalize canvas format key name (supports common aliases)."""
    if not format_key:
        return ''
    key = format_key.strip().lower()
    return CANVAS_FORMAT_ALIASES.get(key, key)


def canvas_format_id(value: str) -> str:
    """Resolve registered keys, aliases and historical Markdown display names."""
    key = _CANVAS_NAMES.get(value.strip(), normalize_canvas_format(value))
    return key if key in CANVAS_FORMATS else 'unknown'


def adaptation_canvas(project: Path, *, strict: bool = False) -> Optional[str]:
    """Return the registered target canvas from analysis/adaptation.json, if present."""
    analysis_dir = project / 'analysis'
    receipt = analysis_dir / 'adaptation.json'
    if not receipt.exists() and not receipt.is_symlink():
        return None
    if analysis_dir.is_symlink() or receipt.is_symlink() or not receipt.is_file():
        if strict:
            raise ValueError(f"Adaptation receipt must be an unlinked regular file: {receipt}")
        return None
    try:
        import json
        payload = json.loads(receipt.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        if strict:
            raise ValueError(f"Invalid analysis/adaptation.json: {exc}") from exc
        return None
    if not isinstance(payload, dict) or payload.get('schema') != 'ppt-master.adaptation.v1':
        if strict:
            raise ValueError(f"Unsupported adaptation schema in {receipt}")
        return None
    target = payload.get('target')
    raw_fmt = target.get('format') if isinstance(target, dict) else None
    if not isinstance(raw_fmt, str) or not raw_fmt.strip():
        if strict:
            raise ValueError(f"Missing target.format in {receipt}")
        return None
    fmt = normalize_canvas_format(raw_fmt)
    if fmt not in CANVAS_FORMATS:
        if strict:
            raise ValueError(f"Unsupported target.format {raw_fmt!r} in {receipt}")
        return None
    return fmt


def initialized_canvas(project: Path) -> Optional[str]:
    """Return the pinned canvas, '' for deferred authoring, or None without a marker."""
    try:
        readme = (project / 'README.md').read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        return adaptation_canvas(project)
    for key, value in field_rows(readme):
        if key == 'Canvas format':
            pinned = canvas_format_id(value)
            return pinned if pinned in CANVAS_FORMATS else ''
    # Older projects used "(Default)" and "(Quick)" after the same marker.
    if any(line.strip().startswith(f'- {_DEFERRED_CANVAS_PREFIX}') for _, line in markdown_lines(readme)):
        return ''
    return adaptation_canvas(project)


def _viewbox_format(viewbox: str) -> str:
    return next((key for key, item in CANVAS_FORMATS.items()
                 if item['viewbox'] == viewbox), 'unknown')


def _artifact_canvas(project: Path, spec_file: Optional[str], svg_files: List[Path]) -> Optional[str]:
    """Prefer authored metadata, then the first page. Custom canvases block suffix guessing."""
    try:
        text = (project / (spec_file or 'spec_lock.md')).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        text = ''
    for block in split_spec_blocks(text).blocks:
        if block.section not in ('II', 'canvas'):
            continue
        fields = {k.lower(): v for k, v in field_rows(text[block.start:block.end])}
        key = canvas_format_id(fields.get('format', ''))
        if key in CANVAS_FORMATS:
            return key
        if fields.get('viewbox'):
            try:
                return _viewbox_format(parse_project_viewbox(fields['viewbox']).canonical)
            except CanvasContractError:
                continue
    if text and (value := project_information(text).get('Canvas Format')):
        key = canvas_format_id(re.sub(r'\s*\(\d+\s*[x×]\s*\d+\)$', '', value))
        if key in CANVAS_FORMATS:
            return key
    for svg in svg_files:
        try:
            return _viewbox_format(read_project_viewbox(svg).canonical)
        except CanvasContractError:
            continue  # The validator reports malformed pages separately.
    return None


def parse_project_name(dir_name: str, *, canvas_format: Optional[str] = None) -> Dict[str, str]:
    """
    Parse project information from the project directory name.

    Args:
        dir_name: Project directory name
        canvas_format: Explicit format limiting suffix removal, or None to infer it

    Returns:
        Dictionary containing name, format, date
    """
    result = {
        'name': dir_name,
        'format': 'unknown',
        'format_name': 'Unknown format',
        'date': 'unknown',
        'date_formatted': 'Unknown date'
    }

    # Extract date (format: _YYYYMMDD)
    date_match = re.search(r'_(\d{8})$', dir_name)
    if date_match:
        date_str = date_match.group(1)
        result['date'] = date_str
        try:
            date_obj = datetime.strptime(date_str, '%Y%m%d')
            result['date_formatted'] = date_obj.strftime('%Y-%m-%d')
        except ValueError:
            pass

    # A pinned banner may follow a topic ending in "youtube" or "linkedin".
    base_name = re.sub(r'_\d{8}$', '', dir_name)
    base_lower = base_name.lower()
    result['name'] = base_name
    for candidate in _DIRECTORY_FORMATS:
        suffix = f'_{candidate}'
        if len(base_name) <= len(suffix) or not base_lower.endswith(suffix):
            continue
        key = normalize_canvas_format(candidate)
        if canvas_format is None or key == canvas_format:
            canvas_format = key
            result['name'] = base_name[:-len(suffix)]
            break
    if canvas_format in CANVAS_FORMATS:
        result['format'] = canvas_format
        result['format_name'] = CANVAS_FORMATS[canvas_format]['name']
    return result


def get_project_info(project_path: str) -> Dict:
    """
    Get detailed project information.

    Args:
        project_path: Project directory path

    Returns:
        Project information dictionary
    """
    project_path = Path(project_path)
    # ``.`` or ``..`` carry no name of their own; parse the real directory name.
    dir_name = project_path.resolve().name

    info = {
        'path': str(project_path),
        'dir_name': dir_name,
        'exists': project_path.exists(),
        'svg_count': 0,
        'has_spec': False,
        'has_readme': False,
        'has_source': False,
        'source_count': 0,
        'spec_file': None,
        'svg_files': []
    }

    if not info['exists']:
        info.update(parse_project_name(dir_name))
        return info

    # Check README.md
    info['has_readme'] = (project_path / 'README.md').exists()

    # Check design specification files (current standard + legacy names)
    for spec_file in _DESIGN_SPEC_NAMES:
        if (project_path / spec_file).exists():
            info['has_spec'] = True
            info['spec_file'] = spec_file
            break

    # Check source documents
    legacy_source_file = project_path / '来源文档.md'
    sources_dir = project_path / 'sources'
    info['has_source'] = legacy_source_file.exists() or sources_dir.exists()

    if sources_dir.exists():
        info['source_count'] = len([p for p in sources_dir.iterdir() if p.is_file()])

    # Count SVG files
    svg_output = project_path / 'svg_output'
    svg_files = []
    if svg_output.exists():
        svg_files = discover_slide_svgs(svg_output)
        info['svg_count'] = len(svg_files)
        info['svg_files'] = [f.name for f in svg_files]

    initialized = initialized_canvas(project_path)
    explicit = initialized or _artifact_canvas(project_path, info['spec_file'], svg_files)
    # Deferred initialization added only a date, never a format suffix.
    info.update(parse_project_name(dir_name, canvas_format='' if initialized == '' else explicit))
    if initialized == '' and explicit in CANVAS_FORMATS:
        info.update(format=explicit, format_name=CANVAS_FORMATS[explicit]['name'])
    if info['format'] in CANVAS_FORMATS:
        info['canvas_info'] = CANVAS_FORMATS[info['format']]

    return info


def validate_communication_trace(
    project_path: str | Path,
    *,
    check_lock: bool = True,
    check_design: bool = True,
) -> List[str]:
    """Validate either or both communication-trace surfaces."""
    root = Path(project_path)
    design_spec = next(
        (root / name for name in _DESIGN_SPEC_NAMES if (root / name).is_file()),
        None,
    )
    if design_spec is None or not (check_lock or check_design):
        return []

    errors: List[str] = []
    lock_path = root / 'spec_lock.md'
    if check_lock:
        if not lock_path.is_file():
            return [
                'Communication trace: missing spec_lock.md with a '
                '## communication section.',
            ]
        try:
            lock_text = lock_path.read_text(encoding='utf-8-sig')
        except OSError as exc:
            return [f'Communication trace: unable to read specification files: {exc}']

        communication_match = re.search(
            r'^##[ \t]+communication[ \t]*$',
            lock_text,
            flags=re.IGNORECASE | re.MULTILINE,
        )
        if communication_match is None:
            errors.append(
                'Communication trace: spec_lock.md must contain a '
                '## communication section.',
            )
        else:
            next_section = re.search(
                r'^##[ \t]+',
                lock_text[communication_match.end():],
                flags=re.MULTILINE,
            )
            section_end = (
                communication_match.end() + next_section.start()
                if next_section
                else len(lock_text)
            )
            communication_block = lock_text[
                communication_match.end():section_end
            ]
            required = _COMMUNICATION_TRACE_KEYS
            if re.search(r'^##[ \t]+project[ \t]*$', lock_text, flags=re.MULTILINE):
                required = (*required, 'primary_language')
            missing_keys = [
                key
                for key in required
                if re.search(
                    rf'^-[ \t]+{re.escape(key)}[ \t]*:',
                    communication_block,
                    flags=re.MULTILINE,
                ) is None
            ]
            if missing_keys:
                errors.append(
                    'Communication trace: spec_lock.md ## communication is '
                    f'missing key line(s): {", ".join(missing_keys)}.',
                )

    if not check_design:
        return errors
    try:
        design_text = design_spec.read_text(encoding='utf-8-sig')
    except OSError as exc:
        return [f'Communication trace: unable to read specification files: {exc}']

    if outline_mode(design_text) == 'unrestricted':
        return errors

    outline_match = re.search(
        r'^##[ \t]+IX\.[ \t]+Content Outline\b.*$',
        design_text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if outline_match is None:
        errors.append(
            'Communication trace: design_spec.md must contain '
            '## IX. Content Outline.',
        )
        return errors
    next_section = re.search(
        r'^##[ \t]+',
        design_text[outline_match.end():],
        flags=re.MULTILINE,
    )
    outline_end = (
        outline_match.end() + next_section.start()
        if next_section
        else len(design_text)
    )
    outline = design_text[outline_match.end():outline_end]
    slide_matches = list(re.finditer(
        r'^#{3,6}[ \t]+Slide[ \t]+([0-9]+|NN)\b.*$',
        outline,
        flags=re.IGNORECASE | re.MULTILINE,
    ))
    if not slide_matches:
        errors.append(
            'Communication trace: design_spec.md §IX contains no Slide blocks.',
        )
        return errors

    missing_moves = []
    missing_relationships = []
    for index, slide_match in enumerate(slide_matches):
        block_end = (
            slide_matches[index + 1].start()
            if index + 1 < len(slide_matches)
            else len(outline)
        )
        slide_block = outline[slide_match.end():block_end]
        if re.search(
            r'^[ \t]*-[ \t]+(?:\*\*)?Audience move(?:\*\*)?[ \t]*:[ \t]*\S',
            slide_block,
            flags=re.IGNORECASE | re.MULTILINE,
        ) is None:
            missing_moves.append(slide_match.group(1))
        if re.search(
            r'^[ \t]*-[ \t]+(?:\*\*)?Relationships(?:\*\*)?[ \t]*:[ \t]*\S',
            slide_block,
            flags=re.IGNORECASE | re.MULTILINE,
        ) is None:
            missing_relationships.append(slide_match.group(1))
    if missing_moves:
        errors.append(
            'Communication trace: every design_spec.md §IX Slide block must '
            'contain an Audience move line; missing on Slide '
            f'{", ".join(missing_moves)}.',
        )
    if missing_relationships:
        errors.append(
            'Communication trace: every design_spec.md §IX Slide block must '
            'contain a Relationships line; missing on Slide '
            f'{", ".join(missing_relationships)}.',
        )
    return errors


def _outline_slide_numbers(design_text: str) -> List[int] | None:
    """Return the Slide numbers named in design_spec §IX, or None without a planned §IX."""
    if outline_mode(design_text) == 'unrestricted':
        return None
    outline_match = re.search(
        r'^##[ \t]+IX\.[ \t]+Content Outline\b.*$',
        design_text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if outline_match is None or is_reference_heading(outline_match.group(0)):
        return None
    next_section = re.search(
        r'^##[ \t]+',
        design_text[outline_match.end():],
        flags=re.MULTILINE,
    )
    outline_end = (
        outline_match.end() + next_section.start()
        if next_section
        else len(design_text)
    )
    return [
        int(match.group(1))
        for match in re.finditer(
            r'^#{3,6}[ \t]+Slide[ \t]+([0-9]+)\b',
            design_text[outline_match.end():outline_end],
            flags=re.IGNORECASE | re.MULTILINE,
        )
    ]


def validate_slide_numbers(
    svg_files: List[Path], page_count: str = 'unrestricted', *, partial_roster: bool = False,
) -> List[str]:
    """Require unique positive page numbers now and full coverage at release."""
    try:
        lower, upper = page_count_bounds(page_count)
    except ValueError as exc:
        return [f'Outline roster: {exc}']
    pages: Dict[int, str] = {}
    errors = []
    for path in svg_files:
        match = re.match(r'[0-9]+', path.stem)
        if not match or int(match[0]) == 0:
            errors.append(f'Outline roster: {path.name} needs a positive page number prefix.')
            continue
        number = int(match[0])
        if number in pages:
            errors.append(f'Outline roster: duplicate page {number:02d} in {pages[number]} and {path.name}.')
        elif upper is not None and number > upper:
            errors.append(f'Outline roster: {path.name} exceeds Page Count {page_count}.')
        pages[number] = path.name
    if not partial_roster:
        if len(pages) < lower:
            errors.append(f'Outline roster: Page Count {page_count} requires at least {lower} SVG page(s).')
        for expected, number in enumerate(sorted(pages), 1):
            if number != expected:
                errors.append(f'Outline roster: no SVG for Slide {expected:02d} before {pages[number]}.')
                break
    return errors


def validate_outline_roster(project_path: str | Path, *, partial_roster: bool = False) -> List[str]:
    """Compare the svg_output/ roster with §I Page Count or planned §IX slides.

    A revision round that inserts, drops, or renumbers a page can leave the
    outline naming a page that no SVG carries (or an SVG the outline never
    planned) while every per-file check still passes. Legacy planned projects
    keep the pre-authoring exemption for an empty roster.
    """
    root = Path(project_path)
    design_spec = next(
        (root / name for name in _DESIGN_SPEC_NAMES if (root / name).is_file()),
        None,
    )
    svg_output = root / 'svg_output'
    if design_spec is None:
        return []
    try:
        design_text = design_spec.read_text(encoding='utf-8-sig')
    except OSError as exc:
        return [f'Outline roster: unable to read {design_spec.name}: {exc}']
    info = project_information(design_text)
    files = discover_slide_svgs(svg_output)
    if info.get('Outline Mode') == 'unrestricted':
        return validate_slide_numbers(files, info.get('Page Count', ''), partial_roster=partial_roster)
    if not files:
        return []
    errors = validate_slide_numbers(files, partial_roster=partial_roster)
    if errors or partial_roster:
        return errors
    svg_numbers = {int(re.match(r'[0-9]+', path.stem)[0]) for path in files}
    outline_numbers = _outline_slide_numbers(design_text)
    if not outline_numbers:
        return []
    planned = set(outline_numbers)
    missing = sorted(planned - svg_numbers)
    extra = sorted(svg_numbers - planned)
    if not missing and not extra:
        return []
    parts = [
        f'Outline roster: {design_spec.name} §IX names {len(planned)} slide(s) '
        f'but svg_output/ holds {len(svg_numbers)};'
    ]
    if missing:
        parts.append(
            'no SVG for Slide ' + ', '.join(f'{n:02d}' for n in missing) + ';'
        )
    if extra:
        parts.append(
            'no §IX block for page ' + ', '.join(f'{n:02d}' for n in extra) + ';'
        )
    parts.append(
        'renumber the outline, the lock page keys, and the sidecar together '
        'with the pages.'
    )
    return [' '.join(parts)]


_SLIDE_JUMP_RE = re.compile(r'#slide-([1-9][0-9]*)\b')
_EXTERNAL_LINK_RE = re.compile(r'\b(?:[a-z][a-z0-9+.-]*://|mailto:|tel:)[^\s<>"`「」『』（）()]+', re.IGNORECASE)
_LINK_TRAIL_CHARS = ';,.;，。、）)]`'


def _outline_hyperlink_lines(design_text: str) -> Dict[int, str | None]:
    """Map each planned §IX Slide number to its ``Hyperlinks`` line (continuation lines joined)."""
    if outline_mode(design_text) == 'unrestricted':
        return {}
    outline_match = re.search(
        r'^##[ \t]+IX\.[ \t]+Content Outline\b.*$',
        design_text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if outline_match is None or is_reference_heading(outline_match.group(0)):
        return {}
    next_section = re.search(r'^##[ \t]+', design_text[outline_match.end():], flags=re.MULTILINE)
    outline_end = (
        outline_match.end() + next_section.start() if next_section else len(design_text)
    )
    outline = design_text[outline_match.end():outline_end]
    slide_matches = list(re.finditer(
        r'^#{3,6}[ \t]+Slide[ \t]+([0-9]+)\b.*$',
        outline,
        flags=re.IGNORECASE | re.MULTILINE,
    ))
    lines_by_slide: Dict[int, str | None] = {}
    for index, slide_match in enumerate(slide_matches):
        block_end = (
            slide_matches[index + 1].start() if index + 1 < len(slide_matches) else len(outline)
        )
        block_lines = outline[slide_match.end():block_end].splitlines()
        value = None
        for position, line in enumerate(block_lines):
            field = re.match(
                r'^[ \t]*-[ \t]+(?:\*\*)?Hyperlinks(?:[ \t]*\([^)]*\))?(?:\*\*)?[ \t]*[:：](.*)$',
                line,
                flags=re.IGNORECASE,
            )
            if field is None:
                continue
            parts = [field.group(1)]
            for continuation in block_lines[position + 1:]:
                if not continuation.strip() or not continuation.startswith((' ', '\t')):
                    break
                parts.append(continuation)
            value = ' '.join(parts)
            break
        lines_by_slide[int(slide_match.group(1))] = value
    return lines_by_slide


def _svg_hyperlink_targets(svg_file: Path) -> Tuple[set, set] | None:
    """Return (same-deck slide numbers, external hrefs) of an SVG's anchors, or None if unreadable."""
    try:
        root = ET.parse(svg_file).getroot()
    except (OSError, ET.ParseError):
        return None
    slides, externals = set(), set()
    for anchor in root.iter():
        if anchor.tag not in ('a', '{http://www.w3.org/2000/svg}a'):
            continue
        href = anchor.get('href', anchor.get('{http://www.w3.org/1999/xlink}href', '')).strip()
        jump = _SLIDE_JUMP_RE.fullmatch(href)
        if jump:
            slides.add(int(jump.group(1)))
        elif href:
            externals.add(href)
    return slides, externals


def validate_outline_hyperlinks(project_path: str | Path) -> List[str]:
    """Compare each page's hyperlink anchors with its design_spec §IX ``Hyperlinks`` line.

    ``#slide-N`` is an absolute page number, so a page inserted, dropped, or
    moved shifts every jump after it while each target stays inside the
    roster and passes the per-file range check. The §IX line names the
    planned targets in the same ``#slide-N`` form; a page whose anchors and
    plan disagree is reported. Pages with neither are skipped.
    """
    root = Path(project_path)
    design_spec = next(
        (root / name for name in _DESIGN_SPEC_NAMES if (root / name).is_file()),
        None,
    )
    svg_output = root / 'svg_output'
    if design_spec is None or not svg_output.is_dir():
        return []
    try:
        design_text = design_spec.read_text(encoding='utf-8-sig')
    except OSError as exc:
        return [f'Outline hyperlinks: unable to read {design_spec.name}: {exc}']
    planned_lines = _outline_hyperlink_lines(design_text)
    if not planned_lines:
        return []
    errors = []
    for svg_file in discover_slide_svgs(svg_output):
        match = re.match(r'(\d+)', svg_file.name)
        if not match:
            continue
        number = int(match.group(1))
        targets = _svg_hyperlink_targets(svg_file)
        if targets is None or number not in planned_lines:
            continue
        svg_slides, svg_externals = targets
        line = planned_lines[number]
        if line is None:
            if svg_slides or svg_externals:
                errors.append(
                    f'Outline hyperlinks: {svg_file.name} carries hyperlinks but '
                    f'{design_spec.name} §IX Slide {number:02d} has no Hyperlinks line; '
                    'record each target there (same-deck jumps as #slide-N).'
                )
            continue
        planned_slides = {int(n) for n in _SLIDE_JUMP_RE.findall(line)}
        planned_externals = {
            found.group(0).rstrip(_LINK_TRAIL_CHARS)
            for found in _EXTERNAL_LINK_RE.finditer(line)
        }
        if planned_slides != svg_slides:
            def _fmt(numbers: set) -> str:
                return ', '.join(f'#slide-{n}' for n in sorted(numbers)) or '(none)'
            errors.append(
                f'Outline hyperlinks: {svg_file.name} jumps to {_fmt(svg_slides)} but '
                f'{design_spec.name} §IX Slide {number:02d} plans {_fmt(planned_slides)}; '
                'retarget the anchors or the plan so both name the current roster.'
            )
        if planned_externals != svg_externals:
            def _fmt_links(links: set) -> str:
                return ', '.join(sorted(links)) or '(none)'
            errors.append(
                f'Outline hyperlinks: {svg_file.name} links to {_fmt_links(svg_externals)} but '
                f'{design_spec.name} §IX Slide {number:02d} plans {_fmt_links(planned_externals)}.'
            )
    return errors


def is_compiled_lock(text: str) -> bool:
    """Identify compiler output independently of the shared v1 marker."""
    return bool(re.search(r"^##[ \t]+project[ \t]*$", text, re.M))


def missing_design_error(project: Path, lock_text: Optional[str] = None) -> Optional[str]:
    """Require the canonical design source for locks containing a project section."""
    if (project / "design_spec.md").is_file():
        return None
    if lock_text is None:
        lock = project / "spec_lock.md"
        if not lock.is_file():
            return None
        try:
            lock_text = lock.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            return f"Cannot read spec_lock.md: {exc}"
    if is_compiled_lock(lock_text):
        return "Missing design_spec.md for compiled spec_lock.md. Restore the design source and run compile-lock."
    return None


def validate_project_structure(
    project_path: str,
    verbose: bool = False,
    *,
    validate_communication: bool = True,
) -> Tuple[bool, List[str], List[str]]:
    """
    Validate project structure completeness.

    Args:
        project_path: Project directory path
        verbose: Whether to show detailed fix suggestions
        validate_communication: Whether to run the communication trace check

    Returns:
        (is_valid, error_list, warning_list)
    """
    project_path = Path(project_path)
    errors = []
    warnings = []

    # Try to import error helper
    try:
        from error_helper import ErrorHelper
        use_helper = True
    except ImportError:
        use_helper = False

    # Check if directory exists
    if not project_path.exists():
        msg = f"Project directory does not exist: {project_path}"
        if use_helper and verbose:
            msg += "\n" + ErrorHelper.format_error_message('missing_directory',
                                                           {'project_path': str(project_path)})
        errors.append(msg)
        return False, errors, warnings

    if not project_path.is_dir():
        errors.append(f"Not a valid directory: {project_path}")
        return False, errors, warnings

    # Quick Mode deliberately omits both files.
    has_spec = any((project_path / name).is_file() for name in _DESIGN_SPEC_NAMES)
    guided = has_spec or (project_path / 'spec_lock.md').is_file()
    if guided and not (project_path / 'README.md').exists():
        msg = "Missing README.md (optional project notes and initialization metadata)"
        if use_helper and verbose:
            msg += "\n" + ErrorHelper.format_error_message('missing_readme',
                                                           {'project_path': str(project_path)})
        warnings.append(msg)

    if error := missing_design_error(project_path):
        errors.append(error)
    elif guided and not has_spec:
        msg = "Missing design specification file (suggested filename: design_spec.md)"
        if use_helper and verbose:
            msg += "\n" + ErrorHelper.format_error_message('missing_spec')
        warnings.append(msg)
    elif has_spec and validate_communication:
        errors.extend(validate_communication_trace(project_path))

    # Check svg_output directory
    svg_output = project_path / 'svg_output'
    if not svg_output.exists():
        msg = "Missing svg_output directory"
        if use_helper and verbose:
            msg += "\n" + \
                ErrorHelper.format_error_message('missing_svg_output')
        errors.append(msg)
    elif not svg_output.is_dir():
        errors.append("svg_output is not a directory")
    else:
        # Check for SVG files
        svg_files = list(svg_output.glob('*.svg'))
        if not svg_files:
            msg = "svg_output directory is empty, no SVG files found"
            if use_helper and verbose:
                msg += "\n" + \
                    ErrorHelper.format_error_message('empty_svg_output')
            warnings.append(msg)
        else:
            # Validate SVG file naming (consistent with project_manager.py)
            for svg_file in svg_files:
                if not re.match(r'^[0-9]+(?:_.+)?\.svg$', svg_file.name):
                    msg = f"Non-standard SVG file naming: {svg_file.name}"
                    if use_helper and verbose:
                        msg += "\n" + ErrorHelper.format_error_message('invalid_svg_naming',
                                                                       {'file_name': svg_file.name})
                    warnings.append(msg)

    # Check directory naming format (``.`` has no name of its own)
    dir_name = project_path.resolve().name
    if not re.search(r'_\d{8}$', dir_name):
        msg = f"Directory name missing date suffix (_YYYYMMDD): {dir_name}"
        if use_helper and verbose:
            msg += "\n" + \
                ErrorHelper.format_error_message('missing_project_date')
        warnings.append(msg)

    is_valid = len(errors) == 0
    return is_valid, errors, warnings


def validate_svg_viewbox(svg_files: List[Path], expected_format: Optional[str] = None) -> List[str]:
    """
    Validate the viewBox settings of SVG files.

    Args:
        svg_files: List of SVG files
        expected_format: Expected canvas format (e.g. 'ppt169')

    Returns:
        List of warnings
    """
    warnings = []
    viewboxes = {}

    # Determine expected viewBox
    expected_viewbox = None
    expected_format = normalize_canvas_format(expected_format or '')
    if expected_format and expected_format in CANVAS_FORMATS:
        expected_viewbox = parse_project_viewbox(
            CANVAS_FORMATS[expected_format]['viewbox'],
            context=f"canvas format {expected_format!r}",
        )

    for svg_file in svg_files:
        try:
            viewbox = read_project_viewbox(svg_file)
        except CanvasContractError as exc:
            warnings.append(str(exc))
            continue
        viewboxes[svg_file.name] = viewbox
        if expected_viewbox and viewbox != expected_viewbox:
            warnings.append(
                f"{svg_file.name}: root viewBox '{viewbox.canonical}' must match "
                f"project format '{expected_format}' ({expected_viewbox.canonical})"
            )

    # Check for multiple different viewBoxes
    distinct = {viewbox for viewbox in viewboxes.values()}
    if len(distinct) > 1:
        details = ", ".join(
            f"{name}={viewbox.canonical}"
            for name, viewbox in sorted(viewboxes.items())
        )
        warnings.append(
            "All project SVG root viewBoxes must match; found " + details
        )

    return warnings


def find_all_projects(base_dir: str) -> List[Path]:
    """
    Find all projects under the specified directory.

    Args:
        base_dir: Base directory path

    Returns:
        List of project directories
    """
    base_path = Path(base_dir)
    if not base_path.exists():
        return []

    projects = []
    for item in base_path.iterdir():
        if item.is_dir() and not item.name.startswith('.'):
            # Check if it's a valid project directory (contains svg_output or design spec)
            has_svg_output = (item / 'svg_output').exists()
            has_spec = any((item / f).exists() for f in
                           ['design_spec.md', '设计规范与内容大纲.md', 'design_specification.md', '设计规范.md'])

            if has_svg_output or has_spec:
                projects.append(item)

    return sorted(projects)


def format_file_size(size_bytes: int) -> str:
    """
    Format file size.

    Args:
        size_bytes: File size in bytes

    Returns:
        Formatted file size string
    """
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} TB"


def get_project_stats(project_path: str) -> Dict:
    """
    Get project statistics.

    Args:
        project_path: Project directory path

    Returns:
        Statistics dictionary
    """
    project_path = Path(project_path)
    stats = {
        'total_files': 0,
        'svg_files': 0,
        'md_files': 0,
        'html_files': 0,
        'total_size': 0,
        'svg_size': 0
    }

    if not project_path.exists():
        return stats

    for file in project_path.rglob('*'):
        if file.is_file():
            stats['total_files'] += 1
            file_size = file.stat().st_size
            stats['total_size'] += file_size

            if file.suffix == '.svg':
                stats['svg_files'] += 1
                stats['svg_size'] += file_size
            elif file.suffix == '.md':
                stats['md_files'] += 1
            elif file.suffix == '.html':
                stats['html_files'] += 1

    return stats


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for the diagnostic entry point."""
    parser = argparse.ArgumentParser(description="Inspect and validate a PPT Master project.")
    parser.add_argument("project_path", help="Project directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the diagnostic CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    project_path = args.project_path
    info = get_project_info(project_path)

    print(f"\nProject Info: {info['dir_name']}")
    print("=" * 60)
    print(f"Project Name: {info['name']}")
    print(f"Canvas Format: {info['format_name']} ({info['format']})")
    print(f"Created: {info['date_formatted']}")
    print(f"SVG Files: {info['svg_count']}")
    print(f"README: {'Yes' if info['has_readme'] else 'No'}")
    print(f"Design Spec: {'Yes' if info['has_spec'] else 'No'}")

    print("\nValidation Results:")
    print("-" * 60)
    is_valid, errors, warnings = validate_project_structure(project_path)

    if errors:
        print("[ERROR]")
        for error in errors:
            print(f"  - {error}")

    if warnings:
        print("[WARN]")
        for warning in warnings:
            print(f"  - {warning}")

    if is_valid and not warnings:
        print("[OK] Project structure is complete, no issues found")
    return 0 if is_valid else 1


if __name__ == '__main__':
    raise SystemExit(main())
