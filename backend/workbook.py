import base64
import io

import xlsxwriter
from PIL import Image as PillowImage
from xlsxwriter.utility import xl_rowcol_to_cell


_XLSX_BORDER_STYLES = {"thin": 1, "medium": 2, "dashed": 3, "dotted": 4, "thick": 5, "double": 6, "hair": 7}


def export_workbook(sheet, template=None, original_xlsx_bytes=None):
    """Export via OpenPyXL in-place fill when an unaltered original .xlsx template is available; otherwise XlsxWriter."""
    if template and original_xlsx_bytes:
        from .excel_fidelity import can_fill_original_workbook, fill_original_workbook
        if can_fill_original_workbook(template, original_xlsx_bytes):
            try:
                return fill_original_workbook(original_xlsx_bytes, template, sheet, draft=bool(sheet.get("draft")))
            except Exception:
                pass
    return workbook_bytes(sheet)

def _image(asset):
    image = PillowImage.open(io.BytesIO(base64.b64decode(asset["data"]))).convert("RGBA")
    opacity = max(0, min(1, float(asset.get("opacity", 1))))
    if opacity < 1:
        image.putalpha(image.getchannel("A").point(lambda a: round(a * opacity)))
    return image


def _png(image):
    result = io.BytesIO()
    image.save(result, format="PNG")
    result.seek(0)
    return result


def _formulas(sheet):
    """Generate formulas referencing the actual expanded row and field coordinates."""
    fields = {}
    values = {}
    repeated = {}
    for ri, row in enumerate(sheet["rows"]):
        for item in row["cells"]:
            key = item.get("field")
            if key:
                address = xl_rowcol_to_cell(ri, item["col"])
                fields.setdefault(key, []).append(address)
                values[address] = item.get("value")
                repeated.setdefault(ri, {})[key] = address
    result = {}
    for ri, mapping in repeated.items():
        if all(key in mapping for key in ("item.quantity", "item.unit_price", "item.amount")):
            quantity, price = mapping["item.quantity"], mapping["item.unit_price"]
            result[mapping["item.amount"]] = f'=IF(OR({quantity}="",{price}=""),"",ROUND({quantity}*{price},{sheet.get("money_precision",2)}))'
    sums = {"total_quantity": "quantity", "total_packages": "packages", "total_net_weight": "net_weight",
            "total_gross_weight": "gross_weight", "total_cbm": "cbm", "subtotal": "amount", "total_amount": "amount"}
    for key, item_key in sums.items():
        detail = fields.get("item." + item_key, [])
        if not detail:
            continue
        if key=="total_quantity" and (len(sheet.get("quantity_groups",{}))>1 or "?" in sheet.get("quantity_groups",{})):
            continue
        active_count=sum(1 for mapping in repeated.values() if any(
            address and values.get(address) not in (None,"")
            for address in (mapping.get("item.description"),mapping.get("item.sku"),mapping.get("item.quantity"))))
        joined=",".join(detail)
        expression = f'SUM({joined})'
        if key == "total_amount":
            for charge, sign in (("freight", "+"), ("insurance", "+"), ("discount", "-")):
                if fields.get(charge):
                    expression += sign + fields[charge][0]
            expression = f'ROUND({expression},{sheet.get("money_precision",2)})'
        for address in fields.get("total." + key, []):
            # Incomplete inputs stay blank instead of presenting zero as a verified total.
            result[address] = f'=IF(OR(COUNT({joined})=0,COUNT({joined})<{active_count}),"",{expression})'
    return result


