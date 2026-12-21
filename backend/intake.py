import base64
import io
import re
import tempfile
import threading
from copy import deepcopy
from pathlib import Path
from statistics import median

from docx import Document
from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter
from PIL import Image, ImageOps
from pypdf import PdfReader

from .templates import BASE, BORDER, cell, row, validate_template
from .languages import LABELS

ALIASES = {
    "invoice_no": ["invoice no", "invoice number", "invoice #", "inv no", "c/i no", "ci no", "发票号", "发票编号"],
    "date": ["invoice date", "quotation date", "quote date", "contract date", "date", "日期", "开票日期", "报价日期"],
    "po_no": ["po no", "p.o. no", "p/o no", "purchase order", "purchase order no", "订单号", "采购单号", "采购订单号"],
    "seller_name": ["seller", "exporter", "shipper", "supplier", "vendor", "from", "卖方", "出口商", "发货人", "供应商"],
    "seller_address": ["seller address", "exporter address", "shipper address", "卖方地址", "出口商地址", "发货人地址"],
    "buyer_name": ["buyer", "customer", "bill to", "sold to", "importer", "to", "买方", "客户名称", "客户", "采购方"],
    "buyer_address": ["buyer address", "customer address", "买方地址", "客户地址"],
    "consignee": ["consignee", "收货人", "收货方"],
    "notify": ["notify party", "notify", "通知方", "通知人"],
    "currency": ["currency", "币种", "货币"],
    "incoterm": ["incoterm", "incoterms", "trade term", "trade terms", "price term", "price terms", "贸易术语", "贸易条款", "价格条款"],
    "incoterm_place": ["named place", "指定地点"],
    "payment_terms": ["payment terms", "payment term", "payment", "付款方式", "付款条件"],
    "port_of_loading": ["port of loading", "loading port", "pol", "装运港", "起运港", "装货港", "发货港"],
    "port_of_discharge": ["port of discharge", "destination port", "discharge port", "pod", "目的港", "卸货港", "到货港"],
    "transport": ["transport", "transportation", "shipment by", "运输方式"],
    "shipping_marks": ["shipping marks", "shipping mark", "marks", "marks & nos", "唛头"],
    "package_type": ["package type", "packing type", "包装方式"],
    "freight": ["freight", "运费", "海运费"],
    "insurance": ["insurance", "保险费"],
    "discount": ["discount", "折扣"],
    "notes": ["remarks", "remark", "notes", "note", "备注", "说明"],
    "total_amount": ["total amount", "invoice total", "grand total", "total value", "总金额", "合计金额", "总价"],
    "total_quantity": ["total quantity", "total qty", "总数量"],
    "total_packages": ["total packages", "total cartons", "total ctns", "总件数", "总箱数"],
    "total_net_weight": ["total net weight", "total n.w.", "total nw", "总净重"],
    "total_gross_weight": ["total gross weight", "total g.w.", "total gw", "总毛重"],
    "total_cbm": ["total cbm", "total measurement", "total volume", "总体积", "总方数"],
    "quote_no": ["quotation no", "quotation number", "quotation #", "quote no", "quote #", "q/t no", "qt no", "报价单号", "报价编号"],
    "contract_no": ["contract no", "contract number", "sales contract no", "s/c no", "sc no", "合同号", "合同编号"],
    "packing_list_no": ["packing list no", "p/l no", "pl no", "p.l. no", "装箱单号", "装箱单编号"],
    "validity": ["validity", "quote validity", "valid until", "报价有效期", "有效期"],
    "lead_time": ["lead time", "delivery time", "交货周期", "交期"],
    "reference_no": ["reference no", "ref no", "ref. no", "our ref", "your ref", "参考号"],
    "seller_display_name": ["seller display name", "supplier display name", "出口商简称"],
    "seller_name_cn": ["seller name chinese", "公司中文名称", "出口商中文名称"],
    "seller_contact": ["seller contact", "shipper contact", "出口商联系人", "发货人联系人"],
    "seller_phone": ["seller tel", "seller phone", "shipper phone", "出口商电话", "发货人电话"],
    "seller_email": ["seller email", "seller e-mail", "shipper email", "出口商邮箱", "发货人邮箱"],
    "seller_website": ["seller website", "出口商网址"],
    "buyer_contact": ["buyer contact", "客户联系人"],
    "buyer_phone": ["buyer tel", "buyer phone", "客户电话"],
    "buyer_email": ["buyer email", "buyer e-mail", "客户邮箱"],
    "buyer_website": ["buyer website", "客户网址"],
    "consignee_address": ["consignee address", "收货人地址"],
    "consignee_contact": ["consignee contact", "收货人联系人"],
    "consignee_phone": ["consignee tel", "consignee phone", "收货人电话"],
    "consignee_email": ["consignee email", "consignee e-mail", "收货人邮箱"],
    "notify_address": ["notify address", "通知方地址"],
    "notify_contact": ["notify contact", "通知方联系人"],
    "notify_phone": ["notify phone", "notify tel", "通知方电话"],
    "notify_email": ["notify email", "notify e-mail", "通知方邮箱"],
    "delivery_terms": ["delivery terms", "交货条件"],
    "inspection_terms": ["inspection claims", "inspection terms", "检验及索赔"],
    "contract_terms": ["contract terms", "合同条款"],
    "vessel": ["vessel", "vessel name", "船名"],
    "voyage": ["voyage", "voyage no", "航次"],
    "bl_no": ["b/l no", "bill of lading no", "提单号"],
    "booking_no": ["booking no", "订舱号"],
    "container_no": ["container no", "container number", "集装箱号"],
    "seal_no": ["seal no", "封条号"],
    "etd": ["etd", "预计开船日期", "预计离港日期"],
    "eta": ["eta", "预计到港日期"],
    "destination": ["final destination", "最终目的地"],
    "pi_no": ["proforma invoice no", "pro forma invoice no", "p/i no", "pi no", "形式发票号", "形式发票编号"],
    "ci_no": ["commercial invoice no", "商业发票号", "商业发票编号"],
    "incoterm_version": ["incoterms version", "贸易术语版本"],
    "shipment_date": ["shipment date", "actual shipment date", "实际出运日期", "出运日期"],
    "seller_tax_id": ["seller tax id", "出口商税号"],
    "buyer_tax_id": ["buyer tax id", "买方税号"],
    "consignee_tax_id": ["consignee tax id", "收货方税号"],
    "importer_name": ["importer of record", "进口申报人"],
    "importer_address": ["importer address", "进口申报人地址"],
    "importer_tax_id": ["importer tax id", "进口申报人税号"],
    "beneficiary_name": ["beneficiary", "beneficiary name", "收款人名称", "收款人"],
    "bank_name": ["beneficiary bank", "bank name", "收款银行"],
    "bank_account": ["account no", "bank account", "a/c no", "银行账号"],
    "swift_code": ["swift/bic", "swift code", "swift", "bic", "SWIFT 编码"],
    "bank_address": ["bank address", "银行地址"],
    "quality_terms": ["quality requirements", "质量要求"],
    "packing_terms": ["packing terms", "包装条款"],
    "documents_terms": ["documents required", "应提供单据"],
    "breach_terms": ["breach / remedies", "违约及补救"],
    "force_majeure_terms": ["force majeure", "不可抗力"],
    "governing_law": ["governing law", "适用法律"],
    "dispute_terms": ["dispute resolution", "争议解决"],
    "declaration_text": ["declaration", "声明内容"],
}
ITEM_ALIASES = {
    "sku": ["sku", "item no", "item number", "item code", "product code", "part no", "model no", "货号", "型号", "商品编码", "产品编号"],
    "description": ["description", "description of goods", "goods description", "product", "product name", "item description", "commodity", "品名", "品名及描述", "品名及规格", "商品名称", "商品名称及描述", "产品名称", "产品名称及描述", "货物描述"],
    "quantity": ["qty", "quantity", "total qty", "order qty", "数量", "总数量"],
    "unit": ["unit", "uom", "单位"],
    "unit_price": ["unit price", "price", "u/p", "rate", "单价", "价格"],
    "amount": ["amount", "line amount", "total price", "total amount", "ext price", "subtotal", "金额", "总价"],
    "hs_code": ["hs code", "h.s. code", "hscode", "tariff code", "税号", "海关编码"],
    "origin": ["origin", "country of origin", "原产国", "原产地"],
    "packages": ["packages", "cartons", "ctns", "ctn", "pkgs", "pkg", "箱数", "件数"],
    "net_weight": ["net weight", "n.w. (kg)", "n.w. (kgs)", "n.w.", "nw", "nw (kg)", "nw (kgs)", "净重", "净重(kg)", "净重(kgs)"],
    "gross_weight": ["gross weight", "g.w. (kg)", "g.w. (kgs)", "g.w.", "gw", "gw (kg)", "gw (kgs)", "毛重", "毛重(kg)", "毛重(kgs)"],
    "cbm": ["cbm", "volume", "measurement", "measurement (cbm)", "vol", "体积", "方数"],
    "moq": ["moq", "minimum order quantity", "最小起订量"],
    "price_tiers": ["price tiers", "阶梯报价"],
    "specification": ["specification", "specs", "spec", "规格型号", "规格"],
    "carton_no": ["carton no", "carton number", "ctn no", "ctns no", "箱号"],
    "packing": ["packing", "packaging", "包装方式"],
    "qty_per_carton": ["qty per carton", "quantity per carton", "qty/ctn", "pcs/ctn", "qty per", "每箱数量"],
    "carton_size": ["carton size", "carton size (cm)", "carton dimensions", "meas.(cm)", "meas(cm)", "meas", "dimensions", "外箱尺寸", "箱规"],
}
EXTRA_ITEM_HEADERS = {
    "row_number": ["#", "no", "no.", "s/n", "sn", "sr no", "序号", "项号"],
    "photo": ["img", "image", "photo", "picture", "pic", "图", "图片", "商品图片", "产品图片"],
}

