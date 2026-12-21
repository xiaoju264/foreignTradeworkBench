"""High-fidelity editable grid reconstructor for ruled and mixed-layout trade documents."""

import base64
import io
import re
from statistics import median

from PIL import Image

from .intake import (
    DOC_TITLE_MAP,
    _group_blocks,
    extract_spatial_candidates,
    infer_number_style,
    is_summary_text,
    items_from_layout,
    match_field_label,
    match_item_header,
    normal,
)
from .native_template import _watermark
from .templates import cell, row, validate_template

TOTAL_FIELD_MAP = {
    "quantity": ("total.total_quantity", "总数量"),
    "packages": ("total.total_packages", "总件数"),
    "net_weight": ("total.total_net_weight", "总净重"),
    "gross_weight": ("total.total_gross_weight", "总毛重"),
    "cbm": ("total.total_cbm", "总体积"),
    "amount": ("total.total_amount", "总金额"),
}

SPECIAL_HEADER_FIELDS = {
    "plno": ("packing_list_no", "装箱单号"),
    "packinglistno": ("packing_list_no", "装箱单号"),
    "refno": ("reference_no", "参考号"),
    "tradeterm": ("incoterm", "贸易术语"),
    "tradeterms": ("incoterm", "贸易术语"),
    "totalmeasurement": ("total.total_cbm", "总体积"),
    "shipper": ("seller_name", "发货人"),
    "consignee": ("consignee", "收货人"),
    "notifyparty": ("notify", "通知方"),
}


def _png(image):
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return base64.b64encode(out.getvalue()).decode()


def _clusters(values, gap=4):
    groups = []
    for value in sorted(set(int(round(v)) for v in values)):
        if groups and value - groups[-1][-1] <= gap:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [round(median(g)) for g in groups]


def _hex(rgb):
    return "".join(f"{max(0, min(255, int(round(c)))):02X}" for c in rgb[:3])


def _luminance(hex_color):
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return 0.299 * r + 0.587 * g + 0.114 * b


