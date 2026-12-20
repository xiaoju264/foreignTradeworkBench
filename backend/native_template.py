"""Rebuild image-derived forms as cells, retaining independent printable artwork."""

import base64
import io
import re
from copy import deepcopy

from PIL import Image

from .templates import BORDER, cell, row, validate_template

FIELD_LABELS = {
    "seller_name": "Seller", "seller_name_cn": "Seller", "seller_address": "Address",
    "seller_contact": "Contact", "seller_phone": "Tel", "seller_email": "E-mail", "seller_website": "Web",
    "buyer_name": "Buyer", "buyer_address": "Address", "buyer_contact": "Contact", "buyer_phone": "Tel", "buyer_email": "E-mail",
    "consignee": "Consignee", "consignee_address": "Address", "consignee_contact": "Contact", "consignee_phone": "Tel", "consignee_email": "E-mail",
    "packing_list_no": "Packing List No.", "invoice_no": "Invoice No.", "quote_no": "Quotation No.", "contract_no": "Contract No.",
    "date": "Date", "reference_no": "Reference No.", "po_no": "P.O. No.", "notify": "Notify Party", "incoterm": "Incoterm",
    "port_of_loading": "From", "port_of_discharge": "To", "shipping_marks": "Shipping Marks", "currency": "Currency",
    "payment_terms": "Payment", "transport": "Transport", "notes": "Remarks",
    "total.total_packages": "Total Packages", "total.total_net_weight": "Total Net Weight",
    "total.total_gross_weight": "Total Gross Weight", "total.total_cbm": "Total Measurement",
    "item.row_number": "No.", "item.sku": "Item No.", "item.description": "Description of Goods",
    "item.specification": "Specification", "item.carton_no": "Carton No.", "item.packing": "Packing",
    "item.qty_per_carton": "Qty per Carton", "item.quantity": "Qty", "item.net_weight": "N.W. (kg)",
    "item.gross_weight": "G.W. (kg)", "item.carton_size": "Carton Size", "item.cbm": "CBM",
    "item.unit": "Unit", "item.unit_price": "Unit Price", "item.amount": "Amount", "item.hs_code": "HS Code",
    "item.origin": "Origin", "item.packages": "Packages", "item.moq": "MOQ",
}
TOTAL_KEYS = {"item.quantity": "total.total_quantity", "item.packages": "total.total_packages",
              "item.net_weight": "total.total_net_weight", "item.gross_weight": "total.total_gross_weight",
              "item.cbm": "total.total_cbm", "item.amount": "total.total_amount"}
TITLES = {"QT": "QUOTATION", "PI": "PROFORMA INVOICE", "SC": "SALES CONTRACT", "CI": "COMMERCIAL INVOICE", "PL": "PACKING LIST"}