CURRENCY_TOKENS = {
    "US$": "USD", "USD": "USD", "$": "USD",
    "EUR": "EUR", "€": "EUR",
    "GBP": "GBP", "£": "GBP",
    "RMB": "CNY", "CNY": "CNY", "¥": "CNY", "￥": "CNY",
    "JPY": "JPY", "C$": "CAD", "CAD": "CAD", "A$": "AUD", "AUD": "AUD",
    "HK$": "HKD", "HKD": "HKD", "CHF": "CHF",
}
UNIT_RE = re.compile(r"\b(PCS|PC|SETS?|BOX(?:ES)?|CTNS?|CARTONS?|PKGS?|PAIRS?|UNITS?|EA|DOZ|KGS?|G|TONS?|MT|M|CM|SQM|ROLLS?|BAGS?|DRUMS?|PALLETS?)\b", re.I)
DOC_TITLE_MAP = {
    "QUOTATION": "QT", "PRICE QUOTATION": "QT", "SALES QUOTATION": "QT", "报价单": "QT",
    "PROFORMA INVOICE": "PI", "PRO FORMA INVOICE": "PI", "形式发票": "PI",
    "SALES CONTRACT": "SC", "PURCHASE CONTRACT": "SC", "销售合同": "SC", "购销合同": "SC",
    "COMMERCIAL INVOICE": "CI", "INVOICE": "CI", "商业发票": "CI", "发票": "CI",
    "PACKING LIST": "PL", "装箱单": "PL",
}
INCOTERM_CODES = {"EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DDP"}
NUMERIC_KEYS = {"quantity", "unit_price", "amount", "packages", "net_weight", "gross_weight", "cbm", "qty_per_carton", "moq"}
MONETARY_KEYS = {"unit_price", "amount", "total_amount", "subtotal", "freight", "insurance", "discount"}


def normal(value):
    return re.sub(r"[\s.：:#()（）]+", "", str(value or "").casefold())


FIELD_MAP = {normal(alias): field for field, labels in ALIASES.items() for alias in labels}
ITEM_MAP = {normal(alias): field for field, labels in ITEM_ALIASES.items() for alias in labels}
EXTENDED_ITEM_MAP = {**ITEM_MAP, **{normal(alias): field for field, labels in EXTRA_ITEM_HEADERS.items() for alias in labels}}
for label, translations in LABELS.items():
    for mapping in (FIELD_MAP, ITEM_MAP, EXTENDED_ITEM_MAP):
        field = mapping.get(normal(label))
        if field:
            for translation in translations.values():
                mapping.setdefault(normal(translation), field)


def _split_bilingual_parts(text):
    raw = str(text or "").strip()
    if not raw:
        return []
    # Protect common trade abbreviations containing slashes before splitting bilingual headers.
    protected = re.sub(r"\b([A-Za-z])\s*/\s*([A-Za-z])\b", r"\1__SLASH__\2", raw)
    parts = [p.replace("__SLASH__", "/").strip(" :：-·|") for p in re.split(r"[/／\n]+", protected) if p.strip()]
    return [raw] + [p for p in parts if p != raw]


