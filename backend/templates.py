from copy import deepcopy
from decimal import Decimal
import math

from .domain import NUMERIC_ITEM_FIELDS, NUMBER_FIELDS, currency_precision, decimal_value, document_date, document_number, line_amount, quantity_groups, totals
from .languages import DOC_TYPES, LANGUAGES, localized_value, translate

BASE = {"font": "Arial", "size": 10, "color": "203746", "align": "left", "valign": "center", "wrap": True}
BORDER = {"border": True, "border_color": "A4B2BD"}
HEADER = {**BORDER, "bold": True, "fill": "EAF0F3", "align": "center"}
TITLE = {"bold": True, "size": 21, "color": "173E51", "align": "center"}


def cell(col, text="", *, field=None, span=1, row_span=1, style=None, number_format=None):
    result = {"col": col, "span": span, "row_span": row_span, "text": text, "style": {**BASE, **(style or {})}}
    if field:
        result["field"] = field
    if number_format:
        result["number_format"] = number_format
    return result


def row(cells, height=25, repeat=False):
    return {"height": height, "repeat": repeat, "cells": cells}


def pair(label, key, col=0, width=4):
    return [cell(col, label, style={"bold": True}), cell(col + 1, field=key, span=width - 1)]


def builtin_templates():
    result = []
    for doc_type, name, title in [("QT", "标准报价单", "QUOTATION"), ("PI", "标准形式发票", "PROFORMA INVOICE"), ("SC", "标准销售合同", "SALES CONTRACT"), ("CI", "标准商业发票", "COMMERCIAL INVOICE"), ("PL", "标准装箱单", "PACKING LIST")]:
        packing = doc_type == "PL"
        hdr = (["Item No.", "Description of Goods", "Qty", "Unit", "Packages", "N.W. (kg)", "G.W. (kg)", "CBM"] if packing else ["Item No.", "Description of Goods", "HS Code", "Qty", "Unit", "Unit Price", "Amount", "Origin"])
        keys = (["sku", "description", "quantity", "unit", "packages", "net_weight", "gross_weight", "cbm"] if packing else ["sku", "description", "hs_code", "quantity", "unit", "unit_price", "amount", "origin"])
        number_label, number_field = {"QT": ("Quotation No.", "quote_no"), "SC": ("Contract No.", "contract_no"), "PL": ("Packing List No.", "packing_list_no"),"PI":("Invoice No.","pi_no"),"CI":("Invoice No.","ci_no")}.get(doc_type, ("Invoice No.", "invoice_no"))
        if doc_type == "QT":
            hdr = ["Item No.", "Description of Goods", "MOQ", "Qty", "Unit", "Unit Price", "Amount", "Price Tiers"]
            keys = ["sku", "description", "moq", "quantity", "unit", "unit_price", "amount", "price_tiers"]
        rows = [
            row([cell(0, field="seller_name", span=8, style={"size": 15, "bold": True, "align": "center"})], 30),
            row([cell(0, field="seller_address", span=8, style={"size": 9, "align": "center"})], 26),
            row([cell(0, title, span=8, style=TITLE)], 42),
            row(pair(number_label, number_field) + pair("Date", "date", 4), 28),
            row(pair("P.O. No.", "po_no") + pair("Currency", "currency", 4)),
            row(pair("Buyer", "buyer_name", width=8), 25),
            row(pair("Address", "buyer_address", width=8), 32),
            row(pair("Consignee", "consignee", width=8), 25),
            row(pair("Incoterm", "incoterm") + pair("Named Place", "incoterm_place", 4)),
            row(pair("Payment", "payment_terms") + pair("Transport", "transport", 4)),
            row(pair("From", "port_of_loading") + pair("To", "port_of_discharge", 4)),
            row(pair("Shipping Marks", "shipping_marks", width=8), 29),
            row([cell(i, h, style=HEADER) for i, h in enumerate(hdr)], 38),
            row([cell(i, field=f"item.{key}", style={**BORDER, "align": "left" if i < 2 else "center"}, number_format="0.00" if key == "amount" else "0.00##########" if key == "unit_price" else None) for i, key in enumerate(keys)], 34, True),
        ]
        if doc_type == "QT":
            rows.insert(11, row(pair("Validity", "validity") + pair("Lead Time", "lead_time", 4), 32))
        if doc_type == "SC":
            rows.insert(11, row(pair("Delivery", "delivery_terms", width=8), 36))
        if packing:
            rows.append(row([cell(0, "TOTAL", span=2, style=HEADER)] + [cell(i, field=f"total.{key}", style=HEADER) for i, key in [(2, "total_quantity"), (4, "total_packages"), (5, "total_net_weight"), (6, "total_gross_weight"), (7, "total_cbm")]], 36))
        else:
            rows.extend([row([cell(0, label, span=5), cell(5, field=key, span=3, style={**BORDER, "align": "right"}, number_format="0.00")], 24) for label, key in [("Freight", "freight"), ("Insurance", "insurance"), ("Discount", "discount")]])
            rows.append(row([cell(0, "TOTAL", span=3, style=HEADER), cell(3, field="total.total_quantity", span=2, style=HEADER), cell(5, field="total.total_amount", span=3, style={**HEADER, "align": "right"}, number_format="0.00")], 37))
        rows.append(row(pair("Remarks", "notes", width=8), 34))
        if doc_type == "SC":
            rows.extend([row(pair("Packing", "package_type", width=8), 32), row(pair("Inspection / Claims", "inspection_terms", width=8), 52),
                         row(pair("Contract Terms", "contract_terms", width=8), 100),
                         row([cell(0, "Seller Signature", span=4, style={"align": "center"}), cell(4, "Buyer Signature", span=4, style={"align": "center"})], 65)])
        else:
            rows.append(row([cell(5, "Authorized Signature", span=3, style={"align": "center"})], 65))
        result.append({"id": f"builtin-{doc_type.lower()}", "name": name, "type": doc_type, "columns": [108, 182, 84, 73, 82, 90, 106, 86], "rows": rows, "page": {"paper": "A4", "orientation": "portrait", "margin": 0.35}, "images": [], "builtin": True})
    return result


