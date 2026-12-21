"""High-fidelity OpenPyXL in-place filler for user-uploaded .xlsx templates."""

import base64
import io
import re
from copy import copy

from openpyxl import load_workbook
from openpyxl.drawing.image import Image as OpenPyXLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from PIL import Image as PillowImage


def can_fill_original_workbook(template, original_xlsx_bytes):
    if not original_xlsx_bytes or not isinstance(template, dict):
        return False
    meta = template.get("source_xlsx_meta")
    if not isinstance(meta, dict):
        return False
    if len(template.get("rows", [])) != meta.get("template_row_count"):
        return False
    if len(template.get("columns", [])) != meta.get("template_col_count"):
        return False
    return True


def _clone_cell_style(src, dst):
    if src.has_style:
        dst.font = copy(src.font)
        dst.fill = copy(src.fill)
        dst.border = copy(src.border)
        dst.alignment = copy(src.alignment)
        dst.number_format = src.number_format
        dst.protection = copy(src.protection)


def _shift_merges(ws, pivot_row, delta, repeat_template_row=None, repeat_count=0):
    """Safely shift merged cell ranges when rows are inserted or removed."""
    saved = []
    repeat_merges = []
    for rng in list(ws.merged_cells.ranges):
        min_col, min_row, max_col, max_row = rng.min_col, rng.min_row, rng.max_col, rng.max_row
        if repeat_template_row is not None and min_row == repeat_template_row and max_row == repeat_template_row:
            repeat_merges.append((min_col, max_col))
            ws.unmerge_cells(start_row=min_row, start_column=min_col, end_row=max_row, end_column=max_col)
        elif min_row >= pivot_row:
            saved.append((min_col, min_row + delta, max_col, max_row + delta))
            ws.unmerge_cells(start_row=min_row, start_column=min_col, end_row=max_row, end_column=max_col)
        elif max_row >= pivot_row and repeat_template_row is not None and min_row > repeat_template_row:
            ws.unmerge_cells(start_row=min_row, start_column=min_col, end_row=max_row, end_column=max_col)
    return saved, repeat_merges


def _restore_merges(ws, saved, repeat_merges, repeat_template_row=None, repeat_count=0):
    if repeat_template_row is not None and repeat_merges:
        for offset in range(max(0, repeat_count)):
            r = repeat_template_row + offset
            for min_col, max_col in repeat_merges:
                ws.merge_cells(start_row=r, start_column=min_col, end_row=r, end_column=max_col)
    for min_col, min_row, max_col, max_row in saved:
        if min_row >= 1 and max_row >= min_row:
            ws.merge_cells(start_row=min_row, start_column=min_col, end_row=max_row, end_column=max_col)


def _shift_images(ws, pivot_row_zero_based, delta):
    for img in getattr(ws, '_images', []):
        anchor = getattr(img, "anchor", None)
        frm = getattr(anchor, "_from", None)
        if frm is not None and frm.row >= pivot_row_zero_based:
            frm.row = max(0, frm.row + delta)
        to = getattr(anchor, "to", None)
        if to is not None and to.row >= pivot_row_zero_based:
            to.row = max(0, to.row + delta)