def match_field_label(text, allow_short_party=True):
    raw = str(text or "").strip().rstrip(":： ")
    if raw.upper() in DOC_TITLE_MAP:
        return None
    if not raw:
        return None
    candidates = _split_bilingual_parts(raw)
    for part in candidates:
        key = normal(part)
        if not allow_short_party and key in {'from', 'to'}:
            continue
        if key in FIELD_MAP:
            return FIELD_MAP[key]
        stripped = re.sub(r"[（(][^）)]*[）)]", "", part).strip()
        skey = normal(stripped)
        if skey and (allow_short_party or skey not in {'from', 'to'}) and skey in FIELD_MAP:
            return FIELD_MAP[skey]
    return None


def match_item_header(text, include_extra=False):
    raw = str(text or "").strip()
    if not raw:
        return None
    if include_extra and raw == '#':
        return "row_number"
    mapping = EXTENDED_ITEM_MAP if include_extra else ITEM_MAP
    for part in _split_bilingual_parts(raw):
        key = normal(part)
        if key in mapping:
            return mapping[key]
        stripped = re.sub(r"[（(][^）)]*[）)]", "", part).strip()
        skey = normal(stripped)
        if skey in mapping:
            return mapping[skey]
    return None


def is_summary_text(text):
    raw = str(text or "").strip()
    if not raw:
        return False
    lower = raw.casefold()
    if re.match(r"^(?:grand\s+|sub\s*-?\s*)?total\b", lower):
        return True
    if re.match(r"^subtotal\b", lower):
        return True
    if re.match(r"^(?:合计|总计|小计|总金额|总数量|总箱数|总件数|总净重|总毛重|总体积)", raw):
        return True
    if re.match(r"^(?:remarks?|notes?|terms|declaration|for\s+and\s+on\s+behalf|authorized\s+signature|bank\s+info|beneficiary|备注|说明|声明|签章)", lower):
        return True
    return False


def infer_number_style(texts):
    """Infer dot vs comma decimal style from monetary/numeric strings in the document."""
    styles = set()
    for text in texts:
        s = str(text or "").strip()
        for match in re.finditer(r"\d[\d.,]*\d", s):
            token = match.group()
            if "." in token and "," in token:
                styles.add("dot" if token.rfind(".") > token.rfind(",") else "comma")
            elif re.search(r"\.\d{1,2}$", token) and token.count(".") == 1:
                styles.add("dot")
            elif re.search(r",\d{1,2}$", token) and token.count(",") == 1:
                styles.add("comma")
    return next(iter(styles)) if len(styles) == 1 else "auto"


def parse_numeric_text(text, style='auto'):
    """Strip currency symbols, thousand separators, and units; return (clean_number, currency, unit)."""
    raw = str(text or "").strip()
    if not raw:
        return "", None, None
    currency = None
    working = raw
    for token in sorted(CURRENCY_TOKENS, key=len, reverse=True):
        if len(token) == 1:
            if token in working:
                currency = CURRENCY_TOKENS[token]
                working = working.replace(token, " ")
                break
        else:
            pattern = re.compile(r"(?<![A-Za-z])" + re.escape(token) + r"(?![A-Za-z])", re.I)
            if pattern.search(working):
                currency = CURRENCY_TOKENS[token]
                working = pattern.sub(" ", working)
                break
    unit = None
    unit_match = UNIT_RE.search(working)
    if unit_match:
        unit = unit_match.group(1).upper()
        working = UNIT_RE.sub(" ", working)
    working = working.strip().replace("−", "-").replace("，", ",").replace("．", ".")
    num_match = re.search(r"[+-]?\d+(?:[\s.,]\d+)*", working)
    if not num_match:
        return "", currency, unit
    # Reject strings that still contain unrelated letters (e.g. 'TOTAL: 13,900' handled elsewhere, or SKUs like 'A-123').
    leftover = (working[:num_match.start()] + working[num_match.end():]).strip(" :/()-·•")
    if leftover:
        return "", currency, unit
    token = num_match.group().strip()
    if re.search(r"\s", token):
        if re.fullmatch(r"[+-]?\d{1,3}(?:\s\d{3})+(?:[.,]\d+)?", token):
            token = re.sub(r"\s+", "", token)
        else:
            return "", currency, unit
    if "," in token and "." in token:
        if token.rfind(".") > token.rfind(","):
            token = token.replace(",", "")
        else:
            token = token.replace(".", "").replace(",", ".")
    elif "," in token:
        parts = token.lstrip("+-").split(",")
        if style == "dot":
            if len(parts[0]) <= 3 and all(len(p) == 3 for p in parts[1:]):
                token = token.replace(",", "")
        elif style == "comma":
            if len(parts) == 2:
                token = token.replace(",", ".")
        else:
            if len(parts) > 2 and all(len(p) == 3 for p in parts[1:]):
                token = token.replace(",", "")
            elif len(parts) == 2 and len(parts[1]) == 3 and 1 <= len(parts[0]) <= 3 and parts[0] != "0":
                # Ambiguous without style; keep comma so domain can flag unless document style is known.
                pass
            elif len(parts) == 2 and len(parts[1]) in (1, 2):
                token = token.replace(",", ".")
    return token, currency, unit


def _detect_doc_type(blocks):
    for b in blocks[:25]:
        text = str(b.get("text", "")).strip()
        upper = text.upper()
        for title, code in DOC_TITLE_MAP.items():
            if title == upper or title in upper:
                return code
    return None


def field_candidates(blocks):
    results = []
    inferred_style = infer_number_style([b.get("text", "") for b in blocks])
    for index, block in enumerate(blocks):
        text = str(block.get("text", "")).strip()
        if not text:
            continue
        split = re.split(r"[:：\t]", text, maxsplit=1)
        label, value = split[0], split[1].strip() if len(split) == 2 else ""
        field = match_field_label(label, allow_short_party=False)
        original = text
        if field and not value and index + 1 < len(blocks) and not block.get("box"):
            following = str(blocks[index + 1].get("text", "")).strip()
            if following and not match_field_label(following, allow_short_party=True):
                value, original = following, f"{text} {following}"
        if not field:
            for alias, key in sorted(((alias, key) for key, labels in ALIASES.items() for alias in labels if alias not in {"from", "to"}), key=lambda x: len(x[0]), reverse=True):
                match = re.match(r"^" + re.escape(alias) + r"[.：:\s]+(.+)$", text, re.I)
                if match:
                    field, value = key, match.group(1).strip()
                    break
        if field and value and not match_field_label(value, allow_short_party=False):
            if field in MONETARY_KEYS or field.startswith("total_"):
                clean, cur, _ = parse_numeric_text(value, inferred_style)
                if clean:
                    value = clean
                if cur:
                    results.append({"field": "currency", "value": cur, "source_text": original, "location": block.get("location", "原文"), "box": block.get("box"), "score": block.get("score")})
            results.append({"field": field, "value": value, "source_text": original, "location": block.get("location", "原文"), "box": block.get("box"), "score": block.get("score")})
    return _dedupe_candidates(results)