def workbook_bytes(sheet):
    output = io.BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet(sheet.get("type", "Document")[:31])
        ws.hide_gridlines(2)
        if sheet.get("language") == "ar":
            ws.right_to_left()
        formats = {}
        formulas = _formulas(sheet)
        width = sum(sheet["columns"])
        row_offsets = [0]
        for row in sheet["rows"]:
            row_offsets.append(row_offsets[-1]+row["height"])
        column_offsets = [0]
        for col in sheet["columns"]:
            column_offsets.append(column_offsets[-1]+col)
        watermarks = [a for a in sheet.get("images", []) if a.get("layer") == "background" and not a.get("source_artwork") and a.get("data")]
        watermark_bounds = [(column_offsets[a.get("col", 0)], row_offsets[a.get("row", 0)],
                             column_offsets[a.get("col", 0)]+a["width"], row_offsets[a.get("row", 0)]+a["height"]) for a in watermarks]
        for col, column_width in enumerate(sheet["columns"]):
            ws.set_column_pixels(col, col, max(1, round(column_width)))
        for ri, row in enumerate(sheet["rows"]):
            ws.set_row_pixels(ri, max(1, round(row["height"])))
            for item in row["cells"]:
                ci = int(item["col"])
                span, row_span = int(item.get("span", 1)), int(item.get("row_span", 1))
                style = item.get("style", {})
                props = {"font_name": style.get("font", "Arial"), "font_size": style.get("size", 10),
                         "bold": style.get("bold", False), "italic": style.get("italic", False),
                         "font_color": "#" + style.get("color", "203746"), "align": style.get("align", "left"),
                         "valign": {"center": "vcenter", "top": "top", "bottom": "bottom"}.get(style.get("valign"), "vcenter"),
                         "text_wrap": style.get("wrap", True)}
                if sheet.get("language") == "ar":
                    props["reading_order"] = 2
                    if props["align"] == "left":
                        props["align"] = "right"
                if item.get("number_format"):
                    props["num_format"] = item["number_format"]
                # Excel renders header pictures beneath cells; opaque cell fills would hide the watermark.
                over_watermark = any(x1 < column_offsets[ci+span] and x2 > column_offsets[ci] and
                                     y1 < row_offsets[ri+row_span] and y2 > row_offsets[ri]
                                     for x1, y1, x2, y2 in watermark_bounds)
                if style.get("fill") and not over_watermark:
                    props["bg_color"] = "#" + style["fill"]
                if style.get("border"):
                    props.update(border=1, border_color="#" + style.get("border_color", "A4B2BD"))
                for side in ("top", "bottom", "left", "right"):
                    color = style.get("border_"+side)
                    if color:
                        props[side] = _XLSX_BORDER_STYLES.get(style.get("border_"+side+"_style", "thin"), 1)
                        props[side+"_color"] = "#"+color
                key = tuple(sorted(props.items()))
                fmt = formats.get(key)
                if fmt is None:
                    fmt = formats[key] = book.add_format(props)
                value = item.get("value", "")
                if span > 1 or row_span > 1:
                    ws.merge_range(ri, ci, ri+row_span-1, ci+span-1, "", fmt)
                address = xl_rowcol_to_cell(ri, ci)
                if item.get("grouped_quantity"):
                    prefix = item.get("quantity_prefix", "")
                    decimal_format = (f'"{prefix}"' if prefix else "") + "#,##0.##########"
                    ws.conditional_format(ri,ci,ri,ci,{"type":"formula","criteria":f"=AND(ISNUMBER({address}),MOD({address},1)<>0)",
                                                         "format":book.add_format({"num_format":decimal_format})})
                if address in formulas:
                    ws.write_formula(ri, ci, formulas[address], fmt, value if isinstance(value, (int, float)) or value == "" else 0)
                elif item.get("rich_text"):
                    parts = item["rich_text"]
                    fragments = []
                    for part in parts:
                        if not part.get("text"):
                            continue
                        run_props = {**props, "bold": bool(part.get("bold")), "italic": bool(part.get("italic"))}
                        if part.get("color"):
                            run_props["font_color"] = "#" + part["color"]
                        if part.get("size"):
                            run_props["font_size"] = part["size"]
                        run_props = {k: v for k, v in run_props.items() if k.startswith("font_") or k in {"bold", "italic"}}
                        fragments.extend([book.add_format(run_props), part["text"]])
                    if len(fragments) > 2:
                        ws.write_rich_string(ri, ci, *fragments, fmt)
                    elif fragments:
                        ws.write_string(ri, ci, fragments[1], book.add_format({**props, "bold": bool(parts[0].get("bold")), "italic": bool(parts[0].get("italic"))}))
                elif item.get("value_type") == "text" or isinstance(value, str):
                    ws.write_string(ri, ci, str(value), fmt)
                else:
                    ws.write(ri, ci, value, fmt)
        page = sheet.get("page", {})
        margin = float(page.get("margin", .35))
        ws.set_paper(8 if page.get("paper") == "A3" else 9)
        if page.get("orientation") == "landscape":
            ws.set_landscape()
        else:
            ws.set_portrait()
        ws.fit_to_pages(1, 0)
        ws.set_margins(margin, margin, margin, margin)
        ws.center_horizontally()
        ws.print_area(0, 0, len(sheet["rows"])-1, len(sheet["columns"])-1)
        if page.get("repeat_detail_header"):
            first_detail=next((i for i,r in enumerate(sheet["rows"]) if r.get("repeat")),None)
            if first_detail is not None and first_detail>0:
                ws.repeat_rows(first_detail-1)
        if sheet.get("draft"):
            ws.set_footer("&LDRAFT / 草稿&R&P / &N")
        elif page.get("number_pages"):
            ws.set_footer("&R&P / &N")
        # Header artwork participates in printing but never covers editable cells in normal view.
        if watermarks:
            page_inches = (16.54 if page.get("paper") == "A3" else 11.69) if page.get("orientation") == "landscape" else (11.69 if page.get("paper") == "A3" else 8.27)
            ratio = min(1, (page_inches-2*margin)*96/max(1, width))
            page_height = (11.69 if page.get("paper") == "A3" else 8.27) if page.get("orientation") == "landscape" else (16.54 if page.get("paper") == "A3" else 11.69)
            canvas = PillowImage.new("RGBA", (max(1, round(width*ratio)), max(1, round((page_height-2*margin)*96))))
            for asset in watermarks:
                graphic = _image(asset).resize((max(1, round(asset["width"]*ratio)), max(1, round(asset["height"]*ratio))), PillowImage.Resampling.LANCZOS)
                x, y = round(column_offsets[asset.get("col", 0)]*ratio), round(row_offsets[asset.get("row", 0)]*ratio)
                if y >= canvas.height:
                    y %= canvas.height
                canvas.alpha_composite(graphic, (x, y))
            ws.set_header("&C&G", {"image_center": "watermark.png", "image_data_center": _png(canvas), "margin": margin, "scale_with_doc": False})
        for asset in sheet.get("images", []):
            if not asset.get("data") or asset.get("source_artwork") or asset.get("layer") == "background":
                continue
            ri, ci = asset.get("row", 0), asset.get("col", 0)
            if ri >= len(sheet["rows"]) or ci >= len(sheet["columns"]):
                continue
            graphic = _image(asset)
            # Foreground images must fit inside their reserved cell so editable neighbours remain accessible.
            area = next((c for c in sheet["rows"][ri]["cells"] if c["col"] == ci), None)
            if area and area.get("field") and not asset.get("product_photo"):
                continue
            max_width = sum(sheet["columns"][ci:ci+(area.get("span", 1) if area else 1)])
            max_height = row_offsets[min(len(sheet["rows"]), ri+(area.get("row_span", 1) if area else 1))]-row_offsets[ri]
            x_offset, y_offset = asset.get("x_offset", 0), asset.get("y_offset", 0)
            w, h = asset.get("width", graphic.width), asset.get("height", graphic.height)
            scale = min(1, max(1, max_width-x_offset)/max(1,w), max(1, max_height-y_offset)/max(1,h))
            ws.insert_image(ri, ci, "image.png", {"image_data": _png(graphic), "x_scale": w*scale/graphic.width,
                            "y_scale": h*scale/graphic.height, "x_offset": x_offset, "y_offset": y_offset, "object_position": 1})
    return output.getvalue()
