import base64
import io
import re
import tempfile
import threading
from copy import deepcopy
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter
from PIL import Image, ImageOps
from pypdf import PdfReader

from .templates import BASE, BORDER, cell, row, validate_template
from .languages import LABELS

ALIASES = {
    "invoice_no": ["invoice no", "invoice number", "invoice #", "发票号", "发票编号"],
    "date": ["invoice date", "date", "日期"], "po_no": ["po no", "p.o. no", "purchase order", "订单号", "采购单号"],
    "seller_name": ["seller", "exporter", "shipper", "卖方", "出口商"], "seller_address": ["seller address", "exporter address", "卖方地址"],
    "buyer_name": ["buyer", "customer", "bill to", "importer", "买方", "客户名称", "客户"], "buyer_address": ["buyer address", "customer address", "买方地址", "客户地址"],
    "consignee": ["consignee", "收货人"], "notify": ["notify party", "notify", "通知方"],
    "currency": ["currency", "币种"], "incoterm": ["incoterm", "trade terms", "贸易术语"], "incoterm_place": ["named place", "指定地点"],
    "payment_terms": ["payment terms", "payment", "付款方式"], "port_of_loading": ["port of loading", "loading port", "装运港", "起运港"],
    "port_of_discharge": ["port of discharge", "destination port", "目的港", "卸货港"], "transport": ["transport", "运输方式"],
    "shipping_marks": ["shipping marks", "marks", "唛头"], "package_type": ["package type", "包装方式"],
    "freight": ["freight", "运费"], "insurance": ["insurance", "保险费"], "discount": ["discount", "折扣"], "notes": ["remarks", "notes", "备注"],
    "total_amount": ["total amount", "invoice total", "总金额", "合计金额"], "total_quantity": ["total quantity", "总数量"],
    "total_packages": ["total packages", "total cartons", "总件数", "总箱数"], "total_net_weight": ["total net weight", "total n.w.", "总净重"],
    "total_gross_weight": ["total gross weight", "total g.w.", "总毛重"], "total_cbm": ["total cbm", "总体积"],
    "quote_no": ["quotation no", "quote no", "报价单号", "报价编号"],
    "contract_no": ["contract no", "sales contract no", "合同号", "合同编号"],
    "packing_list_no": ["packing list no", "p/l no", "装箱单号"],
    "validity": ["validity", "quote validity", "报价有效期"],
    "lead_time": ["lead time", "delivery time", "交货周期"],
    "reference_no": ["reference no", "ref no", "参考号"],
    "seller_display_name": ["seller display name", "supplier display name", "出口商简称"],
    "seller_name_cn": ["seller name chinese", "公司中文名称", "出口商中文名称"],
    "seller_contact": ["seller contact", "shipper contact", "出口商联系人", "发货人联系人"],
    "seller_phone": ["seller tel", "seller phone", "shipper phone", "出口商电话", "发货人电话"],
    "seller_email": ["seller email", "seller e-mail", "shipper email", "出口商邮箱", "发货人邮箱"],
    "seller_website": ["seller website", "出口商网址"],
    "buyer_contact": ["buyer contact", "客户联系人"], "buyer_phone": ["buyer tel", "buyer phone", "客户电话"],
    "buyer_email": ["buyer email", "buyer e-mail", "客户邮箱"], "buyer_website": ["buyer website", "客户网址"],
    "consignee_address": ["consignee address", "收货人地址"], "consignee_contact": ["consignee contact", "收货人联系人"],
    "consignee_phone": ["consignee tel", "consignee phone", "收货人电话"], "consignee_email": ["consignee email", "收货人邮箱"],
    "notify_address": ["notify address", "通知方地址"], "notify_contact": ["notify contact", "通知方联系人"],
    "notify_phone": ["notify phone", "notify tel", "通知方电话"], "notify_email": ["notify email", "通知方邮箱"],
    "delivery_terms": ["delivery terms", "交货条件"], "inspection_terms": ["inspection claims", "inspection terms", "检验及索赔"],
    "contract_terms": ["contract terms", "合同条款"],
    "vessel": ["vessel", "vessel name", "船名"], "voyage": ["voyage", "voyage no", "航次"],
    "bl_no": ["b/l no", "bill of lading no", "提单号"], "booking_no": ["booking no", "订舱号"],
    "container_no": ["container no", "container number", "集装箱号"], "seal_no": ["seal no", "封条号"],
    "etd": ["etd", "预计开船日期", "预计离港日期"], "eta": ["eta", "预计到港日期"],
    "destination": ["final destination", "最终目的地"],
    "pi_no": ["proforma invoice no", "pro forma invoice no", "形式发票号"],
    "ci_no": ["commercial invoice no", "商业发票号"],
    "incoterm_version": ["incoterms version", "贸易术语版本"],
    "shipment_date": ["shipment date", "actual shipment date", "实际出运日期", "出运日期"],
    "seller_tax_id": ["seller tax id", "出口商税号"],
    "buyer_tax_id": ["buyer tax id", "买方税号"],
    "consignee_tax_id": ["consignee tax id", "收货方税号"],
    "importer_name": ["importer of record", "进口申报人"],
    "importer_address": ["importer address", "进口申报人地址"],
    "importer_tax_id": ["importer tax id", "进口申报人税号"],
    "beneficiary_name": ["beneficiary", "收款人名称", "收款人"],
    "bank_name": ["beneficiary bank", "收款银行"],
    "bank_account": ["account no", "bank account", "银行账号"],
    "swift_code": ["swift/bic", "swift code", "SWIFT 编码"],
    "bank_address": ["bank address", "银行地址"],
    "quality_terms": ["quality requirements", "质量要求"], "packing_terms": ["packing terms", "包装条款"],
    "documents_terms": ["documents required", "应提供单据"], "breach_terms": ["breach / remedies", "违约及补救"],
    "force_majeure_terms": ["force majeure", "不可抗力"], "governing_law": ["governing law", "适用法律"],
    "dispute_terms": ["dispute resolution", "争议解决"], "declaration_text": ["declaration", "声明内容"],
}
ITEM_ALIASES = {
    "sku": ["sku", "item no", "item number", "product code", "货号", "型号"],
    "description": ["description", "description of goods", "product", "item description", "品名", "商品名称", "产品名称"],
    "quantity": ["qty", "quantity", "数量"], "unit": ["unit", "单位"], "unit_price": ["unit price", "price", "单价"], "amount": ["amount", "line amount", "金额"],
    "hs_code": ["hs code", "h.s. code", "税号"], "origin": ["origin", "country of origin", "原产国"],
    "packages": ["packages", "cartons", "ctns", "箱数", "件数"], "net_weight": ["net weight", "n.w. (kg)", "n.w.", "净重"],
    "gross_weight": ["gross weight", "g.w. (kg)", "g.w.", "毛重"], "cbm": ["cbm", "volume", "体积"],
    "moq": ["moq", "minimum order quantity", "最小起订量"],
    "price_tiers": ["price tiers", "阶梯报价"],
    "specification": ["specification", "specs", "规格型号", "规格"],
    "carton_no": ["carton no", "carton number", "箱号"],
    "packing": ["packing", "packaging", "包装方式"],
    "qty_per_carton": ["qty per carton", "quantity per carton", "每箱数量"],
    "carton_size": ["carton size", "carton size (cm)", "carton dimensions", "外箱尺寸"],
}