def _png(image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode()


def _watermark(asset):
    # Remove rules using their low luminance and isolate subtle artwork from the pale paper.
    import cv2
    import numpy as np
    picture = Image.open(io.BytesIO(base64.b64decode(asset["data"]))).convert("RGB")
    pixels = np.array(picture)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    dark = (gray < 175).astype("uint8")
    vertical = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((max(12, picture.height//4), 1), np.uint8))
    horizontal = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, max(12, picture.width//7)), np.uint8))
    rules = cv2.dilate(vertical | horizontal | (gray < 105).astype("uint8"), np.ones((7, 7), np.uint8))
    cleaned = cv2.inpaint(pixels, rules, 4, cv2.INPAINT_TELEA)
    background = np.percentile(cleaned.reshape(-1, 3), 82, axis=0)
    delta = np.maximum(0, background[None, None, :] - cleaned).mean(axis=2)
    alpha = np.clip((delta - 12) * 3, 0, 120).astype("uint8")
    alpha[rules > 0] = 0
    # Exclude source grid edges, leaving the logo-like artwork in the center.
    alpha[:5] = alpha[-5:] = 0
    alpha[:, :5] = alpha[:, -5:] = 0
    if np.count_nonzero(alpha > 20) < alpha.size * .009:
        return None
    rgba = np.zeros((*alpha.shape, 4), dtype="uint8")
    rgba[:, :, :3] = [100, 132, 158]
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, "RGBA")


def _palette(assets):
    if not assets:
        return "426A8C","D6E6F3","F4F8FC","17364F"
    import numpy as np
    picture=Image.open(io.BytesIO(base64.b64decode(assets[0]["data"]))).convert("RGB")
    pixels=np.asarray(picture)
    lower=pixels[max(0,round(picture.height*.86)):].reshape(-1,3)
    saturated=(lower.max(axis=1).astype(int)-lower.min(axis=1))>25
    medium=(lower.mean(axis=1)>35)&(lower.mean(axis=1)<190)
    candidates=lower[saturated&medium]
    if len(candidates)<lower.shape[0]*.025:
        return "426A8C","D6E6F3","F4F8FC","17364F"
    main=np.median(candidates,axis=0)
    def H(value):
        return "".join(f"{int(round(v)):02X}" for v in value)
    return H(main),H(main*.22+255*.78),H(main*.055+255*.945),H(main*.60)


def native_template(legacy):
    """Convert saved image layouts without requiring the original file or rerunning OCR."""
    source = next((r for r in legacy["rows"] if r.get("repeat")), None)
    if not source or not legacy.get("visual_layout"):
        return legacy
    original = [c for c in sorted(source["cells"], key=lambda c: c["col"]) if c.get("field", "").startswith("item.")]
    if len(original) < 3:
        return legacy
    cols = [max(48, sum(legacy["columns"][c["col"]:c["col"]+c.get("span", 1)])) for c in original]
    cols = [round(v * 1050 / sum(cols), 1) for v in cols]
    count = len(cols)
    half = count // 2
    # Native inputs have enough room for their label/value even for narrow detected detail columns.
    if count == 3:
        cols.insert(0, 70)
        original.insert(0, {"field": "item.row_number", "style": {}})
        count, half = 4, 2
    fields = legacy.get("field_labels", {})
    source_assets = [a for a in legacy.get("images", []) if a.get("source_artwork")]
    header_color,cover_color,entry_color,ink = _palette(source_assets)
    cover = {"fill":cover_color,"color":ink,"bold":True,**BORDER}
    detail_header = {"fill":header_color,"color":"FFFFFF","bold":True,"align":"center",**BORDER}
    entry = {"fill":entry_color,"color":ink,**BORDER}
    rows = []
    used = set()

    def label(key):
        return FIELD_LABELS.get(key, fields.get(key, key))

    def binding(start, width, key, style=None):
        used.add(key)
        return cell(start, field=key, span=width, style=style or entry)

    def pair(start, width, key, title=None):
        label_width = max(1, width // 2)
        return [cell(start, title or label(key), span=label_width, style=cover),
                binding(start+label_width, width-label_width, key)]

    def split(left, right, left_title=None, right_title=None, height=34):
        rows.append(row((pair(0, half, left, left_title) if left else []) +
                        (pair(half, count-half, right, right_title) if right else []), height))

    doc_type = legacy["type"]
    title = TITLES.get(doc_type, legacy["name"])
    rows.append(row([binding(0, half, "seller_name", {"size":22,"bold":True,"color":ink}),
                     cell(half,title,span=count-half,style={"size":24,"bold":True,"color":ink,"align":"center"})],65))
    if "seller_name_cn" in fields:
        rows.append(row([binding(0, half, "seller_name_cn", {"size": 18, "bold": True}), cell(half, "", span=count-half)], 28))
    number = {"PL": "packing_list_no", "QT": "quote_no", "SC": "contract_no"}.get(doc_type, "invoice_no")
    split("seller_address", number)
    split("seller_phone", "date")
    split("seller_email", "reference_no")
    if "seller_website" in fields:
        split("seller_website", None)
    left, right = ("seller", "consignee") if doc_type == "PL" else ("seller", "buyer")
    party_right = "consignee" if right == "consignee" else "buyer_name"
    rows.append(row([cell(0, "Shipper" if doc_type == "PL" else "Seller", span=half, style=cover),
                     cell(half, "Consignee" if doc_type == "PL" else "Buyer", span=count-half, style=cover)], 36))
    rows.append(row([binding(0, half, "seller_name"), binding(half, count-half, party_right)], 34))
    for suffix in ("address", "contact", "phone", "email"):
        split(f"{left}_{suffix}", f"{right}_{suffix}")
    split("notify", "incoterm")
    split("port_of_loading", "port_of_discharge")
    if doc_type == "PL":
        for index, key in enumerate(("total.total_packages", "total.total_net_weight", "total.total_gross_weight", "total.total_cbm")):
            split("shipping_marks" if index == 0 else None, key)
    else:
        split("currency", "payment_terms")
        split("shipping_marks", "transport")
    # Preserve recognized custom header fields and display them using native cells.
    extra = [key for key in fields if key not in used and not key.startswith(("item.", "total.", "remarks_")) and key != "notes"]
    for i in range(0, len(extra), 2):
        split(extra[i], extra[i+1] if i+1 < len(extra) else None)
    rows.append(row([cell(i, label(c["field"]), style=detail_header) for i, c in enumerate(original)], 56))
    detail_row = len(rows)
    rows.append(row([cell(i, field=c["field"], style={**entry, "align": "left" if c["field"] == "item.description" else "center"},
                          number_format="0.00" if c["field"] == "item.amount" else None) for i, c in enumerate(original)], 39, True))
    rows[-1]["min_repeat"] = max(1, source.get("min_repeat", 1))
    total_cells = [cell(0, "TOTAL", style=cover)]
    for i, c in enumerate(original[1:], 1):
        key = TOTAL_KEYS.get(c["field"])
        total_cells.append(binding(i, 1, key, cover) if key else cell(i, "", style=cover))
    rows.append(row(total_cells, 42))
    rows.append(row(pair(0, half, "notes") + [cell(half, "Authorized Signature", span=count-half, style={"bold": True, "align": "center"})], 44))
    for key in [k for k in fields if k.startswith("remarks_")]:
        rows.append(row(pair(0, half, key, "Remarks"), 32))
    rows.append(row([cell(half, "", span=count-half, style=BORDER)], 56))
    images = [deepcopy(a) for a in legacy.get("images", []) if not a.get("source_artwork")]
    middle_asset = next((a for a in source_assets if a.get("row") == legacy["rows"].index(source)), None)
    if middle_asset:
        logo = _watermark(middle_asset)
        if logo:
            images.append({"row": detail_row, "col": 0, "width": round(sum(cols)), "height": rows[detail_row]["height"]*rows[detail_row]["min_repeat"],
                           "data": _png(logo), "layer": "background", "opacity": .65, "auto_watermark": True})
    return validate_template({**legacy, "columns": cols, "rows": rows, "images": images, "visual_layout": False,
                              "reference_images": source_assets, "field_labels": fields, "native_image_layout": True,
                              "watermark_revision": 2,
                              "default_language": "en-zh" if any(re.search(r"[A-Za-z]", v) and re.search(r"[\u4e00-\u9fff]", v) for v in fields.values()) else "en",
                              "page": {**legacy.get("page", {}), "margin": .3},
                              "warnings": ["已将识别出的字段和商品表重建为可编辑单元格。请核对字段、原图及独立水印，可继续调整样式。"]})


def refresh_watermark(template):
    """Update the automatically extracted watermark without changing edited fields."""
    if template.get("watermark_revision") == 2:
        return template
    result = deepcopy(template)
    references = result.get("reference_images", [])
    images = result.get("images", [])
    detail = next((i for i, row_data in enumerate(result["rows"]) if row_data.get("repeat")), None)
    candidates = [a for a in images if a.get("auto_watermark") or
                  (len(images) == 1 and a.get("layer") == "background" and a.get("row") == detail)]
    if len(references) >= 3 and candidates:
        logo = _watermark(references[1])
        if logo:
            candidates[0].update(data=_png(logo), auto_watermark=True)
    result["watermark_revision"] = 2
    return result