def validate_template(template):
    if template.get("type") not in DOC_TYPES:
        raise ValueError("单证类型无效")
    cols = template.get("columns", [])
    rows = template.get("rows", [])
    if not 1 <= len(cols) <= 40 or not 1 <= len(rows) <= 200:
        raise ValueError("模板须包含 1–40 列和 1–200 行")
    minimum = 1 if template.get("visual_layout") else 8 if template.get("native_image_layout") else 30
    if any(not minimum <= float(width) <= 2400 for width in cols):
        raise ValueError("列宽超出有效范围")
    occupied = set()
    for idx, current in enumerate(rows):
        if not 0 <= int(current.get("min_repeat",0)) <= 500:
            raise ValueError("商品重复行数量超出限制")
        if not (1 if template.get("visual_layout") else 12) <= float(current.get("height", 25)) <= 500:
            raise ValueError("行高超出有效范围")
        for c in current.get("cells", []):
            col = int(c["col"])
            span, row_span = int(c.get("span", 1)), int(c.get("row_span", 1))
            if col < 0 or span < 1 or col + span > len(cols) or row_span < 1 or idx + row_span > len(rows):
                raise ValueError("单元格合并范围无效")
            if row_span > 1 and any(r.get("repeat") for r in rows[idx:idx + row_span]):
                raise ValueError("纵向合并不可跨越重复商品明细行")
            for r in range(idx, idx + row_span):
                for k in range(col, col + span):
                    if (r, k) in occupied:
                        raise ValueError("模板单元格存在重叠")
                    occupied.add((r, k))
    for group in ("images","reference_images"):
        assets=template.get(group,[])
        if not isinstance(assets,list) or len(assets)>100:
            raise ValueError("模板图片数量超出限制")
        for asset in assets:
            if not isinstance(asset,dict) or not all(isinstance(asset.get(k),(int,float)) and 0<asset[k]<=10000 for k in ("width","height")):
                raise ValueError("模板图片尺寸无效")
            if group=="images" and not (0<=int(asset.get("row",0))<len(rows) and 0<=int(asset.get("col",0))<len(cols)):
                raise ValueError("模板图片位置无效")
    return template