def normal(value):
    return re.sub(r"[\s.：:#()]+", "", str(value or "").casefold())


FIELD_MAP = {normal(alias): field for field, labels in ALIASES.items() for alias in labels}
ITEM_MAP = {normal(alias): field for field, labels in ITEM_ALIASES.items() for alias in labels}
for label, translations in LABELS.items():
    for mapping in (FIELD_MAP, ITEM_MAP):
        field = mapping.get(normal(label))
        if field:
            for translation in translations.values():
                mapping.setdefault(normal(translation), field)


def field_candidates(blocks):
    results = []
    for index, block in enumerate(blocks):
        text = str(block.get("text", "")).strip()
        split = re.split(r"[:：\t]", text, maxsplit=1)
        label, value = split[0], split[1].strip() if len(split) == 2 else ""
        field = FIELD_MAP.get(normal(label))
        original = text
        if field and not value and index + 1 < len(blocks):
            following = str(blocks[index + 1].get("text", "")).strip()
            if following and normal(following) not in FIELD_MAP:
                value, original = following, f"{text} {following}"
        if not field:
            for alias, key in sorted(((alias, key) for key, labels in ALIASES.items() for alias in labels), key=lambda x: len(x[0]), reverse=True):
                match = re.match(r"^" + re.escape(alias) + r"[.：:\s]+(.+)$", text, re.I)
                if match:
                    field, value = key, match.group(1).strip()
                    break
        if field and value and normal(value) not in FIELD_MAP:
            results.append({"field": field, "value": value, "source_text": original, "location": block.get("location", "原文"), "box": block.get("box"), "score": block.get("score")})
    unique = {}
    for candidate in results:
        identity = (candidate["field"], str(candidate["value"]).strip().casefold())
        if identity not in unique:
            unique[identity] = candidate
    return list(unique.values())