def _build_live_formulas(row_records, money_precision, quantity_groups):
    """Build Excel formulas anchored to the actual 1-based worksheet row/col coordinates."""
    fields = {}
    values = {}
    repeated = {}
    for ws_row, sheet_row in row_records:
        for item in sheet_row.get("cells", []):
            key = item.get("field")
            if key:
                addr = f"{get_column_letter(int(item['col']) + 1)}{ws_row}"
                fields.setdefault(key, []).append(addr)
                values[addr] = item.get("value")
                repeated.setdefault(ws_row, {})[key] = addr
    result = {}
    for ws_row, mapping in repeated.items():
        if all(k in mapping for k in ("item.quantity", "item.unit_price", "item.amount")):
            qty_addr, price_addr = mapping["item.quantity"], mapping["item.unit_price"]
            result[mapping["item.amount"]] = f'=IF(OR({qty_addr}="",{price_addr}=""),"",ROUND({qty_addr}*{price_addr},{money_precision}))'
    sums = {
        "total_quantity": "quantity", "total_packages": "packages", "total_net_weight": "net_weight",
        "total_gross_weight": "gross_weight", "total_cbm": "cbm", "subtotal": "amount", "total_amount": "amount",
    }
    for key, item_key in sums.items():
        detail = fields.get("item." + item_key, [])
        if not detail:
            continue
        if key == "total_quantity" and (len(quantity_groups) > 1 or "?" in quantity_groups):
            continue
        active_count = sum(
            1 for mapping in repeated.values()
            if any(addr and values.get(addr) not in (None, "") for addr in (mapping.get("item.description"), mapping.get("item.sku"), mapping.get("item.quantity")))
        )
        joined = ",".join(detail)
        expr = f"SUM({joined})"
        if key == "total_amount":
            for charge, sign in (("freight", "+"), ("insurance", "+"), ("discount", "-")):
                if fields.get(charge):
                    expr += sign + fields[charge][0]
            expr = f"ROUND({expr},{money_precision})"
        for addr in fields.get("total." + key, []):
            result[addr] = f'=IF(OR(COUNT({joined})=0,COUNT({joined})<{active_count}),"",{expr})'
    return result