def _sample_fill(pixels, x1, y1, x2, y2):
    """Sample background color of a cell while avoiding dark text strokes and border lines."""
    import numpy as np
    h, w = pixels.shape[:2]
    pad_x = min(4, max(1, (x2 - x1) // 8))
    pad_y = min(4, max(1, (y2 - y1) // 8))
    ax, bx = max(0, int(x1) + pad_x), min(w, int(x2) - pad_x)
    ay, by = max(0, int(y1) + pad_y), min(h, int(y2) - pad_y)
    if bx <= ax or by <= ay:
        ax, bx = max(0, int(x1)), min(w, max(int(x1) + 1, int(x2)))
        ay, by = max(0, int(y1)), min(h, max(int(y1) + 1, int(y2)))
    patch = pixels[ay:by, ax:bx]
    if not patch.size:
        return None
    flat = patch.reshape(-1, 3)
    # Use upper-middle luminance pixels (65th-85th percentile) to exclude dark text and thin rules.
    lum = flat.mean(axis=1)
    q_low, q_high = np.percentile(lum, [55, 90])
    selected = flat[(lum >= q_low) & (lum <= q_high)]
    if not len(selected):
        selected = flat
    color = _hex(np.median(selected, axis=0))
    # Treat neutral white / photographed light-gray paper as transparent (keep genuinely tinted/colored fills).
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    sat = max(r, g, b) - min(r, g, b)
    if (r >= 245 and g >= 245 and b >= 245) or (min(r, g, b) >= 218 and sat <= 11):
        return None
    return color


def _sample_ink(pixels, box, fill_hex):
    import numpy as np
    if fill_hex and _luminance(fill_hex) < 135:
        return "FFFFFF"
    h, w = pixels.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in box]
    patch = pixels[max(0, y1):min(h, max(y1 + 1, y2)), max(0, x1):min(w, max(x1 + 1, x2))]
    if not patch.size:
        return "162A40"
    flat = patch.reshape(-1, 3)
    lum = flat.mean(axis=1)
    dark = flat[lum <= np.percentile(lum, 18)]
    if not len(dark):
        return "162A40"
    color = _hex(np.median(dark, axis=0))
    return '162A40' if _luminance(color) > 150 else color


def _edge_border(line_mask, pixels, orient, coord, start, end):
    """Check if a continuous border rule lies along a cell edge; return (hex_color, style_name) or None."""
    import numpy as np
    h, w = line_mask.shape[:2]
    start, end = int(start), int(end)
    if end - start < 6:
        return None
    if orient == "h":
        y0, y1 = max(0, int(coord) - 3), min(h, int(coord) + 4)
        x0, x1 = max(0, start + 2), min(w, end - 2)
        if x1 <= x0 or y1 <= y0:
            return None
        strip = line_mask[y0:y1, x0:x1] > 0
        coverage = strip.any(axis=0).mean()
        if coverage < 0.55:
            return None
        thickness = strip.sum(axis=0).mean()
        rgb_patch = pixels[y0:y1, x0:x1][strip]
    else:
        x0, x1 = max(0, int(coord) - 3), min(w, int(coord) + 4)
        y0, y1 = max(0, start + 2), min(h, end - 2)
        if x1 <= x0 or y1 <= y0:
            return None
        strip = line_mask[y0:y1, x0:x1] > 0
        coverage = strip.any(axis=1).mean()
        if coverage < 0.55:
            return None
        thickness = strip.sum(axis=1).mean()
        rgb_patch = pixels[y0:y1, x0:x1][strip]
    color = _hex(np.median(rgb_patch, axis=0)) if len(rgb_patch) else "708090"
    if _luminance(color) > 220:
        color = "A4B2BD"
    border_style = "medium" if thickness >= 2.8 else "thin"
    return color, border_style


def _detect_header_logo(image, blocks, table_top):
    """Detect an independent non-text graphic/logo in the top header area."""
    import cv2
    import numpy as np
    width, height = image.size
    top_limit = max(40, min(int(table_top), int(height * 0.25)))
    if top_limit < 45:
        return None
    arr = np.asarray(image)[:top_limit, :]
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    # Mask out OCR text boxes with small padding
    text_mask = np.zeros((top_limit, width), dtype=np.uint8)
    for b in blocks:
        x1, y1, x2, y2 = b["box"]
        if y1 < top_limit:
            cv2.rectangle(text_mask, (max(0, x1 - 4), max(0, y1 - 4)), (min(width, x2 + 4), min(top_limit, y2 + 4)), 255, -1)
    # Detect non-background, colorful or graphic pixels outside text boxes
    bg = np.percentile(arr.reshape(-1, 3), 85, axis=0)
    dist = np.abs(arr.astype(float) - bg[None, None, :]).mean(axis=2)
    sat = arr.max(axis=2).astype(int) - arr.min(axis=2).astype(int)
    fg = (((dist > 28) | (sat > 35)) & (text_mask == 0)).astype(np.uint8) * 255
    # Remove thin horizontal/vertical rules
    h_rules = cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, width // 12), 1)))
    v_rules = cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, top_limit // 2))))
    fg = cv2.subtract(fg, cv2.dilate(h_rules | v_rules, np.ones((3, 3), np.uint8)))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        area = cw * ch
        if cw < 24 or ch < 24 or cw > width * 0.35 or ch > top_limit * 0.85:
            continue
        fill_ratio = cv2.countNonZero(fg[y:y + ch, x:x + cw]) / max(1, area)
        if fill_ratio < 0.12 or fill_ratio > 0.96:
            continue
        # Prefer compact left/right header logos
        if best is None or area > best[4]:
            best = (x, y, x + cw, y + ch, area)
    if best is None:
        return None
    x1, y1, x2, y2, _ = best
    crop = image.crop((max(0, x1 - 2), max(0, y1 - 2), min(width, x2 + 2), min(height, y2 + 2)))
    return {"box": (x1, y1, x2, y2), "data": _png(crop), "width": crop.width, "height": crop.height}


def _head_key(text):
    s = str(text or "").strip()
    if not re.match(r"^P/L\s", s, re.I):
        s = re.split(r"[/／：:]", s, maxsplit=1)[0]
    else:
        s = s.replace("P/L", "PL").split("/")[0]
    return normal(s)


def _match_party_sublabel(text, block, blocks, width, height):
    key = _head_key(text)
    if key not in {"add", "address", "appd", "tel", "telephone", "phone", "email", "e-mail", "web", "website", "contact"}:
        return None
    x1, y1, _, _ = block["box"]
    party_headers = [b for b in blocks if _head_key(b["text"]) in {"shipper", "consignee", "seller", "buyer", "exporter", "from", "to"}]
    preceding = [b for b in party_headers if b["box"][1] < y1 and abs(b["box"][0] - x1) < width * 0.25 and y1 - b["box"][1] < height * 0.20]
    party = _head_key(max(preceding, key=lambda b: b["box"][1])["text"]) if preceding else "seller"
    role = "consignee" if party == "consignee" else "buyer" if party in {"buyer", "to"} else "seller"
    suffix = ("address" if key in {"add", "address", "appd"}
              else "phone" if key in {"tel", "telephone", "phone"}
              else "email" if key in {"email", "e-mail"}
              else "contact" if key == "contact" else "website")
    role_cn = {"seller": "发货人/公司", "buyer": "客户", "consignee": "收货人"}[role]
    suf_cn = {"address": "地址", "phone": "电话", "email": "邮箱", "contact": "联系人", "website": "网址"}[suffix]
    return f"{role}_{suffix}", role_cn + suf_cn


def _classify_label_block(block, blocks, width, height, table_bottom):
    """Classify an OCR block outside the detail table as a field label or placeholder."""
    text = str(block["text"]).strip()
    if not text:
        return None
    # Company name placeholder lines
    if re.fullmatch(r"COMPANY\s+NAME\s+CO[.,\s]+LTD\.?", text, re.I) or text == "公司名称有限公司":
        key = "seller_name_cn" if text == "公司名称有限公司" else "seller_name"
        return ("replace", key, "中文公司名称" if key.endswith("_cn") else "公司英文名称")
    # Inline Label: Value in one block
    split = re.split(r"[:：]", text, maxsplit=1)
    if len(split) == 2 and split[1].strip():
        party_sub = _match_party_sublabel(split[0], block, blocks, width, height)
        if party_sub:
            return ("inline", party_sub[0], party_sub[1], split[0] + (":" if ":" in text else "：") + " ")
        fk = match_field_label(split[0], allow_short_party=False)
        if fk:
            full_key = ("total." if fk.startswith("total_") else "") + fk
            return ("inline", full_key, split[0].strip(), split[0] + (":" if ":" in text else "：") + " ")
    # Standalone label followed by blank/value area on its right
    party_sub = _match_party_sublabel(text, block, blocks, width, height)
    if party_sub:
        return ("label_right", party_sub[0], party_sub[1])
    hk = _head_key(text)
    if hk in SPECIAL_HEADER_FIELDS:
        fk, fl = SPECIAL_HEADER_FIELDS[hk]
        return ("label_right", fk, fl)
    fk = match_field_label(text, allow_short_party=False)
    if fk:
        full_key = ("total." if fk.startswith("total_") else "") + fk
        return ("label_right", full_key, text.strip("：: "))
    # Generic custom labeled blank ending with colon above table bottom
    if re.search(r"[:：]\s*$", text) and block["box"][1] <= table_bottom + 40:
        desc = re.sub(r"[:：]+$", "", text).strip()
        slug = re.sub(r"[^\w]+", "_", desc.casefold()).strip("_")[:60]
        if slug:
            return ("label_right", "custom_" + slug, desc)
    return None


def reconstruct_ruled_template(name, doc_type, image, blocks, horizontal_mask, vertical_mask, hlines, vlines, table_info):
    """Reconstruct a ruled/mixed document preserving its true geometry, merges, colors, borders, logos & watermarks."""
    import numpy as np
    width, height = image.size
    pixels = np.asarray(image)
    xs, table_top, table_bottom, capacity, known_headers = table_info

    # Infer document type from the main title block (ignore field labels containing colons)
    title_detected = False
    for b in blocks[:12]:
        txt = str(b["text"]).strip()
        if ":" in txt or "：" in txt or len(txt) > 55:
            continue
        up = txt.upper()
        for title_kw, code in sorted(DOC_TITLE_MAP.items(), key=lambda kv: len(kv[0]), reverse=True):
            if title_kw == up or title_kw in up:
                doc_type = code
                title_detected = True
                break
        if title_detected:
            break

    # Determine the table header top boundary
    header_text_top = min(b['box'][1] for b in known_headers)
    above_rules = [y for _, y, w, h in hlines if y <= header_text_top + 4 and y >= header_text_top - height * 0.08 and w >= (xs[-1] - xs[0]) * 0.45]
    table_header_top = max(above_rules) if above_rules else max(0, header_text_top - 8)

    # Map each detail table column (between xs[i] and xs[i+1]) to its item field and bilingual header text
    col_defs = []
    header_blocks_in_band = [b for b in blocks if table_header_top - 6 <= (b['box'][1] + b['box'][3]) / 2 <= table_top + 6]
    for idx, (left, right) in enumerate(zip(xs, xs[1:])):
        col_blocks = sorted(
            [b for b in header_blocks_in_band if left - 4 <= (b['box'][0] + b['box'][2]) / 2 <= right + 4],
            key=lambda b: (b['box'][1], b['box'][0]),
        )
        combined_text = "\n".join(b["text"].strip() for b in col_blocks if b["text"].strip())
        item_key = None
        for b in col_blocks:
            k = match_item_header(b['text'], include_extra=True)
            if k:
                item_key = k
                break
        if not item_key and combined_text:
            item_key = match_item_header(combined_text.replace('\n', ' '), include_extra=True)
        if not item_key:
            item_key = f"custom_col_{idx + 1}"
        label_text = combined_text or item_key
        col_defs.append({
            "left": left, "right": right, "key": item_key,
            "header_text": label_text, "blocks": col_blocks,
        })

    # Locate optional total row immediately below table_bottom
    end_rules = [y for _, y, w, h in hlines if table_bottom + 12 < y < table_bottom + height * 0.11 and w >= (xs[-1] - xs[0]) * 0.45 and h <= 10]
    total_bottom = min(end_rules) if end_rules else None
    if total_bottom is None:
        tot_blk = next((b for b in blocks if b['box'][1] >= table_bottom - 4 and b['box'][1] <= table_bottom + height * 0.08 and is_summary_text(b['text'])), None)
        if tot_blk:
            total_bottom = min(height, tot_blk['box'][3] + 10)

    # Identify all blocks above the table header and below the table/total band
    above_blocks = [b for b in blocks if (b['box'][1] + b['box'][3]) / 2 < table_header_top - 2]
    total_band_blocks = [b for b in blocks if total_bottom is not None and table_bottom - 2 <= (b['box'][1] + b['box'][3]) / 2 <= total_bottom + 2]
    below_start = total_bottom if total_bottom is not None else table_bottom
    below_blocks = [b for b in blocks if (b['box'][1] + b['box'][3]) / 2 > below_start + 2]

    # Compute label-value pairs & editable regions in the above/below bands
    bound_regions = []  # list of dicts: {field, label, rect, kind, prefix, source_block}
    consumed_blocks = set()

    def _find_value_right(block, zone_blocks, max_y_limit):
        x1, y1, x2, y2 = block["box"]
        cy = (y1 + y2) / 2
        right = min([x for x, y, w, h in vlines if x > x2 + 10 and y - 6 <= cy <= y + h + 6] or [xs[-1]])
        following = [b for b in zone_blocks if b is not block and b['box'][0] > x2 + 8 and abs((b['box'][1] + b['box'][3]) / 2 - cy) < max(12, (y2 - y1) * 0.55)]
        value_block = None
        if following:
            nearest = min(following, key=lambda b: b['box'][0])
            # If the next block on the same row is itself a label, stop before it; otherwise it may be a filled sample value!
            if _classify_label_block(nearest, blocks, width, height, table_bottom) is not None:
                right = min(right, nearest['box'][0] - 6)
            else:
                value_block = nearest
                further = [b['box'][0] for b in following if b is not nearest]
                if further:
                    right = min(right, min(further) - 6)
        underlines = [v for v in hlines if v[0] + v[2] > x2 + width * 0.06 and v[0] < right and abs(v[1] - (y2 - 2)) < max(16, height * 0.015) and v[3] < 8]
        start = x2 + max(5, width * 0.005)
        has_underline = False
        if underlines:
            line = min(underlines, key=lambda v: abs(v[1] - y2))
            start = max(start, line[0] + 2)
            right = min(right, line[0] + line[2] - 2)
            has_underline = True
        if right - start >= width * 0.03:
            return (int(round(start)), int(max(0, y1 - 2)), int(round(right)), int(min(max_y_limit, y2 + 4))), value_block, has_underline
        return None, None, False

    for zone_blocks, max_y in ((above_blocks, table_header_top), (below_blocks, height)):
        for b in zone_blocks:
            if id(b) in consumed_blocks:
                continue
            info = _classify_label_block(b, blocks, width, height, table_bottom)
            if not info:
                continue
            kind = info[0]
            if kind == "replace":
                _, fk, fl = info
                consumed_blocks.add(id(b))
                bound_regions.append({"kind": "replace", "field": fk, "label": fl, "rect": tuple(b["box"]), "block": b, "underline": False})
            elif kind == "inline":
                _, fk, fl, pref = info
                consumed_blocks.add(id(b))
                bound_regions.append({"kind": "inline", "field": fk, "label": fl, "prefix": pref, "rect": tuple(b["box"]), "block": b, "underline": False})
            elif kind == "label_right":
                _, fk, fl = info
                vrect, vblock, has_ul = _find_value_right(b, zone_blocks, max_y)
                if vrect is not None:
                    if vblock is not None:
                        consumed_blocks.add(id(vblock))
                    bound_regions.append({"kind": "value_cell", "field": fk, "label": fl, "rect": vrect, "block": vblock, "label_block": b, "underline": has_ul})

    # Handle multi-line Remarks underlines below table
    remark_blk = next((b for b in below_blocks if _head_key(b['text']) in {'remarks', 'remark', 'notes', 'note', '备注'}), None)
    if remark_blk:
        underlines = sorted(
            [v for v in hlines if v[1] > remark_blk['box'][3] and v[0] < width * 0.35 and v[2] > width * 0.22 and v[3] < 8],
            key=lambda v: v[1],
        )
        if underlines:
            bound_regions = [r for r in bound_regions if r["field"] != "notes"]
            line_h = max(20, round(height * 0.022))
            for i, (ux, uy, uw, _) in enumerate(underlines[:4]):
                fk = "notes" if i == 0 else f"remarks_{i + 1}"
                bound_regions.append({"kind": "value_cell", "field": fk, "label": f"备注 {i + 1}", "rect": (ux + 2, max(below_start, uy - line_h), ux + uw - 2, uy + 1), "block": None, "underline": True})

    # Build unified horizontal grid edges (x_edges) anchored on exact detail columns + outer margins + key split points
    # Always keep exact detail column boundaries xs untouched so table columns stay 1:1 proportional!
    left_margin = max(0, min(xs[0], min((b['box'][0] for b in blocks), default=xs[0]) - 6))
    right_margin = min(width, max(xs[-1], max((b['box'][2] for b in blocks), default=xs[-1]) + 6))
    base_xs = list(xs)
    if left_margin < base_xs[0] - 12:
        base_xs.insert(0, left_margin)
    if right_margin > base_xs[-1] + 12:
        base_xs.append(right_margin)

    # Add major split coordinates from label-value regions only where they don't crowd existing xs
    min_col_gap = max(14, round(width * 0.018))
    extra_xs = []
    for r in bound_regions:
        rx1, _, rx2, _ = r["rect"]
        for candidate_x in (rx1, rx2):
            if base_xs[0] < candidate_x < base_xs[-1] and min(abs(candidate_x - x) for x in base_xs + extra_xs) >= min_col_gap:
                extra_xs.append(candidate_x)
    # Also include strong vertical dividers above/below the table
    for vx, vy, vw, vh in vlines:
        if vh >= height * 0.05 and (vy + vh <= table_header_top + 10 or vy >= table_bottom - 10):
            cx = vx + vw // 2
            if base_xs[0] < cx < base_xs[-1] and min(abs(cx - x) for x in base_xs + extra_xs) >= min_col_gap:
                extra_xs.append(cx)
    x_edges = sorted(base_xs + extra_xs)
    # Enforce Excel 40-column ceiling by dropping non-table extra_xs first if needed
    while len(x_edges) > 41 and extra_xs:
        # Drop the extra split closest to any existing edge
        worst = min(extra_xs, key=lambda cx: min(abs(cx - x) for x in x_edges if x != cx))
        extra_xs.remove(worst)
        x_edges = sorted(base_xs + extra_xs)
    if len(x_edges) > 41:
        x_edges = sorted(base_xs)[:41]

    def x_idx(val):
        return min(range(len(x_edges)), key=lambda i: abs(x_edges[i] - val))

    # Scale columns to comfortable printable worksheet width (~1050px landscape / ~860px portrait)
    target_w = 1050.0 if width >= height else 880.0
    scale = target_w / max(1.0, (x_edges[-1] - x_edges[0]))
    columns = [max(10.0, round((b - a) * scale, 1)) for a, b in zip(x_edges, x_edges[1:])]

    # Build vertical bands: above-table rows -> table header row -> detail repeat row -> optional total row -> below-table rows
    def build_zone_rows(zone_blocks, zone_regions, zone_top, zone_bottom):
        """Convert a free/ruled zone into faithful horizontal row bands with merged cells."""
        items = []
        for b in zone_blocks:
            if id(b) in consumed_blocks:
                continue
            items.append({"kind": "static", "rect": tuple(b["box"]), "text": b["text"].strip(), "block": b})
        for r in zone_regions:
            items.append(r)
        if not items:
            return []
        # Group items into horizontal visual rows by Y-overlap
        items.sort(key=lambda it: (it["rect"][1], it["rect"][0]))
        bands = []
        for it in items:
            y1, y2 = it["rect"][1], it["rect"][3]
            cy = (y1 + y2) / 2
            chosen = None
            x1_it, x2_it = it['rect'][0], it['rect'][2]
            for band in bands:
                by1, by2 = band['y1'], band['y2']
                overlap_y = min(y2, by2) - max(y1, by1)
                if overlap_y > min(y2 - y1, by2 - by1) * 0.35 or abs((by1 + by2) / 2 - cy) < max(8, (y2 - y1) * 0.40):
                    # Vertically stacked items in the same column must stay in separate rows
                    h_conflict = any(
                        (min(x2_it, o['rect'][2]) - max(x1_it, o['rect'][0])) > min(x2_it - x1_it, o['rect'][2] - o['rect'][0]) * 0.35
                        for o in band['items']
                    )
                    if not h_conflict:
                        chosen = band
                        break
            if chosen is None:
                chosen = {"y1": y1, "y2": y2, "items": []}
                bands.append(chosen)
            chosen['y1'] = min(chosen['y1'], y1)
            chosen['y2'] = max(chosen['y2'], y2)
            chosen['items'].append(it)

        out_rows = []
        prev_y2 = zone_top
        for band in bands:
            # Preserve noticeable vertical breathing room / divider bands as a slim spacer row
            gap_px = band['y1'] - prev_y2
            if gap_px >= max(16, height * 0.018):
                spacer_h = max(12.0, min(60.0, round(gap_px * scale, 1)))
                spacer_fill = _sample_fill(pixels, x_edges[0], prev_y2, x_edges[-1], band['y1'])
                spacer_style = {}
                if spacer_fill:
                    spacer_style["fill"] = spacer_fill
                # Check for a strong horizontal divider rule inside the gap
                div = _edge_border(horizontal_mask, pixels, 'h', (prev_y2 + band['y1']) // 2, x_edges[0], x_edges[-1])
                if div:
                    spacer_style["border_bottom"] = div[0]
                    if div[1] != "thin": spacer_style["border_bottom_style"] = div[1]
                out_rows.append((row([cell(0, '', span=len(columns), style=spacer_style)], spacer_h), prev_y2, band['y1']))
            by1, by2 = max(zone_top, band['y1'] - 2), min(zone_bottom, band['y2'] + 3)
            row_h = max(18.0, min(140.0, round((by2 - by1) * scale + 6, 1)))
            row_cells = []
            occupied = set()
            band_items = sorted(band["items"], key=lambda it: it["rect"][0])
            for idx_it, it in enumerate(band_items):
                rx1, ry1, rx2, ry2 = it["rect"]
                ci = min(len(columns) - 1, x_idx(rx1))
                ce = min(len(columns), max(ci + 1, x_idx(rx2)))
                # Avoid overlapping already placed cells in this band
                while ci < len(columns) and ci in occupied:
                    ci += 1
                if ci >= len(columns):
                    continue
                ce = min(len(columns), max(ci + 1, ce))
                while ce > ci + 1 and any(c in occupied for c in range(ci, ce)):
                    ce -= 1
                if ce <= ci or any(c in occupied for c in range(ci, ce)):
                    continue
                # Allow static text to expand slightly right if next item is far away and text is wide
                if it["kind"] in {"static", "replace", "inline"} and idx_it + 1 < len(band_items):
                    next_ci = x_idx(band_items[idx_it + 1]['rect'][0])
                    if next_ci > ce and ce - ci == 1 and (rx2 - rx1) > (x_edges[ce] - x_edges[ci]) * 0.92:
                        ce = min(next_ci, ce + 1)
                occupied.update(range(ci, ce))
                cell_x1, cell_x2 = x_edges[ci], x_edges[ce]
                fill = _sample_fill(pixels, cell_x1, by1, cell_x2, by2)
                ink = _sample_ink(pixels, it["rect"], fill)
                box_h = max(10, ry2 - ry1)
                font_sz = max(8, min(26, round(box_h * scale * 0.62)))
                is_title = it.get('text', '').strip().upper() in DOC_TITLE_MAP or font_sz >= 15
                # Compute horizontal alignment from block position inside cell
                span_w = max(1.0, cell_x2 - cell_x1)
                l_margin = (rx1 - cell_x1) / span_w
                r_margin = (cell_x2 - rx2) / span_w
                if it["kind"] == "value_cell":
                    align = "left"
                elif abs(l_margin - r_margin) < 0.14 and l_margin > 0.12:
                    align = "center"
                elif r_margin < 0.12 and l_margin > 0.28:
                    align = "right"
                else:
                    align = "left"
                style = {"font": "Arial", "size": font_sz, "color": ink, "bold": bool(is_title or it["kind"] == "replace"), "align": align, "valign": "center", "wrap": True}
                if fill:
                    style["fill"] = fill
                # Sample actual borders on all 4 sides from line bitmaps
                for side_name, orient, coord, s0, s1 in (
                    ("top", "h", by1, cell_x1, cell_x2),
                    ("bottom", "h", by2, cell_x1, cell_x2),
                    ("left", "v", cell_x1, by1, by2),
                    ("right", "v", cell_x2, by1, by2),
                ):
                    mask = horizontal_mask if orient == "h" else vertical_mask
                    binfo = _edge_border(mask, pixels, orient, coord, s0, s1)
                    if binfo:
                        style["border_" + side_name] = binfo[0]
                        if binfo[1] != "thin":
                            style["border_" + side_name + "_style"] = binfo[1]
                if it.get("underline") and "border_bottom" not in style:
                    style["border_bottom"] = "64748B"
                if it["kind"] == "static":
                    cobj = cell(ci, it["text"], span=ce - ci, style=style)
                elif it["kind"] == "inline":
                    cobj = cell(ci, "", field=it["field"], span=ce - ci, style=style)
                    cobj["prefix"] = it["prefix"]
                else:
                    cobj = cell(ci, "", field=it["field"], span=ce - ci, style=style)
                row_cells.append(cobj)
            # Fill unoccupied gap columns with subtle background fill if row has a band fill
            band_fill = _sample_fill(pixels, x_edges[0], by1, x_edges[-1], by2)
            if band_fill:
                c_i = 0
                while c_i < len(columns):
                    if c_i in occupied:
                        c_i += 1
                        continue
                    c_e = c_i + 1
                    while c_e < len(columns) and c_e not in occupied:
                        c_e += 1
                    row_cells.append(cell(c_i, '', span=c_e - c_i, style={'fill': band_fill}))
                    c_i = c_e
            row_cells.sort(key=lambda c: c["col"])
            out_rows.append((row(row_cells, row_h), by1, by2))
            prev_y2 = by2
        return out_rows

    above_regions = [r for r in bound_regions if (r['rect'][1] + r['rect'][3]) / 2 < table_header_top + 4]
    below_regions = [r for r in bound_regions if (r['rect'][1] + r['rect'][3]) / 2 >= below_start - 4]

    rows_with_y = []
    rows_with_y.extend(build_zone_rows(above_blocks, above_regions, 0, table_header_top))

    # Table Header Row (exact original header fill, ink, borders, column spans & bilingual labels)
    header_cells = []
    header_h = max(28.0, min(95.0, round((table_top - table_header_top) * scale, 1)))
    header_band_fill = _sample_fill(pixels, xs[0], table_header_top, xs[-1], table_top) or '345B85'
    header_ink = 'FFFFFF' if _luminance(header_band_fill) < 140 else '162A40'
    field_labels = {}
    for r in bound_regions:
        field_labels[r["field"]] = r["label"]

    for cdef in col_defs:
        ci, ce = x_idx(cdef['left']), x_idx(cdef['right'])
        if ce <= ci:
            continue
        c_pad = min(10, max(2, (cdef['right'] - cdef['left']) // 6))
        cfill = _sample_fill(pixels, cdef['left'] + c_pad, table_header_top + 2, cdef['right'] - c_pad, table_top - 2) or header_band_fill
        cink = 'FFFFFF' if _luminance(cfill) < 140 else '162A40'
        hstyle = {
            "font": "Arial", "size": 10, "bold": True, "color": cink, "fill": cfill,
            "align": "center", "valign": "center", "wrap": True,
            "border": True, "border_color": "708090",
        }
        header_cells.append(cell(ci, cdef['header_text'], span=ce - ci, style=hstyle))
        field_labels["item." + cdef["key"]] = cdef["header_text"].replace("\n", " ")
    header_row_idx = len(rows_with_y)
    rows_with_y.append((row(header_cells, header_h), table_header_top, table_top))

    # Detail Repeat Row (exact column spans, borders, alignment & row height)
    detail_cells = []
    capacity = max(1, min(30, capacity))
    detail_row_h = max(24.0, min(80.0, round(((table_bottom - table_top) / capacity) * scale, 1)))
    detail_fill = _sample_fill(pixels, xs[0], table_top, xs[-1], table_bottom)
    for cdef in col_defs:
        ci, ce = x_idx(cdef['left']), x_idx(cdef['right'])
        if ce <= ci:
            continue
        key = cdef['key']
        align = "left" if key in {"description", "specification", "sku"} else "right" if key in {"unit_price", "amount"} else "center"
        dstyle = {"font": "Arial", "size": 10, "color": "162A40", "align": align, "valign": "center", "wrap": True, "border": True, "border_color": "708090"}
        if detail_fill:
            dstyle["fill"] = detail_fill
        nf = "0.00" if key == "amount" else "0.00##########" if key == "unit_price" else None
        detail_cells.append(cell(ci, "", field="item." + key, span=ce - ci, style=dstyle, number_format=nf))
    detail_row_idx = len(rows_with_y)
    detail_row = row(detail_cells, detail_row_h, True)
    detail_row["min_repeat"] = capacity
    rows_with_y.append((detail_row, table_top, table_bottom))

    # Total Row (if present below table_bottom)
    if total_bottom is not None and total_bottom > table_bottom + 4:
        tot_h = max(24.0, min(70.0, round((total_bottom - table_bottom) * scale, 1)))
        tot_fill = _sample_fill(pixels, xs[0], table_bottom, xs[-1], total_bottom)
        tot_label_text = next((b['text'].strip() for b in total_band_blocks if is_summary_text(b['text'])), 'TOTAL')
        tot_cells = []
        label_placed = False
        for idx_c, cdef in enumerate(col_defs):
            ci, ce = x_idx(cdef['left']), x_idx(cdef['right'])
            if ce <= ci:
                continue
            tstyle = {
                "font": "Arial", "size": 10, "bold": True, "color": "162A40",
                "align": "right" if cdef["key"] in {"unit_price", "amount"} else "center",
                "valign": "center", "wrap": True, "border": True, "border_color": "708090",
            }
            if tot_fill:
                tstyle["fill"] = tot_fill
            if cdef['key'] in TOTAL_FIELD_MAP:
                tfield, tlabel = TOTAL_FIELD_MAP[cdef['key']]
                field_labels[tfield] = tlabel
                nf = "0.00" if tfield == "total.total_amount" else None
                tot_cells.append(cell(ci, "", field=tfield, span=ce - ci, style=tstyle, number_format=nf))
            elif not label_placed:
                label_placed = True
                tot_cells.append(cell(ci, tot_label_text, span=ce - ci, style=tstyle))
            else:
                tot_cells.append(cell(ci, "", span=ce - ci, style=tstyle))
        rows_with_y.append((row(tot_cells, tot_h), table_bottom, total_bottom))

    # Below-table zone (Remarks, signatures, footer)
    rows_with_y.extend(build_zone_rows(below_blocks, below_regions, below_start, height))

    rows = [r for r, _, _ in rows_with_y]
    images = []

    # Extract independent background watermark from the detail table region
    if table_bottom > table_top + 30:
        table_crop = image.crop((xs[0], table_top, xs[-1], table_bottom))
        wm_img = _watermark({"data": _png(table_crop)})
        if wm_img is not None:
            images.append({
                "row": detail_row_idx, "col": min(len(columns) - 1, x_idx(xs[0])),
                "width": round((xs[-1] - xs[0]) * scale),
                "height": round(detail_row_h * capacity),
                "data": _png(wm_img), "layer": "background",
                "opacity": 0.65, "auto_watermark": True,
            })

    # Extract independent header logo if present and anchor to an empty cell or top-left
    logo = _detect_header_logo(image, blocks, table_header_top)
    if logo is not None:
        lx1, ly1, lx2, ly2 = logo["box"]
        l_col = min(len(columns) - 1, x_idx(lx1))
        l_row = next((i for i, (_, y1, y2) in enumerate(rows_with_y) if y1 <= (ly1 + ly2) / 2 <= y2), 0)
        # Only attach logo directly if its target cell has no bound field/text
        target_cell = next((c for c in rows[l_row]['cells'] if c['col'] <= l_col < c['col'] + c.get('span', 1)), None)
        if target_cell is None or (not target_cell.get('field') and not target_cell.get('text')):
            images.append({
                "row": l_row, "col": l_col,
                "width": max(24, round(logo["width"] * scale)),
                "height": max(20, round(logo["height"] * scale)),
                "data": logo["data"], "layer": "foreground", "x_offset": 2, "y_offset": 2,
            })

    # Extract sample_case if the uploaded ruled document actually contains filled-in data
    cands, meta = extract_spatial_candidates(blocks, width, height, doc_type=doc_type)
    sample_items = items_from_layout(blocks, image=image, default_unit=meta.get('default_unit'))
    sample_fields = {c['field']: c['value'] for c in cands if not c['field'].startswith('total_')}
    sample_case = None
    if sample_items or len(sample_fields) >= 2:
        sample_case = {
            "name": f"{name} · 原图样例",
            "fields": sample_fields,
            "items": sample_items,
            "external_documents": [],
            "language": "en-zh" if any(re.search(r"[\u4e00-\u9fff]", str(v)) for v in field_labels.values()) else "en",
            "number_style": meta.get("number_style", "auto"),
        }

    bilingual = any(re.search(r'[A-Za-z]', v) and re.search(r'[\u4e00-\u9fff]', v) for v in field_labels.values())
    template = {
        "name": name,
        "type": doc_type,
        "columns": columns,
        "rows": rows,
        "images": images,
        "visual_layout": False,
        "native_image_layout": True,
        "style_import": "grid-reconstructed",
        "watermark_revision": 2,
        "field_labels": field_labels,
        "default_language": "en-zh" if bilingual else "en",
        "reference_images": [{"row": 0, "col": 0, "width": width, "height": height, "data": _png(image), "source_artwork": True}],
        "page": {"paper": "A4", "orientation": "landscape" if width > height else "portrait", "margin": 0.25},
        "warnings": ["已按原图几何网格、合并单元格、色彩、边框与水印高保真重建为可编辑模板。请在左右对照模式下核对字段绑定。"],
    }
    if sample_case is not None:
        template["sample_case"] = sample_case
    return validate_template(template)


def _infer_freeform_table(image, blocks, horizontal_mask, hlines):
    """Infer a synthetic table_info (xs, table_top, table_bottom, capacity, known_headers) for horizontal-ruled / borderless tables."""
    from .intake import _column_intervals, _find_header_columns
    width, height = image.size
    groups = _group_blocks(blocks)
    header_idx, header_bottom, header_pairs = _find_header_columns(groups)
    if header_idx is None or len(header_pairs) < 2:
        return None
    # Collect all OCR blocks belonging to the header band (including stacked Chinese/English rows)
    header_group_top = min(b['box'][1] for b in groups[header_idx])
    if header_idx > 0:
        prev_grp = groups[header_idx - 1]
        prev_hits = [b for b in prev_grp if match_item_header(b['text'], include_extra=True)]
        if len(prev_hits) >= 2 and header_group_top - max(b['box'][3] for b in prev_grp) <= max(28, height * 0.03):
            header_group_top = min(b['box'][1] for b in prev_grp)
    # Also include an adjacent sub-header row if it repeats/clarifies column names (e.g. bilingual or annotation line inside header band)
    known_headers = [b for b in blocks if header_group_top - 4 <= (b['box'][1] + b['box'][3]) / 2 <= header_bottom + 4]
    # Build column boundaries from header intervals snapped to the document's left/right margins
    all_lefts = [b['box'][0] for b in blocks if b['box'][1] >= header_group_top - height * 0.5]
    all_rights = [b['box'][2] for b in blocks if b['box'][1] >= header_group_top - height * 0.5]
    doc_left = max(0, min(all_lefts, default=20) - 8)
    doc_right = min(width, max(all_rights, default=width - 20) + 8)
    intervals = _column_intervals(header_pairs, blocks, header_bottom, doc_right)
    xs = [doc_left] + [max(doc_left + 12, min(doc_right - 12, int(round(iv[1])))) for iv in intervals[:-1]] + [doc_right]
    # Ensure strictly increasing xs with sensible minimum column widths
    clean_xs = [xs[0]]
    for x in xs[1:-1]:
        if x - clean_xs[-1] >= 18:
            clean_xs.append(x)
    clean_xs.append(xs[-1])
    if len(clean_xs) < 3:
        return None
    # Determine table_top (just below header band / horizontal rule) and table_bottom (at TOTAL or footer rule)
    below_header_rules = [y for _, y, w, h in hlines if y >= header_bottom - 4 and y <= header_bottom + height * 0.06 and w >= (doc_right - doc_left) * 0.40]
    table_top = min(below_header_rules) if below_header_rules else min(height - 20, header_bottom + 6)
    # Look for TOTAL / summary row below table_top
    tot_block = next(
        (b for b in sorted(blocks, key=lambda v: v['box'][1]) if b['box'][1] > table_top + 10 and is_summary_text(b['text'])),
        None,
    )
    if tot_block is not None:
        # Prefer a horizontal rule just above the TOTAL row as table_bottom
        pre_tot_rules = [y for _, y, w, h in hlines if table_top + 15 < y <= tot_block['box'][1] + 4 and w >= (doc_right - doc_left) * 0.40]
        table_bottom = max(pre_tot_rules) if pre_tot_rules else max(table_top + 36, tot_block['box'][1] - 6)
    else:
        lower_rules = [y for _, y, w, h in hlines if y > table_top + 30 and w >= (doc_right - doc_left) * 0.45]
        table_bottom = lower_rules[0] if lower_rules else min(height - 20, table_top + max(60, int(height * 0.20)))
    if table_bottom <= table_top + 16:
        table_bottom = min(height - 10, table_top + 60)
    # Estimate how many item rows fit in [table_top, table_bottom]
    body_items = items_from_layout(blocks)
    capacity = max(1, min(20, len(body_items) if body_items else max(1, round((table_bottom - table_top) / 48))))
    return clean_xs, int(table_top), int(table_bottom), capacity, known_headers


def reconstruct_freeform_template(name, doc_type, image, blocks, horizontal_mask, vertical_mask, hlines, vlines):
    """Reconstruct horizontal-ruled or borderless trade documents preserving their true layout geometry."""
    if not blocks:
        return None
    table_info = _infer_freeform_table(image, blocks, horizontal_mask, hlines)
    if not table_info:
        return None
    template = reconstruct_ruled_template(name, doc_type, image, blocks, horizontal_mask, vertical_mask, hlines, vlines, table_info)
    template["style_import"] = "freeform-reconstructed"
    return template