def items_from_rows(rows):
    items, mapping = [], None
    for line in rows:
        values = [str(value or "").strip() if not isinstance(value, (float, int)) else str(value) for value in line]
        headers = {i: ITEM_MAP[normal(v)] for i, v in enumerate(values) if normal(v) in ITEM_MAP}
        if "description" in headers.values() and len(headers) >= 2:
            mapping = headers
            continue
        if mapping is None:
            continue
        if any(normal(v) in {"total", "subtotal", "合计", "总计"} for v in values):
            mapping = None
            continue
        item = {key: values[i] for i, key in mapping.items() if i < len(values) and values[i] != ""}
        if item.get("description") and (item.get("quantity") or item.get("sku")):
            items.append(item)
    return items


def rows_to_blocks(rows, location):
    blocks = []
    for idx, line in enumerate(rows):
        values = [str(x) if x is not None else "" for x in line]
        for ci, text in enumerate(values):
            if not text.strip():
                continue
            if normal(text) in FIELD_MAP:
                following = next((v for v in values[ci + 1:] if v.strip()), "")
                if following:
                    text = f"{text}: {following}"
            blocks.append({"text": text, "location": f"{location} / 行 {idx + 1}, 列 {ci + 1}"})
    return blocks


def _group_blocks(blocks):
    groups = []
    for block in sorted(blocks, key=lambda v: (v["box"][1], v["box"][0])):
        box = block["box"]
        center = (box[1] + box[3]) / 2
        group = next((g for g in groups if abs(g[0] - center) < max(8, (box[3] - box[1]) * 0.65)), None)
        if group is None:
            group = [center, []]
            groups.append(group)
        group[1].append(block)
    return [sorted(g[1], key=lambda b: b["box"][0]) for g in groups]


def items_from_layout(blocks):
    columns, items = [], []
    for group in _group_blocks(blocks):
        header = [(b["box"][0], ITEM_MAP[normal(b["text"])]) for b in group if normal(b["text"]) in ITEM_MAP]
        if len(header) >= 2 and any(key == "description" for _, key in header):
            columns = header
            continue
        if not columns:
            continue
        if any(normal(b["text"]) in {"total", "subtotal", "合计", "总计"} for b in group):
            columns = []
            continue
        item = {}
        for b in group:
            _, key = min(columns, key=lambda col: abs(col[0] - b["box"][0]))
            item[key] = (item[key] + " " if key in item else "") + b["text"]
        if item.get("description") and (item.get("quantity") or item.get("sku")):
            items.append(item)
    return items