def _dedupe_candidates(results):
    unique = {}
    for candidate in results:
        val = str(candidate.get("value", "")).strip()
        if not val:
            continue
        identity = (candidate["field"], val.casefold())
        if identity not in unique:
            unique[identity] = {**candidate, 'value': val}
    return list(unique.values())


def _clean_item(item, style='auto', default_unit=None):
    cleaned = {}
    inferred_currency = None
    for key, raw in item.items():
        if key in {"row_number", "photo"}:
            continue
        if key in {"photos", "description_parts", "translations"}:
            cleaned[key] = raw
            continue
        val = str(raw or "").strip()
        if not val:
            continue
        if key in NUMERIC_KEYS:
            num, cur, unit = parse_numeric_text(val, style)
            if cur and not inferred_currency:
                inferred_currency = cur
            if key == "quantity" and unit and "unit" not in item:
                cleaned["unit"] = unit
            if num:
                cleaned[key] = num
        else:
            cleaned[key] = val
    if default_unit and "unit" not in cleaned and cleaned.get("quantity"):
        cleaned["unit"] = default_unit
    return cleaned, inferred_currency


def items_from_rows(rows):
    items, mapping = [], None
    all_texts = [str(v) for line in rows for v in line if v not in (None, "")]
    style = infer_number_style(all_texts)
    for line in rows:
        values = [str(value or "").strip() if not isinstance(value, (float, int)) else str(value) for value in line]
        headers = {}
        for i, v in enumerate(values):
            key = match_item_header(v, include_extra=True)
            if key:
                headers[i] = key
        if "description" in headers.values() and len(headers) >= 2:
            mapping = headers
            continue
        if mapping is None:
            continue
        non_empty = [v for v in values if v]
        if not non_empty:
            continue
        if any(is_summary_text(v) for v in non_empty[:3]) or any(is_summary_text(v) for v in non_empty if ':' in v or '：' in v):
            mapping = None
            continue
        raw_item = {key: values[i] for i, key in mapping.items() if i < len(values) and values[i] != ''}
        item, _ = _clean_item(raw_item, style=style)
        if item.get("description") and not is_summary_text(item["description"]) and (item.get("quantity") or item.get("sku") or item.get("unit_price") or item.get("amount")):
            items.append(item)
    return items


def rows_to_blocks(rows, location):
    blocks = []
    for idx, line in enumerate(rows):
        values = [str(x) if x is not None else "" for x in line]
        for ci, text in enumerate(values):
            if not text.strip():
                continue
            if match_field_label(text, allow_short_party=False):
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


def _bx(b):
    return (b["box"][0] + b["box"][2]) / 2


def _by(b):
    return (b["box"][1] + b["box"][3]) / 2


def _find_header_columns(groups):
    """Locate the item table header row(s), merging stacked bilingual header rows when present."""
    for idx, group in enumerate(groups):
        found = []
        for b in group:
            key = match_item_header(b["text"], include_extra=True)
            if key:
                found.append((b, key))
        keys = {k for _, k in found}
        if len(keys) >= 2 and "description" in keys:
            header_bottom = max(b['box'][3] for b in group)
            header_height = max(12, median(b['box'][3] - b['box'][1] for b in group))
            consumed = idx
            # Merge a second stacked header row (e.g. Chinese row above English row) if closely adjacent.
            if idx + 1 < len(groups):
                nxt = groups[idx + 1]
                nxt_top = min(b['box'][1] for b in nxt)
                nxt_found = [(b, match_item_header(b['text'], include_extra=True)) for b in nxt]
                nxt_hits = [(b, k) for b, k in nxt_found if k]
                if nxt_top - header_bottom <= header_height * 1.4 and len(nxt_hits) >= 2:
                    for nb, nk in nxt_hits:
                        if not any(abs(_bx(nb) - _bx(fb)) < max(25, (fb['box'][2] - fb['box'][0])) for fb, _ in found):
                            found.append((nb, nk))
                    header_bottom = max(header_bottom, max(b['box'][3] for b in nxt))
                    consumed = idx + 1
            found.sort(key=lambda pair: _bx(pair[0]))
            return consumed, header_bottom, found
    return None, None, []


def _column_intervals(header_pairs, blocks, header_bottom, width):
    """Build non-overlapping [left, right] horizontal bounds for each table column."""
    cols = [(b, key) for b, key in header_pairs]
    keys = [k for _, k in cols]
    # Detect an unlabeled leading row-number column (1, 2, 3...) to the left of first header.
    first_x0 = cols[0][0]["box"][0]
    if "row_number" not in keys and first_x0 > 20:
        leading_nums = [
            b for b in blocks
            if b["box"][1] > header_bottom and b["box"][2] <= first_x0 + 8
            and re.fullmatch(r"\d{1,3}", str(b["text"]).strip())
        ]
        if leading_nums:
            synth = {"text": "#", "box": [min(b["box"][0] for b in leading_nums), cols[0][0]["box"][1], max(b["box"][2] for b in leading_nums), cols[0][0]["box"][3]]}
            cols.insert(0, (synth, "row_number"))
    # Compute split boundaries between consecutive columns.
    bounds = []
    for i, (b, key) in enumerate(cols):
        if i == 0:
            left = 0.0
        else:
            prev_b, prev_key = cols[i - 1]
            if key in {"description", "specification", "sku"} and prev_key in {"row_number", "photo", "sku"}:
                left = min(b["box"][0] - 4, (prev_b["box"][2] + b["box"][0]) / 2)
            elif key in NUMERIC_KEYS and prev_key in {"description", "specification"}:
                # Numeric columns are often right-aligned or centered; keep wide space for description.
                if i + 1 < len(cols):
                    step = _bx(cols[i + 1][0]) - _bx(b)
                    left = max(prev_b['box'][2] + 8, _bx(b) - step * 0.55)
                else:
                    left = (prev_b["box"][2] + b["box"][0]) / 2
            else:
                left = (_bx(prev_b) + _bx(b)) / 2
        if i == len(cols) - 1:
            right = float(width or (b['box'][2] + 500))
        else:
            right = 0.0  # filled in next pass
        bounds.append([left, right, key, b])
    for i in range(len(bounds) - 1):
        bounds[i][1] = bounds[i + 1][0]
    return bounds