def _value(field, case, item, calculated, language, doc_type):
    style=case.get("number_style","auto")
    currency=case.get("fields",{}).get("currency")
    if field.startswith("item."):
        key = field[5:]
        if key == "amount":
            return "" if item.get("quantity") in (None, "") or item.get("unit_price") in (None, "") else line_amount(item,currency,style)
        raw = localized_value(item, key, language) if key not in NUMERIC_ITEM_FIELDS else item.get(key, "")
        return decimal_value(raw,style) if key in NUMERIC_ITEM_FIELDS and raw not in (None, "") else raw
    if field.startswith("total."):
        if field == "total.unit":
            units={str(item.get("unit")) for item in case.get("items",[]) if item.get("unit")}
            return next(iter(units)) if len(units)==1 else ""
        if field=="total.total_quantity" and calculated.get("total_quantity") is None:
            groups=quantity_groups(case)
            if len(groups)>1:
                return "\n".join(f"{format(value,'f')} {unit}" for unit,value in groups.items())
        return calculated.get(field[6:], case.get("fields", {}).get(field, ""))
    if field=="date":
        return document_date(case,doc_type)
    if field==NUMBER_FIELDS.get(doc_type) or field=="invoice_no":
        return document_number(case,doc_type)
    raw = case.get("fields", {}).get(field, "")
    if field in {"notes", "payment_terms", "delivery_terms", "inspection_terms", "contract_terms", "validity", "lead_time"}:
        raw = localized_value({**case.get("fields", {}), "translations": case.get("translations", {})}, field, language)
    if field == "seller_display_name" and not raw:
        raw = case.get("fields", {}).get("seller_name", "")
    if field in {"freight", "insurance", "discount"} and raw not in (None, ""):
        return decimal_value(raw,style)
    return raw