def fill_original_workbook(original_xlsx_bytes, template, sheet, draft=False):
    """Fill business values directly into the original uploaded .xlsx workbook to preserve formatting 1:1."""
    meta = template['source_xlsx_meta']
    wb = load_workbook(io.BytesIO(original_xlsx_bytes))
    ws = wb[meta["sheet_name"]] if meta.get("sheet_name") in wb.sheetnames else wb.active

    sheet_rows = sheet.get("rows", [])
    # If render_sheet prepended a DRAFT row (index 0), strip it out while mapping and re-apply cleanly on ws.
    has_rendered_draft_row = bool(draft and sheet_rows and any(c.get('display') == 'DRAFT / 草稿' for c in sheet_rows[0].get('cells', [])))
    effective_rows = sheet_rows[1:] if has_rendered_draft_row else sheet_rows
    draft_offset = 1 if has_rendered_draft_row else 0

    repeat_tmpl_idx = meta.get("repeat_template_index")
    repeat_src_start = meta.get("repeat_source_start")
    repeat_src_count = int(meta.get("repeat_source_count") or 0)
    tmpl_to_src = {int(k): int(v) for k, v in (meta.get("template_to_source_row") or {}).items()}

    rendered_repeat_indices = [i for i, r in enumerate(effective_rows) if r.get('repeat')]
    new_repeat_count = len(rendered_repeat_indices)
    delta = 0

    if repeat_src_start is not None and repeat_src_count > 0 and new_repeat_count > 0:
        delta = new_repeat_count - repeat_src_count
        pivot_row = repeat_src_start + repeat_src_count
        if delta != 0:
            saved_merges, repeat_merges = _shift_merges(ws, pivot_row, delta, repeat_src_start, new_repeat_count)
            if delta > 0:
                ws.insert_rows(pivot_row, amount=delta)
                template_height = ws.row_dimensions[repeat_src_start].height
                for offset in range(repeat_src_count, new_repeat_count):
                    target_r = repeat_src_start + offset
                    if template_height is not None:
                        ws.row_dimensions[target_r].height = template_height
                    for c_idx in range(1, int(meta.get("max_col", ws.max_column)) + 1):
                        _clone_cell_style(ws.cell(repeat_src_start, c_idx), ws.cell(target_r, c_idx))
            else:
                ws.delete_rows(repeat_src_start + new_repeat_count, amount=-delta)
            _restore_merges(ws, saved_merges, repeat_merges, repeat_src_start, new_repeat_count)
            _shift_images(ws, pivot_row - 1, delta)

    # Build mapping from each effective rendered row to its 1-based target row in ws
    row_records = []
    sheet_idx_to_ws_row = {}
    tmpl_rows = template.get('rows', [])
    eff_cursor = 0
    for t_idx, t_row in enumerate(tmpl_rows):
        if eff_cursor >= len(effective_rows):
            break
        if t_row.get('repeat') and t_idx == repeat_tmpl_idx and repeat_src_start is not None:
            rep_offset = 0
            while eff_cursor < len(effective_rows) and effective_rows[eff_cursor].get('repeat'):
                ws_r = repeat_src_start + rep_offset
                row_records.append((ws_r, effective_rows[eff_cursor]))
                sheet_idx_to_ws_row[eff_cursor + draft_offset] = ws_r
                eff_cursor += 1
                rep_offset += 1
        else:
            src_r = tmpl_to_src.get(t_idx)
            if src_r is None:
                eff_cursor += 1
                continue
            ws_r = src_r + (delta if (repeat_src_start is not None and src_r >= repeat_src_start + repeat_src_count) else 0)
            row_records.append((ws_r, effective_rows[eff_cursor]))
            sheet_idx_to_ws_row[eff_cursor + draft_offset] = ws_r
            eff_cursor += 1

    # If draft mode, insert a clean top DRAFT banner row and shift coordinates by +1
    top_shift = 0
    if draft:
        top_shift = 1
        saved_top, _ = _shift_merges(ws, 1, 1)
        ws.insert_rows(1, amount=1)
        _restore_merges(ws, saved_top, [])
        _shift_images(ws, 0, 1)
        max_col = max(1, int(meta.get("max_col", ws.max_column)))
        if max_col > 1:
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
        banner = ws.cell(1, 1, 'DRAFT / 草稿')
        banner.font = Font(name="Arial", size=16, bold=True, color="B42318")
        banner.fill = PatternFill(fill_type="solid", start_color="FFF1F0", end_color="FFF1F0")
        banner.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28
        row_records = [(r + 1, srow) for r, srow in row_records]
        sheet_idx_to_ws_row = {k: v + 1 for k, v in sheet_idx_to_ws_row.items()}

    formulas = _build_live_formulas(
        row_records,
        sheet.get("money_precision", 2),
        sheet.get("quantity_groups", {}),
    )

    # Populate live cell values & formulas while leaving untouched original formatting intact
    for ws_r, srow in row_records:
        for item in srow.get("cells", []):
            c_idx = int(item["col"]) + 1
            addr = f"{get_column_letter(c_idx)}{ws_r}"
            target = ws.cell(ws_r, c_idx)
            # Skip cells that are inside a merged region (non-top-left)
            if type(target).__name__ == "MergedCell":
                continue
            if item.get("field"):
                if addr in formulas:
                    target.value = formulas[addr]
                else:
                    val = item.get("value", "")
                    if item.get("value_type") == "text" or isinstance(val, str):
                        target.value = str(val)
                    else:
                        target.value = val
                if item.get("number_format") and target.number_format == "General":
                    target.number_format = item["number_format"]
            else:
                # Keep original workbook static text untouched unless user edited template text or explicitly translated
                if target.data_type != "f" and item.get("display") is not None:
                    raw_tmpl_text = str(item.get("text", ""))
                    new_text = str(item["display"])
                    old_text = "" if target.value is None else str(target.value)
                    lang = sheet.get("language", "en")
                    if raw_tmpl_text != old_text and raw_tmpl_text != "":
                        target.value = new_text
                    elif lang != "en" and new_text != old_text and new_text != "":
                        target.value = new_text

    # Insert product photos into their mapped target cells
    for asset in sheet.get("images", []):
        if not asset.get("product_photo") or not asset.get("data"):
            continue
        target_r = sheet_idx_to_ws_row.get(asset.get("row"))
        if target_r is None:
            continue
        c_idx = int(asset.get("col", 0)) + 1
        try:
            raw = base64.b64decode(asset["data"])
            pil = PillowImage.open(io.BytesIO(raw))
            buf = io.BytesIO()
            pil.save(buf, format="PNG")
            buf.seek(0)
            ox_img = OpenPyXLImage(buf)
            ox_img.width = max(16, int(asset.get("width", pil.width)))
            ox_img.height = max(16, int(asset.get("height", pil.height)))
            ws.add_image(ox_img, f"{get_column_letter(c_idx)}{target_r}")
            desired_pt = (ox_img.height + 8) * 0.75
            if (ws.row_dimensions[target_r].height or 18) < desired_pt:
                ws.row_dimensions[target_r].height = min(375, desired_pt)
        except Exception:
            continue

    if draft:
        ws.oddFooter.left.text = "DRAFT / 草稿"
    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()