def items_from_layout(blocks, image=None, default_unit=None):
    if not blocks:
        return []
    groups = _group_blocks(blocks)
    header_idx, header_bottom, header_pairs = _find_header_columns(groups)
    if header_idx is None:
        return []
    width = max(b["box"][2] for b in blocks) + 40
    intervals = _column_intervals(header_pairs, blocks, header_bottom, width)
    style = infer_number_style([b["text"] for b in blocks if b["box"][1] > header_bottom])
    items = []
    item_y_ranges = []
    for group in groups[header_idx + 1:]:
        row_texts = [str(b["text"]).strip() for b in group if str(b["text"]).strip()]
        if not row_texts:
            continue
        # Stop table parsing at summary / total / incoterm footer / remarks rows.
        joined_row = " ".join(row_texts)
        if any(is_summary_text(t) for t in row_texts):
            break
        if re.match(r"^(?:EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", joined_row, re.I):
            break
        raw_item = {}
        for b in group:
            cx = _bx(b)
            chosen = next((iv for iv in intervals if iv[0] <= cx < iv[1]), None)
            if chosen is None:
                chosen = min(intervals, key=lambda iv: abs((iv[0] + iv[1]) / 2 - cx))
            key = chosen[2]
            raw_item[key] = (raw_item[key] + " " if key in raw_item else "") + b["text"].strip()
        cleaned, _ = _clean_item(raw_item, style=style, default_unit=default_unit)
        y_top = min(b["box"][1] for b in group)
        y_bot = max(b["box"][3] for b in group)
        has_anchor = bool(cleaned.get('quantity') or cleaned.get('unit_price') or cleaned.get('amount') or cleaned.get('sku') or cleaned.get('packages'))
        if cleaned.get('description') and has_anchor:
            items.append(cleaned)
            item_y_ranges.append([y_top, y_bot])
        elif items and cleaned.get('description') and not has_anchor:
            # Continuation line for the previous item's description (e.g. model/glaze/dimensions).
            prev_top, prev_bot = item_y_ranges[-1]
            line_h = max(14, prev_bot - prev_top)
            if y_top - prev_bot <= max(45, line_h * 1.8):
                items[-1]["description"] = items[-1]["description"] + "\n" + cleaned["description"]
                item_y_ranges[-1][1] = y_bot
        elif items and cleaned.get('specification') and not has_anchor:
            prev_top, prev_bot = item_y_ranges[-1]
            line_h = max(14, prev_bot - prev_top)
            if y_top - prev_bot <= max(45, line_h * 1.8):
                existing_spec = items[-1].get("specification", "")
                items[-1]["specification"] = (existing_spec + "\n" if existing_spec else "") + cleaned["specification"]
                item_y_ranges[-1][1] = y_bot
    # Optionally crop product thumbnails when source image and photo column exist.
    photo_iv = next((iv for iv in intervals if iv[2] == "photo"), None)
    if image is not None and photo_iv is not None and items:
        import numpy as np
        x1 = max(0, int(photo_iv[0]) + 2)
        x2 = min(image.width, int(photo_iv[1]) - 2)
        if x2 - x1 >= 16:
            for idx, (y_top, y_bot) in enumerate(item_y_ranges):
                pad_top = max(0, int(y_top) - 6)
                pad_bot = min(image.height, int(y_bot) + 8)
                if pad_bot - pad_top >= 16:
                    cropped = image.crop((x1, pad_top, x2, pad_bot))
                    arr = np.asarray(cropped)
                    mask = (arr.mean(axis=2) < 205) | ((arr.max(axis=2).astype(int) - arr.min(axis=2)) > 35)
                    ys, xs = np.where(mask)
                    if len(xs) > 20:
                        photo = cropped.crop((int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)))
                        buf = io.BytesIO()
                        photo.save(buf, format="PNG")
                        items[idx]["photos"] = [{"data": base64.b64encode(buf.getvalue()).decode(), "width": photo.width, "height": photo.height}]
    return items