def render_sheet(template, case, language=None, include_photos=None, draft=False):
    validate_template(template)
    language = language or case.get("document_settings",{}).get(template["type"],{}).get("language") or case.get("language") or template.get("default_language", "en")
    if language not in LANGUAGES:
        raise ValueError("单证语言无效")
    if include_photos is None:
        include_photos = case.get("photo_options", {}).get(template["type"], template["type"] in {"QT", "PI"})
    template = deepcopy(template)
    # Insert a dedicated photo column beside Description, keeping text and pictures independently editable.
    if include_photos and any(item.get("photos") for item in case.get("items", [])):
        detail = next((r for r in template["rows"] if r.get("repeat") and any(c.get("field") == "item.description" for c in r["cells"])), None)
        if detail and not any(c.get("field") == "item.photo" for c in detail["cells"]) and len(template["columns"]) < 40:
            column = next(c["col"] for c in detail["cells"] if c.get("field") == "item.description")
            template["columns"].insert(column, 90)
            detail_index = template["rows"].index(detail)
            for ri, r in enumerate(template["rows"]):
                for c in r["cells"]:
                    if c["col"] == column and not r.get("repeat") and ri != detail_index-1:
                        c["span"] += 1
                    elif c["col"] >= column:
                        c["col"] += 1
                    elif c["col"] + c.get("span", 1) > column:
                        c["span"] += 1
                if ri == detail_index:
                    r["cells"].append(cell(column, field="item.photo", style={**BORDER, "align": "center"}))
                elif ri == detail_index - 1:
                    r["cells"].append(cell(column, "Photo", style=HEADER))
            for asset in template.get("images", []):
                if asset.get("col", 0) >= column:
                    asset["col"] += 1
    calculated = totals(case)
    precision=currency_precision(case.get("fields",{}).get("currency"))
    money_format="0"+("."+"0"*precision if precision else "")
    items = case.get("items", []) or [{}]
    if len(items) > 500:
        raise ValueError("单份单证最多支持 500 条商品明细")
    rows = []
    row_map = {}
    product_images = []
    for index, source in enumerate(template["rows"]):
        row_map[index] = len(rows)
        repeated = items + [{}] * max(0, int(source.get("min_repeat", 0)) - len(items)) if source.get("repeat") else [{}]
        for item_index, item in enumerate(repeated):
            cells = []
            height = source.get("height", 25)
            for c in source["cells"]:
                output = deepcopy(c)
                if c.get("field") == "item.row_number":
                    value = item_index + 1 if item else ""
                elif c.get("field") == "item.photo":
                    value = ""
                    photos = item.get("photos", [])[:3] if include_photos else []
                    if photos:
                        available = sum(template["columns"][c["col"]:c["col"]+c.get("span",1)])
                        image_size=max(12,min(78,available-10))
                        step=image_size+4
                        height = max(height, len(photos)*step+4)
                        for n, photo in enumerate(photos):
                            factor = min(image_size / max(1, photo.get("width", 78)), image_size / max(1, photo.get("height", 78)))
                            photo_width,photo_height=round(photo.get("width",78)*factor),round(photo.get("height",78)*factor)
                            y_offset=round((height-photo_height)/2) if len(photos)==1 else 3+n*step
                            product_images.append({"row":len(rows),"col":c["col"],"width":photo_width,"height":photo_height,
                                "data":photo["data"],"x_offset":round((available-photo_width)/2),"y_offset":y_offset,"layer":"foreground","product_photo":True})
                else:
                    value = _value(c["field"], case, item, calculated, language,template["type"]) if c.get("field") else translate(c.get("text", ""), language, c.get("translations"))
                if c.get("prefix") and c.get("field"):
                    value = f"{translate(c['prefix'], language, c.get('translations'))}{'' if value is None else value}"
                if c.get("field") == "item.description" and item.get("description_parts"):
                    parts = item["description_parts"].get(language)
                    if language == "en-zh":
                        en = item["description_parts"].get("en") or [{"text": str(localized_value(item, "description", "en") or "")}]
                        zh = item["description_parts"].get("zh") or [{"text": item.get("translations", {}).get("description", {}).get("zh", "")}]
                        parts = en + ([{"text": "\n"}] if any(p.get("text") for p in en) and any(p.get("text") for p in zh) else []) + zh
                    if parts:
                        output["rich_text"] = parts
                        value = "".join(part["text"] for part in parts)
                if isinstance(value, str) and c.get("style", {}).get("wrap", True) and c.get("row_span", 1) == 1:
                    width = sum(template["columns"][c["col"]:c["col"]+c.get("span", 1)])
                    chars = max(3, int(width / (float(c.get("style", {}).get("size", 10))*.8)))
                    lines = sum(max(1, math.ceil(sum(2 if ord(ch)>0x2e80 else 1 for ch in line)/chars)) for line in value.split("\n"))
                    height = max(height, min(500, (lines+0.2)*float(c.get("style", {}).get("size", 10))*1.45 + 5))
                if isinstance(value, Decimal):
                    output["value"] = float(value)
                    output["value_type"] = "number"
                    monetary=c.get("field") in {"item.amount","freight","insurance","discount","total.subtotal","total.total_amount"}
                    if c.get("currency_format"):
                        display_precision=max(precision,min(12,-value.as_tuple().exponent)) if c.get("field")=="item.unit_price" else precision
                        display_format="0"+("."+"0"*display_precision if display_precision else "")
                        currency = str(case.get("fields", {}).get("currency") or "").upper()
                        symbol = {"USD":"$","EUR":"€","GBP":"£","CNY":"¥","JPY":"¥","CAD":"C$","AUD":"A$"}.get(currency,"")
                        output["number_format"] = (f'"{symbol}"' if symbol else "")+"#,##"+display_format
                        output["display"] = f"{symbol}{value:,.{display_precision}f}"
                    elif c.get("grouped_quantity"):
                        prefix = c.get("quantity_prefix", "")
                        output["number_format"] = (f'"{prefix}"' if prefix else "") + "#,##0"
                        output["display"] = prefix + (f"{value:,f}".rstrip("0").rstrip(".") if value!=value.to_integral() else f"{value:,.0f}")
                    elif monetary:
                        output["number_format"]=money_format
                        output["display"]=format(value,f".{precision}f")
                    else:
                        output["display"] = format(value, ".2f") if c.get("number_format") == "0.00" else format(value, "f")
                else:
                    output["value"] = "" if value is None else value
                    output["value_type"] = "number" if isinstance(value, (float, int)) and not isinstance(value, bool) else "text"
                    output["display"] = str(output["value"])
                cells.append(output)
            rows.append({"height": height, "cells": cells, "repeat": source.get("repeat", False)})
    images = deepcopy(template.get("images", []))
    for image in images:
        image["row"] = row_map.get(image.get("row", 0), 0)
    # Give imported foreground logos a reserved cell when their original anchor would cover text.
    reserved = []
    for image in images:
        if image.get("layer") == "background" or image.get("source_artwork"):
            continue
        ri, ci = image["row"], image.get("col", 0)
        area = next((c for c in rows[ri]["cells"] if c["col"] == ci), None) if ri < len(rows) else None
        if not area or area.get("field") or area.get("value"):
            reserved.append(image)
            continue
        width = sum(template["columns"][ci:ci+area.get("span", 1)])
        height = sum(r["height"] for r in rows[ri:ri+area.get("row_span", 1)])
        scale = min(1, width/max(1,image["width"]), height/max(1,image["height"]))
        image["width"] *= scale
        image["height"] *= scale
    for image in reserved:
        for asset in images + product_images:
            asset["row"] += 1
        image["row"], image["col"] = 0, 0
        image["width"] = min(image["width"], sum(template["columns"]))
        image["height"] = min(image["height"], 400)
        rows.insert(0, {"height": image["height"]+3, "cells": [cell(0, "", span=len(template["columns"]))]})
    x_positions, y_positions = [0], [0]
    for width in template["columns"]:
        x_positions.append(x_positions[-1]+width)
    for rendered_row in rows:
        y_positions.append(y_positions[-1]+rendered_row["height"])
    for image in images:
        if image.get("layer") != "background" or image.get("source_artwork"):
            continue
        x1, y1 = x_positions[image.get("col", 0)], y_positions[image["row"]]
        x2, y2 = x1+image["width"], y1+image["height"]
        for ri, rendered_row in enumerate(rows):
            for c in rendered_row["cells"]:
                if x1 < x_positions[c["col"]+c.get("span", 1)] and x2 > x_positions[c["col"]] and y1 < y_positions[ri+c.get("row_span", 1)] and y2 > y_positions[ri]:
                    c.get("style", {}).pop("fill", None)
    if draft:
        label="DRAFT / 草稿"
        rows.insert(0,{"height":38,"cells":[{**cell(0,label,span=len(template["columns"]),style={"bold":True,"size":17,"color":"B42318","fill":"FFF1F0","align":"center"}),"value":label,"display":label,"value_type":"text"}]})
        for asset in images+product_images:
            asset["row"]+=1
    currency=case.get("fields",{}).get("currency")
    item_amounts = [format(line_amount(item,currency,case.get("number_style","auto")),f".{precision}f") if item.get("quantity") not in (None,"") and item.get("unit_price") not in (None,"") else "" for item in case.get("items",[])]
    groups=quantity_groups(case)
    return {"name": template["name"], "type": template["type"], "columns": template["columns"], "rows": rows, "page": template.get("page", {}), "images": images + product_images, "visual_layout": template.get("visual_layout", False), "language": language, "totals": {k: format(v, "f") if v is not None else "" for k, v in calculated.items()}, "quantity_groups":{k:format(v,"f") for k,v in groups.items()}, "item_amounts": item_amounts,"money_precision":precision,"draft":draft}