_ocr = None
_ocr_lock = threading.Lock()


def ocr_image(payload):
    global _ocr
    try:
        from rapidocr import RapidOCR
    except ImportError as exc:
        raise ValueError("OCR 组件尚未安装，请安装 backend/requirements-ocr.txt") from exc
    with Image.open(io.BytesIO(payload)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    image.thumbnail((2400, 2400))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "image.png"
        image.save(path)
        with _ocr_lock:
            if _ocr is None:
                _ocr = RapidOCR()
            result = _ocr(str(path))
    blocks = []
    if result.boxes is not None:
        for text, score, points in zip(result.txts, result.scores, result.boxes):
            xs, ys = [int(p[0]) for p in points], [int(p[1]) for p in points]
            coords = [min(xs), min(ys), max(xs), max(ys)]
            blocks.append({"text": text, "score": float(score), "box": coords, "location": f"图片 ({coords[0]}, {coords[1]})"})
    return blocks, image.width, image.height


def pdf_page_image(payload, index=0):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(payload)
    try:
        page = pdf[index]
        try:
            image = page.render(scale=2).to_pil()
            output = io.BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
        finally:
            page.close()
    finally:
        pdf.close()


def extract_file(filename, payload):
    extension = Path(filename).suffix.lower()
    blocks, lines, width, height = [], [], None, None
    if extension == ".xlsx":
        book = load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
        for ws in book.worksheets[:10]:
            if ws.max_row > 5000 or ws.max_column > 200:
                raise ValueError("文件表格过大，请删除空白区域或分批上传")
            table = list(ws.values)
            blocks.extend(rows_to_blocks(table, ws.title))
            lines.extend(table)
        book.close()
    elif extension == ".docx":
        doc = Document(io.BytesIO(payload))
        blocks.extend({"text": p.text, "location": f"段落 {i + 1}"} for i, p in enumerate(doc.paragraphs) if p.text.strip())
        for index, table in enumerate(doc.tables):
            rows = [[c.text for c in r.cells] for r in table.rows]
            lines.extend(rows)
            blocks.extend(rows_to_blocks(rows, f"表格 {index + 1}"))
    elif extension == ".pdf":
        pdf = PdfReader(io.BytesIO(payload))
        for index, page in enumerate(pdf.pages[:30]):
            text = page.extract_text(extraction_mode="layout") or ""
            blocks.extend({"text": line, "location": f"PDF 第 {index + 1} 页"} for line in text.splitlines() if line.strip())
            lines.extend([re.split(r"\s{2,}", line.strip()) for line in text.splitlines() if line.strip()])
            if not text.strip():
                result, _, _ = ocr_image(pdf_page_image(payload, index))
                for b in result:
                    b["location"] = f"PDF 第 {index + 1} 页 / {b['location']}"
                blocks.extend(result)
                lines.extend([[b["text"] for b in group] for group in _group_blocks(result)])
    elif extension in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
        blocks, width, height = ocr_image(payload)
        for group in _group_blocks(blocks):
            lines.append([b["text"] for b in group])
        extra_blocks = [{"text": "\t".join(b["text"] for b in group), "location": group[0]["location"], "score": min(b.get("score", 1) for b in group), "box": group[0]["box"]} for group in _group_blocks(blocks) if len(group) > 1]
        candidates = field_candidates(extra_blocks + blocks)
        return {"blocks": blocks, "candidates": candidates, "items": items_from_layout(blocks) or items_from_rows(lines), "width": width, "height": height}
    elif extension == ".txt":
        blocks = [{"text": text, "location": f"第 {idx + 1} 行"} for idx, text in enumerate(payload.decode("utf-8-sig").splitlines()) if text.strip()]
    else:
        raise ValueError("支持 XLSX、PDF、DOCX、TXT、JPG、PNG、WebP 等文件")
    return {"blocks": blocks, "candidates": field_candidates(blocks), "items": items_from_rows(lines), "width": width, "height": height}


def _xlsx_color(value, default):
    return str(value.rgb)[-6:] if value is not None and value.type == "rgb" else default


def import_excel_template(filename, payload, doc_type):
    book = load_workbook(io.BytesIO(payload), data_only=False)
    ws = book.active
    max_col, max_row = ws.max_column, ws.max_row
    if max_col > 40 or max_row > 200:
        raise ValueError("模板请控制在 40 列、200 行以内")
    columns = [max(30, min(1200, (ws.column_dimensions[get_column_letter(c)].width or 13) * 7 + 5)) for c in range(1, max_col + 1)]
    merges, covered, vertical_rows = {}, set(), set()
    for merged in ws.merged_cells.ranges:
        start = (merged.min_row, merged.min_col)
        merges[start] = (merged.max_col - merged.min_col + 1, merged.max_row - merged.min_row + 1)
        covered.update((r, c) for r in range(merged.min_row, merged.max_row + 1) for c in range(merged.min_col, merged.max_col + 1) if (r, c) != start)
        if merged.max_row>merged.min_row:
            vertical_rows.update(range(merged.min_row,merged.max_row+1))
    rows, warnings, field_labels = [], [], {}
    detail_mapping = None
    last_detail_mapping = {}
    repeat_index = None
    header_index = None
    original_row_map = {}
    detail_source_rows = set()
    def add_blank_detail():
        if detail_mapping is None or repeat_index is not None or header_index is None:
            return
        source = rows[header_index]
        cells = []
        for h in source["cells"]:
            style = {**BASE, **{k:v for k,v in h["style"].items() if k.startswith("border")}}
            value = cell(h["col"], span=h.get("span",1), style=style)
            if h["col"] in detail_mapping:
                value["field"] = "item." + detail_mapping[h["col"]]
            cells.append(value)
        rows.append(row(cells, 32, True))
    for ri in range(1, max_row + 1):
        cells, pending = [], None
        header = {ci - 1: ITEM_MAP[normal(ws.cell(ri, ci).value)] for ci in range(1, max_col + 1) if normal(ws.cell(ri, ci).value) in ITEM_MAP}
        is_header = "description" in header.values() and len(header) >= 2
        first_value = next((ws.cell(ri,ci).value for ci in range(1,max_col+1) if ws.cell(ri,ci).value not in (None,"")), "")
        is_footer = normal(first_value) in {"total","subtotal","合计","总计"} or normal(first_value) in FIELD_MAP
        if detail_mapping is not None and (is_header or is_footer):
            add_blank_detail()
            detail_mapping, repeat_index, header_index = None, None, None
        if is_header:
            for ci in range(1,max_col+1):
                value = ws.cell(ri,ci).value
                if ci-1 in header or not isinstance(value,str) or not value.strip():
                    continue
                key = "row_number" if value.strip()=="#" or normal(value) in {"no","序号"} else "photo" if normal(value) in {"img","photo","picture","图片"} else "custom_"+re.sub(r"[^\w]+","_",value.casefold()).strip("_")[:60]
                if key != "custom_":
                    header[ci-1]=key
            detail_mapping = header
            last_detail_mapping = header
            header_index = len(rows)
            for col,key in header.items():
                field_labels["item."+key] = str(ws.cell(ri,col+1).value)
        detail = {field: ws.cell(ri, col + 1).value for col, field in (detail_mapping or {}).items()}
        blank_row = all(ws.cell(ri,ci).value in (None,"") or ws.cell(ri,ci).data_type=="f" for ci in range(1,max_col+1))
        repeat = bool(detail_mapping and not is_header and not is_footer and ri not in vertical_rows and
                      (blank_row or any(detail.get(key) not in (None,"") for key in ("description","sku","quantity"))))
        is_total_row = normal(first_value) in {"total","subtotal","合计","总计"}
        total_keys = {"quantity":"total_quantity","packages":"total_packages","net_weight":"total_net_weight","gross_weight":"total_gross_weight","cbm":"total_cbm","amount":"subtotal" if normal(first_value)=="subtotal" else "total_amount"}
        for ci in range(1, max_col + 1):
            if (ri, ci) in covered:
                continue
            obj = ws.cell(ri, ci)
            span, row_span = merges.get((ri, ci), (1, 1))
            style = {**BASE, "font": obj.font.name or "Arial", "size": obj.font.sz or 10, "bold": bool(obj.font.bold), "italic": bool(obj.font.italic), "color": _xlsx_color(obj.font.color, BASE["color"]), "align": obj.alignment.horizontal if obj.alignment.horizontal in {"left", "center", "right"} else "left", "valign": obj.alignment.vertical if obj.alignment.vertical in {"top", "center", "bottom"} else "center", "wrap": bool(obj.alignment.wrap_text)}
            if obj.fill.patternType == "solid":
                style["fill"] = _xlsx_color(obj.fill.fgColor, "FFFFFF")
            for side_name in ("left","right","top","bottom"):
                side = getattr(obj.border,side_name)
                if side is not None and side.style:
                    style["border_"+side_name] = _xlsx_color(side.color,"A4B2BD")
            value = obj.value
            if obj.data_type == "f":
                warnings.append(f"{obj.coordinate} 的原公式需要在模板编辑器中映射为计算字段")
                value = ""
            item = cell(ci - 1, "" if value is None else str(value), span=span, row_span=row_span, style=style, number_format=obj.number_format if obj.number_format != "General" else None)
            if repeat and ci - 1 in detail_mapping and row_span == 1:
                item["field"], item["text"] = "item." + detail_mapping[ci - 1], ""
                if item["field"] == "item.unit_price":
                    item["number_format"] = "0.00##########"
            elif is_total_row and last_detail_mapping.get(ci-1) in total_keys and (obj.data_type=="f" or obj.value in (None,"") or isinstance(obj.value,(int,float))):
                item["field"],item["text"],pending = "total."+total_keys[last_detail_mapping[ci-1]],"",None
            elif pending:
                has_later_value = any(ws.cell(ri, next_col).value not in (None, "") for next_col in range(ci + span, max_col + 1))
                if value not in (None, "") or not has_later_value:
                    item["field"], item["text"], pending = pending, "", None
            else:
                pending = FIELD_MAP.get(normal(value))
                if normal(value) in {"total","合计","总计"} and doc_type in {"CI","PI","QT","SC"} and "amount" not in last_detail_mapping.values():
                    pending = "total_amount"
                if not pending and not is_header and not repeat and isinstance(value,str) and value.rstrip().endswith((":", "：")) and ci+span<=max_col:
                    label=value.rstrip().rstrip(":：").strip()
                    candidate="custom_"+re.sub(r"[^\w]+","_",label.casefold()).strip("_")[:60]
                    if candidate!="custom_":
                        pending=candidate
                        field_labels[candidate]=label
                if pending and pending.startswith("total_"):
                    pending = "total." + pending
            cells.append(item)
        if repeat:
            detail_source_rows.add(ri-1)
            if repeat_index is None:
                repeat_index = len(rows)
                rows.append(row(cells, max(12, min(500, (ws.row_dimensions[ri].height or 18) / 0.75)), True))
                rows[-1]["min_repeat"] = 1
            else:
                rows[repeat_index]["min_repeat"] += 1
            original_row_map[ri-1] = repeat_index
        else:
            original_row_map[ri-1] = len(rows)
            rows.append(row(cells, max(12, min(500, (ws.row_dimensions[ri].height or 18) / 0.75))))
    add_blank_detail()
    assets = []
    for image in ws._images:
        anchor = getattr(image.anchor, "_from", None)
        if anchor and anchor.row in detail_source_rows:
            warnings.append("原始商品行图片请在商品明细中录入，以便随商品动态排列")
        elif anchor and anchor.row in original_row_map and anchor.col < len(columns):
            try:
                assets.append({"row": original_row_map[anchor.row], "col": anchor.col, "data": base64.b64encode(image._data()).decode(), "width": min(image.width, 600), "height": min(image.height, 300)})
            except Exception:
                warnings.append("有图片未能导入")
    template = {"name": Path(filename).stem, "type": doc_type, "columns": columns, "rows": rows, "page": {"paper": "A3" if str(ws.page_setup.paperSize) == "8" else "A4", "orientation": ws.page_setup.orientation or "portrait", "margin": min(1.5, max(0.1, ws.page_margins.left or 0.35))}, "images": assets, "warnings": warnings, "field_labels": field_labels}
    book.close()
    return validate_template(template)


def template_from_layout(name, doc_type, blocks, width):
    if not blocks:
        raise ValueError("图片中没有识别到文字，请上传更清晰的文件")
    groups = _group_blocks(blocks)
    anchors = []
    tolerance = max(15, width * 0.035)
    for block in sorted(blocks, key=lambda x: x["box"][0]):
        left = block["box"][0]
        if not anchors or left - anchors[-1] > tolerance:
            anchors.append(left)
    if len(anchors) > 30:
        anchors = anchors[:30]
    columns = [max(35, min(450, (right - left) / width * 800)) for left, right in zip(anchors, anchors[1:] + [width])]
    rows = []
    detail_map = {}
    repeat_added = False
    for group in groups[:180]:
        by_col = {}
        for block in group:
            col = min(range(len(anchors)), key=lambda i: abs(anchors[i] - block["box"][0]))
            by_col[col] = (by_col[col] + " " if col in by_col else "") + block["text"]
        labels = {col: ITEM_MAP[normal(text)] for col, text in by_col.items() if normal(text) in ITEM_MAP}
        is_header = "description" in labels.values() and len(labels) >= 2
        if is_header:
            detail_map = labels
            repeat_added = False
        if any(normal(text) in {"total", "subtotal", "合计", "总计"} for text in by_col.values()):
            detail_map = {}
        repeat = bool(detail_map and not is_header and any(col in detail_map and detail_map[col] == "description" for col in by_col))
        if repeat and repeat_added:
            continue
        cells, pending = [], None
        column_indices = sorted(by_col)
        for index, col in enumerate(column_indices):
            text = by_col[col]
            span = max(1, (column_indices[index + 1] if index + 1 < len(column_indices) else len(columns)) - col)
            item = cell(col, text, span=span, style=BORDER)
            if repeat and col in detail_map:
                item["field"], item["text"] = "item." + detail_map[col], ""
            elif pending:
                item["field"], item["text"], pending = pending, "", None
            else:
                pending = FIELD_MAP.get(normal(text))
                if pending and pending.startswith("total_"):
                    pending = "total." + pending
                if pending is None:
                    match = field_candidates([{"text": text}])
                    if match:
                        candidate = match[0]
                        value = str(candidate["value"])
                        label = text[:text.rfind(value)]
                        item["field"] = ("total." if candidate["field"].startswith("total_") else "") + candidate["field"]
                        item["prefix"], item["text"] = label, ""
            cells.append(item)
        rows.append(row(cells, max(24, min(80, max(b["box"][3] - b["box"][1] for b in group) * 800 / width + 10)), repeat))
        if repeat:
            repeat_added = True
    return validate_template({"name": name, "type": doc_type, "columns": columns, "rows": rows, "page": {"paper": "A4", "orientation": "portrait", "margin": 0.35}, "images": [], "warnings": ["图片版式为可编辑还原草稿，请在模板编辑器核对字段绑定及明细重复行。"]})