def extract_spatial_candidates(blocks, width, height, doc_type=None):
    """Extract business fields using 2D spatial layout context (headers, FROM/TO columns, compound lines, footers)."""
    if not blocks:
        return [], {}
    inferred_doc_type = _detect_doc_type(blocks) or doc_type
    inferred_style = infer_number_style([b.get("text", "") for b in blocks])
    number_field = {'QT': 'quote_no', 'PI': 'pi_no', 'SC': 'contract_no', 'CI': 'ci_no', 'PL': 'packing_list_no'}.get(inferred_doc_type, 'invoice_no')
    groups = _group_blocks(blocks)
    header_idx, header_bottom, _ = _find_header_columns(groups)
    table_top = min(b['box'][1] for b in groups[header_idx]) if header_idx is not None else height
    candidates = []
    meta = {'doc_type': inferred_doc_type, 'number_style': inferred_style, 'currency': None, 'default_unit': None}

    def add(field, value, block, source_text=None):
        val = str(value or "").strip()
        if val:
            candidates.append({"field": field, "value": val, "source_text": source_text or block.get("text", val), "location": block.get("location", "图片"), "box": block.get("box"), "score": block.get("score")})

    top_blocks = [b for b in blocks if b['box'][3] <= table_top + 4]
    footer_blocks = [b for b in blocks if header_bottom is not None and b['box'][1] > header_bottom]

    # 1. Compound document number + date lines (e.g. 'No.QT-2026-0816 · 2026-12-17')
    for b in top_blocks:
        text = str(b["text"]).strip()
        date_match = re.search(r"\b(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z.]*\s*\d{1,2},?\s*\d{4})\b", text, re.I)
        if date_match and re.search(r"(?:No\.?|#|QT|PI|CI|PL|SC|INV)[\s\-:.]*[A-Z0-9\-/]{3,}", text, re.I):
            add('date', date_match.group(1).replace('/', '-'), b)
            prefix_part = text[:date_match.start()].strip(' ·•|-:：')
            doc_no = re.sub(r"^(?:No\.?|Number|#|Ref\.?\s*No\.?)\s*[:：]?\s*", "", prefix_part, flags=re.I).strip(" ·•|-")
            if doc_no and len(doc_no) >= 3:
                add(number_field, doc_no, b)

    # 2. Same-row right-hand value pairing for labeled fields (e.g. 'PORT OF LOADING:' -> 'NINGBO, CHINA')
    for group in groups:
        for idx, b in enumerate(group):
            text = str(b["text"]).strip()
            split = re.split(r"[:：]", text, maxsplit=1)
            if len(split) == 2 and split[1].strip():
                key = match_field_label(split[0], allow_short_party=False)
                if key:
                    val = split[1].strip()
                    if key in MONETARY_KEYS or key.startswith("total_"):
                        num, cur, _ = parse_numeric_text(val, inferred_style)
                        if cur and not meta['currency']:
                            meta['currency'] = cur
                            add('currency', cur, b)
                        if num:
                            val = num
                    add(key, val, b)
                continue
            key = match_field_label(text, allow_short_party=False)
            if key and idx + 1 < len(group):
                nxt = group[idx + 1]
                nxt_text = str(nxt["text"]).strip()
                if nxt_text and not match_field_label(nxt_text, allow_short_party=True) and (nxt['box'][0] - b['box'][2]) < width * 0.25:
                    val = nxt_text
                    if key in MONETARY_KEYS or key.startswith("total_"):
                        num, cur, _ = parse_numeric_text(val, inferred_style)
                        if cur and not meta['currency']:
                            meta['currency'] = cur
                            add('currency', cur, nxt, f'{text} {nxt_text}')
                        if num:
                            val = num
                    add(key, val, nxt, f'{text} {nxt_text}')

    # 3. Party column blocks: FROM / TO / SELLER / BUYER / EXPORTER / SHIPPER / CONSIGNEE
    party_roles = {
        "from": "seller", "seller": "seller", "exporter": "seller", "shipper": "seller", "supplier": "seller",
        "to": "buyer", "buyer": "buyer", "customer": "buyer", "billto": "buyer", "soldto": "buyer",
        "consignee": "consignee",
    }
    party_headers = []
    for b in top_blocks:
        for part in _split_bilingual_parts(b['text']):
            nk = normal(part)
            if nk in party_roles:
                party_headers.append((b, party_roles[nk]))
                break
    # Sort party headers left-to-right to form column x-ranges.
    party_headers.sort(key=lambda p: p[0]['box'][0])
    header_top_min = min((p[0]['box'][1] for p in party_headers), default=table_top)
    # Company full name above the party block (e.g. 'Ningbo Maplewave Homeware Co., Ltd.')
    company_re = re.compile(r"(?:Co\.,?\s*Ltd\.?|Limited|LLC|Inc\.?|Corp\.?|Trading|Industries|Homeware|有限公司|贸易公司)", re.I)
    top_seller = None
    for b in top_blocks:
        if b['box'][3] <= header_top_min and company_re.search(b['text']) and not any(t in b['text'].upper() for t in DOC_TITLE_MAP):
            top_seller = b
            add('seller_name', b['text'].strip(), b)
            break

    for idx, (hb, role) in enumerate(party_headers):
        col_left = max(0, hb['box'][0] - width * 0.05)
        if idx + 1 < len(party_headers) and abs(party_headers[idx + 1][0]['box'][1] - hb['box'][1]) < max(30, height * 0.08):
            col_right = party_headers[idx + 1][0]['box'][0] - 8
        else:
            col_right = width
        sub_blocks = sorted(
            [b for b in top_blocks if b is not hb and b['box'][1] >= hb['box'][3] - 4 and b['box'][1] < table_top - 4 and col_left <= _bx(b) < col_right and b['box'][0] >= col_left - 10],
            key=lambda b: (b['box'][1], b['box'][0]),
        )
        addr_lines = []
        name_set = False
        for sb in sub_blocks:
            st = str(sb["text"]).strip()
            if not st or match_field_label(st, allow_short_party=False):
                break
            if re.match(r"^(?:tel|phone|fax|电话)[:：\s]", st, re.I):
                add(f"{role}_phone", re.sub(r"^(?:tel|phone|fax|电话)[:：\s]+", "", st, flags=re.I), sb)
                continue
            if re.match(r"^(?:e-?mail|邮箱)[:：\s]", st, re.I):
                add(f"{role}_email", re.sub(r"^(?:e-?mail|邮箱)[:：\s]+", "", st, flags=re.I), sb)
                continue
            if re.match(r"^(?:contact|attn|联系人)[:：\s]", st, re.I):
                add(f"{role}_contact", re.sub(r"^(?:contact|attn|联系人)[:：\s]+", "", st, flags=re.I), sb)
                continue
            if re.match(r"^(?:web|website|网址)[:：\s]", st, re.I):
                add(f"{role}_website", re.sub(r"^(?:web|website|网址)[:：\s]+", "", st, flags=re.I), sb)
                continue
            if not name_set:
                name_set = True
                if role == "seller":
                    if top_seller is not None and st != top_seller['text'].strip():
                        add('seller_display_name', st, sb)
                    else:
                        add('seller_name', st, sb)
                elif role == "buyer":
                    add('buyer_name', st, sb)
                else:
                    add('consignee', st, sb)
            else:
                addr_lines.append((st, sb))
        if addr_lines:
            add(f"{role}_address", ", ".join(t for t, _ in addr_lines), addr_lines[0][1], " ".join(t for t, _ in addr_lines))

    # 4. Footer summary lines (e.g. 'FOB NINGBO- USD · 3,500 PCS', 'TOTAL: $13,900.00')
    for b in footer_blocks:
        text = str(b["text"]).strip()
        tot_match = re.match(r"^(?:grand\s+|sub\s*-?\s*)?total(?:\s+amount)?\s*[:：]?\s*(.+)$", text, re.I)
        if tot_match:
            num, cur, _ = parse_numeric_text(tot_match.group(1), inferred_style)
            if num:
                add('total_amount', num, b)
            if cur:
                meta['currency'] = meta['currency'] or cur
                add('currency', cur, b)
        term_match = re.search(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+([A-Za-z][A-Za-z\s]{1,30}?)(?=\s*[-·•/,|]|\s+(?:USD|EUR|GBP|CNY|JPY|AUD|CAD|CHF)\b|$)", text, re.I)
        if term_match:
            add('incoterm', term_match.group(1).upper(), b)
            place = term_match.group(2).strip(' -·•,')
            if place:
                add('incoterm_place', place, b)
        cur_match = re.search(r"\b(USD|EUR|GBP|CNY|RMB|JPY|AUD|CAD|CHF|HKD)\b", text)
        if cur_match:
            cur = CURRENCY_TOKENS.get(cur_match.group(1).upper(), cur_match.group(1).upper())
            meta['currency'] = meta['currency'] or cur
            add('currency', cur, b)
        qty_unit_match = re.search(r"(\d[\d,.]*)\s*(PCS|PC|SETS?|BOX(?:ES)?|CTNS?|CARTONS?|PKGS?|PAIRS?|UNITS?)\b", text, re.I)
        if qty_unit_match:
            num, _, unit = parse_numeric_text(qty_unit_match.group(0), inferred_style)
            if num:
                add('total_quantity', num, b)
            if unit and not meta['default_unit']:
                meta['default_unit'] = unit

    return _dedupe_candidates(candidates), meta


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


def extract_from_image_blocks(payload, blocks, width, height):
    lines = []
    with Image.open(io.BytesIO(payload)) as original:
        img = ImageOps.exif_transpose(original).convert("RGB").resize((width, height))
    for group in _group_blocks(blocks):
        lines.append([b["text"] for b in group])
    extra_blocks = [{"text": "\t".join(b["text"] for b in group), "location": group[0]["location"], "score": min(b.get("score", 1) for b in group), "box": group[0]["box"]} for group in _group_blocks(blocks) if len(group) > 1]
    spatial_cands, meta = extract_spatial_candidates(blocks, width, height)
    base_cands = field_candidates(extra_blocks + blocks)
    candidates = _dedupe_candidates(spatial_cands + base_cands)
    items = items_from_layout(blocks, image=img, default_unit=meta.get('default_unit')) or items_from_rows(lines)
    if not meta.get('currency'):
        for b in blocks:
            _, cur, _ = parse_numeric_text(b.get('text', ''), meta.get('number_style', 'auto'))
            if cur:
                meta['currency'] = cur
                candidates = _dedupe_candidates(candidates + [{"field": "currency", "value": cur, "source_text": b["text"], "location": b.get("location", "图片"), "box": b.get("box"), "score": b.get("score")}])
                break
    return {"blocks": blocks, "candidates": candidates, "items": items, "width": width, "height": height, "inferred_doc_type": meta.get("doc_type"), "inferred_currency": meta.get("currency"), "inferred_number_style": meta.get("number_style", "auto")}

def extract_file(filename, payload):
    extension = Path(filename).suffix.lower()
    blocks, lines, width, height = [], [], None, None
    meta = {}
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
                page_png = pdf_page_image(payload, index)
                result, pw, ph = ocr_image(page_png)
                width, height = width or pw, height or ph
                for b in result:
                    b["location"] = f"PDF 第 {index + 1} 页 / {b['location']}"
                blocks.extend(result)
                lines.extend([[b["text"] for b in group] for group in _group_blocks(result)])
    elif extension in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
        blocks, width, height = ocr_image(payload)
        return extract_from_image_blocks(payload, blocks, width, height)
    elif extension == ".txt":
        blocks = [{"text": text, "location": f"第 {idx + 1} 行"} for idx, text in enumerate(payload.decode("utf-8-sig").splitlines()) if text.strip()]
    else:
        raise ValueError("支持 XLSX、PDF、DOCX、TXT、JPG、PNG、WebP 等文件")
    inferred_style = infer_number_style([b.get("text", "") for b in blocks])
    return {"blocks": blocks, "candidates": field_candidates(blocks), "items": items_from_rows(lines), "width": width, "height": height, "inferred_doc_type": _detect_doc_type(blocks), "inferred_number_style": inferred_style}


# Standard Excel indexed color table fallback (subset of most common indices)
_INDEXED_COLORS = {
    0: "000000", 1: "FFFFFF", 2: "FF0000", 3: "00FF00", 4: "0000FF", 5: "FFFF00", 6: "FF00FF", 7: "00FFFF",
    8: "000000", 9: "FFFFFF", 10: "FF0000", 11: "00FF00", 12: "0000FF", 13: "FFFF00", 22: "C0C0C0", 23: "808080",
    64: "000000", 65: "FFFFFF",
}
_DEFAULT_THEME_COLORS = [
    "FFFFFF", "000000", "E7E6E6", "44546A", "4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47",
]


def _apply_tint(hex_rgb, tint):
    if not tint:
        return hex_rgb
    r, g, b = int(hex_rgb[0:2], 16), int(hex_rgb[2:4], 16), int(hex_rgb[4:6], 16)
    if tint < 0:
        factor = 1.0 + tint
        r, g, b = round(r * factor), round(g * factor), round(b * factor)
    else:
        r = round(r + (255 - r) * tint)
        g = round(g + (255 - g) * tint)
        b = round(b + (255 - b) * tint)
    return f"{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"


def _xlsx_color(value, default):
    if value is None:
        return default
    if value.type == "rgb" and value.rgb:
        rgb = str(value.rgb)
        if rgb == "00000000":
            return default
        return rgb[-6:].upper()
    if value.type == "indexed" and isinstance(value.indexed, int) and value.indexed in _INDEXED_COLORS:
        return _INDEXED_COLORS[value.indexed]
    if value.type == "theme" and isinstance(value.theme, int) and 0 <= value.theme < len(_DEFAULT_THEME_COLORS):
        return _apply_tint(_DEFAULT_THEME_COLORS[value.theme], float(getattr(value, "tint", 0.0) or 0.0))
    return default


def import_excel_template(filename, payload, doc_type, source_file_id=None):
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
        if merged.max_row > merged.min_row:
            vertical_rows.update(range(merged.min_row, merged.max_row + 1))
    rows, warnings, field_labels = [], [], {}
    detail_mapping = None
    last_detail_mapping = {}
    repeat_index = None
    saved_repeat_index = None
    header_index = None
    original_row_map = {}
    template_to_source_row = {}
    detail_source_rows = set()
    repeat_source_start = None
    repeat_source_count = 0

    def add_blank_detail():
        if detail_mapping is None or repeat_index is not None or header_index is None:
            return
        source = rows[header_index]
        cells = []
        for h in source["cells"]:
            style = {**BASE, **{k: v for k, v in h["style"].items() if k.startswith("border")}}
            value = cell(h["col"], span=h.get("span", 1), style=style)
            if h["col"] in detail_mapping:
                value["field"] = "item." + detail_mapping[h["col"]]
            cells.append(value)
        rows.append(row(cells, 32, True))

    for ri in range(1, max_row + 1):
        cells, pending = [], None
        header = {}
        for ci in range(1, max_col + 1):
            hv = match_item_header(ws.cell(ri, ci).value, include_extra=False)
            if hv:
                header[ci - 1] = hv
        is_header = "description" in header.values() and len(header) >= 2
        first_value = next((ws.cell(ri, ci).value for ci in range(1, max_col + 1) if ws.cell(ri, ci).value not in (None, "")), "")
        is_footer = is_summary_text(first_value) or bool(match_field_label(first_value, allow_short_party=False))
        if detail_mapping is not None and (is_header or is_footer):
            add_blank_detail()
            detail_mapping, repeat_index, header_index = None, None, None
        if is_header:
            for ci in range(1, max_col + 1):
                value = ws.cell(ri, ci).value
                if ci - 1 in header or not isinstance(value, str) or not value.strip():
                    continue
                extra_key = match_item_header(value, include_extra=True)
                key = extra_key or ("custom_" + re.sub(r"[^\w]+", "_", value.casefold()).strip("_")[:60])
                if key != "custom_":
                    header[ci - 1] = key
            detail_mapping = header
            last_detail_mapping = header
            header_index = len(rows)
            for col, key in header.items():
                field_labels["item." + key] = str(ws.cell(ri, col + 1).value)
        detail = {field: ws.cell(ri, col + 1).value for col, field in (detail_mapping or {}).items()}
        blank_row = all(ws.cell(ri, ci).value in (None, "") or ws.cell(ri, ci).data_type == "f" for ci in range(1, max_col + 1))
        repeat = bool(detail_mapping and not is_header and not is_footer and ri not in vertical_rows and (blank_row or any(detail.get(key) not in (None, "") for key in ("description", "sku", "quantity"))))
        is_total_row = is_summary_text(first_value) and not re.match(r"^(?:remarks?|notes?|备注)", str(first_value).strip(), re.I)
        total_keys = {"quantity": "total_quantity", "packages": "total_packages", "net_weight": "total_net_weight", "gross_weight": "total_gross_weight", "cbm": "total_cbm", "amount": "subtotal" if "subtotal" in normal(first_value) or "小计" in str(first_value) else "total_amount"}
        for ci in range(1, max_col + 1):
            if (ri, ci) in covered:
                continue
            obj = ws.cell(ri, ci)
            span, row_span = merges.get((ri, ci), (1, 1))
            style = {**BASE, "font": obj.font.name or "Arial", "size": obj.font.sz or 10, "bold": bool(obj.font.bold), "italic": bool(obj.font.italic), "color": _xlsx_color(obj.font.color, BASE["color"]), "align": obj.alignment.horizontal if obj.alignment.horizontal in {"left", "center", "right"} else "left", "valign": obj.alignment.vertical if obj.alignment.vertical in {"top", "center", "bottom"} else "center", "wrap": bool(obj.alignment.wrap_text)}
            if obj.fill.patternType == "solid":
                fill_hex = _xlsx_color(obj.fill.fgColor, None)
                if fill_hex:
                    style["fill"] = fill_hex
            for side_name in ("left", "right", "top", "bottom"):
                side = getattr(obj.border, side_name)
                if side is not None and side.style:
                    style["border_" + side_name] = _xlsx_color(side.color, "A4B2BD")
                    if side.style != "thin":
                        style["border_" + side_name + "_style"] = side.style
            value = obj.value
            original_formula = None
            if obj.data_type == "f":
                original_formula = str(value)
                warnings.append(f"{obj.coordinate} 的原公式需要在模板编辑器中映射为计算字段")
                value = ""
            item = cell(ci - 1, "" if value is None else str(value), span=span, row_span=row_span, style=style, number_format=obj.number_format if obj.number_format != "General" else None)
            if original_formula:
                item["original_formula"] = original_formula
            if repeat and ci - 1 in detail_mapping and row_span == 1:
                item["field"], item["text"] = "item." + detail_mapping[ci - 1], ""
                if item["field"] == "item.unit_price":
                    item["number_format"] = "0.00##########"
            elif is_total_row and last_detail_mapping.get(ci - 1) in total_keys and (obj.data_type == "f" or obj.value in (None, "") or isinstance(obj.value, (int, float))):
                item["field"], item["text"], pending = "total." + total_keys[last_detail_mapping[ci - 1]], "", None
            elif pending:
                has_later_value = any(ws.cell(ri, next_col).value not in (None, "") for next_col in range(ci + span, max_col + 1))
                if value not in (None, "") or not has_later_value:
                    item["field"], item["text"], pending = pending, "", None
            else:
                pending = match_field_label(value, allow_short_party=False)
                if is_summary_text(value) and doc_type in {"CI", "PI", "QT", "SC"} and "amount" not in last_detail_mapping.values():
                    pending = "total_amount"
                if not pending and not is_header and not repeat and isinstance(value, str) and value.rstrip().endswith((":", "：")) and ci + span <= max_col:
                    label = value.rstrip().rstrip(":：").strip()
                    candidate = "custom_" + re.sub(r"[^\w]+", "_", label.casefold()).strip("_")[:60]
                    if candidate != "custom_":
                        pending = candidate
                        field_labels[candidate] = label
                if pending and pending.startswith("total_"):
                    pending = "total." + pending
            cells.append(item)
        if repeat:
            detail_source_rows.add(ri - 1)
            if repeat_index is None:
                repeat_index = len(rows)
                saved_repeat_index = repeat_index
                repeat_source_start = ri
                repeat_source_count = 1
                template_to_source_row[repeat_index] = ri
                rows.append(row(cells, max(12, min(500, (ws.row_dimensions[ri].height or 18) / 0.75)), True))
                rows[-1]["min_repeat"] = 1
            else:
                rows[repeat_index]["min_repeat"] += 1
                repeat_source_count += 1
            original_row_map[ri - 1] = repeat_index
        else:
            original_row_map[ri - 1] = len(rows)
            template_to_source_row[len(rows)] = ri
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
    source_meta = {
        "sheet_name": ws.title,
        "max_row": max_row,
        "max_col": max_col,
        "template_row_count": len(rows),
        "template_col_count": len(columns),
        "repeat_template_index": saved_repeat_index,
        "repeat_source_start": repeat_source_start,
        "repeat_source_count": repeat_source_count,
        "template_to_source_row": {str(k): v for k, v in template_to_source_row.items()},
    }
    template = {
        "name": Path(filename).stem,
        "type": doc_type,
        "columns": columns,
        "rows": rows,
        "page": {"paper": "A3" if str(ws.page_setup.paperSize) == "8" else "A4", "orientation": ws.page_setup.orientation or "portrait", "margin": min(1.5, max(0.1, ws.page_margins.left or 0.35))},
        "images": assets,
        "warnings": warnings,
        "field_labels": field_labels,
        "source_xlsx_meta": source_meta,
    }
    if source_file_id:
        template["source_xlsx_file_id"] = source_file_id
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
        labels = {col: match_item_header(text, include_extra=True) for col, text in by_col.items() if match_item_header(text, include_extra=True)}
        is_header = "description" in labels.values() and len(labels) >= 2
        if is_header:
            detail_map = labels
            repeat_added = False
        if any(is_summary_text(text) for text in by_col.values()):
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
                pending = match_field_label(text, allow_short_party=False)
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
