from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

ZERO = Decimal("0")
CENT = Decimal("0.01")

FIELDS = [
    ("invoice_no", "发票编号", "Invoice No."), ("date", "单证日期", "Date"),
    ("pi_no", "形式发票号", "Proforma Invoice No."), ("ci_no", "商业发票号", "Commercial Invoice No."),
    ("quote_no", "报价编号", "Quotation No."), ("contract_no", "合同编号", "Contract No."),
    ("packing_list_no", "装箱单号", "Packing List No."), ("reference_no", "参考号", "Reference No."),
    ("po_no", "客户订单号", "P.O. No."), ("currency", "币种", "Currency"),
    ("seller_name", "出口商名称", "Seller"), ("seller_address", "出口商地址", "Seller Address"),
    ("seller_display_name", "出口商简称（可选）", "Seller Display Name"),
    ("seller_name_cn", "出口商中文名称", "Seller Name (Chinese)"),
    ("seller_contact", "出口商联系人", "Seller Contact"), ("seller_phone", "出口商电话", "Seller Tel"),
    ("seller_email", "出口商邮箱", "Seller E-mail"), ("seller_website", "出口商网址", "Seller Website"),
    ("buyer_name", "客户名称", "Buyer"), ("buyer_address", "客户地址", "Buyer Address"),
    ("buyer_contact", "客户联系人", "Buyer Contact"), ("buyer_phone", "客户电话", "Buyer Tel"),
    ("buyer_email", "客户邮箱", "Buyer E-mail"), ("buyer_website", "客户网址", "Buyer Website"),
    ("consignee", "收货人", "Consignee"), ("notify", "通知方", "Notify Party"),
    ("consignee_address", "收货人地址", "Consignee Address"), ("consignee_contact", "收货人联系人", "Consignee Contact"),
    ("consignee_phone", "收货人电话", "Consignee Tel"), ("consignee_email", "收货人邮箱", "Consignee E-mail"),
    ("notify_address", "通知方地址", "Notify Address"), ("notify_contact", "通知方联系人", "Notify Contact"),
    ("notify_phone", "通知方电话", "Notify Tel"), ("notify_email", "通知方邮箱", "Notify E-mail"),
    ("incoterm", "贸易术语", "Incoterm"), ("incoterm_place", "指定地点", "Named Place"),
    ("payment_terms", "付款方式", "Payment Terms"), ("port_of_loading", "装运港", "Port of Loading"),
    ("port_of_discharge", "目的港", "Port of Discharge"), ("transport", "运输方式", "Transport"),
    ("shipping_marks", "唛头", "Shipping Marks"), ("package_type", "包装方式", "Package Type"),
    ("vessel", "船名", "Vessel"), ("voyage", "航次", "Voyage"),
    ("bl_no", "提单号", "B/L No."), ("booking_no", "订舱号", "Booking No."),
    ("container_no", "集装箱号", "Container No."), ("seal_no", "封条号", "Seal No."),
    ("etd", "预计开船日期", "ETD"), ("eta", "预计到港日期", "ETA"),
    ("destination", "最终目的地", "Final Destination"),
    ("freight", "运费", "Freight"), ("insurance", "保险费", "Insurance"), ("discount", "折扣", "Discount"),
    ("notes", "备注", "Remarks"), ("validity", "报价有效期", "Validity"),
    ("lead_time", "交货周期", "Lead Time"), ("delivery_terms", "交货条件", "Delivery"),
    ("inspection_terms", "检验及索赔", "Inspection / Claims"), ("contract_terms", "合同条款", "Contract Terms"),
    ("beneficiary_name","收款人名称","Beneficiary"), ("bank_name","收款银行","Beneficiary Bank"),
    ("bank_account","银行账号","Account No."), ("swift_code","SWIFT 编码","SWIFT/BIC"),
    ("bank_address","银行地址","Bank Address"),
    ("seller_tax_id","出口商税号","Seller Tax ID"), ("buyer_tax_id","买方税号","Buyer Tax ID"),
    ("consignee_tax_id","收货方税号","Consignee Tax ID"), ("importer_name","进口申报人","Importer of Record"),
    ("importer_address","进口申报人地址","Importer Address"), ("importer_tax_id","进口申报人税号","Importer Tax ID"),
    ("shipment_date","实际出运日期","Shipment Date"), ("incoterm_version","贸易术语版本","Incoterms Version"),
    ("quality_terms","质量及规格要求","Quality Requirements"), ("packing_terms","包装条款","Packing Terms"),
    ("documents_terms","应提供单据","Documents Required"), ("breach_terms","违约责任及补救","Breach / Remedies"),
    ("force_majeure_terms","不可抗力","Force Majeure"), ("governing_law","适用法律","Governing Law"),
    ("dispute_terms","争议解决","Dispute Resolution"), ("declaration_text","声明内容","Declaration"),
]
ITEM_FIELDS = [
    ("sku", "货号", "Item No."), ("description", "商品描述", "Description of Goods"),
    ("specification", "规格型号", "Specification"), ("hs_code", "海关编码", "HS Code"),
    ("origin", "原产国", "Origin"), ("quantity", "数量", "Qty"), ("unit", "单位", "Unit"),
    ("unit_price", "单价", "Unit Price"), ("packages", "件数/箱数", "Packages"),
    ("net_weight", "净重 (kg)", "N.W. (kg)"), ("gross_weight", "毛重 (kg)", "G.W. (kg)"),
    ("cbm", "体积 (m³)", "CBM"), ("carton_no", "箱号", "Carton No."),
    ("packing", "包装方式", "Packing"), ("qty_per_carton", "每箱数量", "Qty per Carton"),
    ("carton_size", "外箱尺寸", "Carton Size"), ("moq", "最小起订量", "MOQ"),
    ("price_tiers", "阶梯报价", "Price Tiers"),
]
NUMERIC_ITEM_FIELDS = {"quantity", "unit_price", "packages", "net_weight", "gross_weight", "cbm", "qty_per_carton", "moq"}
TOTAL_FIELDS = {"total_quantity", "total_packages", "total_net_weight", "total_gross_weight", "total_cbm", "subtotal", "total_amount", "unit"}
NUMBER_FIELDS = {"QT":"quote_no","PI":"pi_no","SC":"contract_no","CI":"ci_no","PL":"packing_list_no","CUSTOM":"invoice_no"}
NUMBER_STYLES = {"auto","dot","comma"}
CONTRACT_FIELDS = {"payment_terms","delivery_terms","inspection_terms","contract_terms","quality_terms","packing_terms",
                   "documents_terms","breach_terms","force_majeure_terms","governing_law","dispute_terms"}
LOCALIZED_FIELDS = CONTRACT_FIELDS | {"notes","validity","lead_time","declaration_text"}
BANK_FIELDS = {"beneficiary_name","bank_name","bank_account","swift_code","bank_address"}


def decimal_value(value, style="auto"):
    """Parse conventional decimal and thousands separators without silently guessing ambiguous commas."""
    if value is None or value == "":
        return ZERO
    try:
        if style not in NUMBER_STYLES:
            raise ValueError("未知数字格式")
        raw = str(value).strip().replace("−","-").replace("，",",").replace("．",".")
        if not isinstance(value,(int,float,Decimal)):
            # Spaces can serve as thousands separators, never as an arbitrary digit join.
            if re.search(r"\s",raw):
                if not re.fullmatch(r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?",raw):
                    raise ValueError("数字空格分组不正确")
                raw=re.sub(r"\s","",raw)
            if not re.fullmatch(r"[+-]?(?:\d+(?:[.,]\d+)*|[.,]\d+)",raw):
                raise ValueError("数字格式错误")
            if style == "auto":
                if "," in raw and "." in raw:
                    decimal_sep = "," if raw.rfind(",")>raw.rfind(".") else "."
                elif "," in raw:
                    parts=raw.lstrip("+-").split(",")
                    if len(parts)==2 and len(parts[1])==3 and 1<=len(parts[0])<=3 and parts[0]!="0":
                        raise ValueError("逗号数字含义不明确，请选择小数点或小数逗号格式")
                    decimal_sep = "." if len(parts)>2 else ","
                else:
                    decimal_sep = "."
            else:
                decimal_sep = "." if style=="dot" else ","
            group_sep = "," if decimal_sep=="." else "."
            sign = raw[0] if raw[0] in "+-" else ""
            unsigned=raw.lstrip("+-")
            if unsigned.count(decimal_sep)>1:
                raise ValueError("小数分隔符重复")
            integer, separator, fraction=unsigned.partition(decimal_sep)
            if group_sep in fraction:
                raise ValueError("小数部分含千位分隔符")
            if group_sep in integer:
                groups=integer.split(group_sep)
                if not 1<=len(groups[0])<=3 or any(len(part)!=3 for part in groups[1:]):
                    raise ValueError("千位分组不正确")
                integer="".join(groups)
            raw=sign+(integer or "0")+("."+fraction if separator else "")
        result = Decimal(raw)
        if not result.is_finite():
            raise ValueError("数字必须是有限值")
        if abs(result)>Decimal("999999999999999") or result.as_tuple().exponent < -12:
            raise ValueError("数字超出支持的精度或范围")
        return result
    except (InvalidOperation, ValueError) as exc:
        reason=str(exc) if isinstance(exc,ValueError) else "格式错误"
        raise ValueError(f"无效数字：{value}（{reason}）") from None


def currency_precision(currency=None):
    code=str(currency or "").upper()
    if code in {"JPY","KRW","VND","CLP","PYG","XAF","XOF","XPF","UGX","RWF","BIF","DJF","GNF","KMF","VUV"}:
        return 0
    return 3 if code in {"BHD","IQD","JOD","KWD","LYD","OMR","TND"} else 2


def money(value, currency=None, style="auto"):
    try:
        parsed=value if isinstance(value,Decimal) else decimal_value(value,style)
        if not parsed.is_finite() or abs(parsed)>Decimal("999999999999999"):
            raise ValueError("金额超出有效范围")
        return parsed.quantize(Decimal(1).scaleb(-currency_precision(currency)), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValueError("金额超出有效范围") from None


def line_amount(item, currency=None, style="auto"):
    return money(decimal_value(item.get("quantity"),style) * decimal_value(item.get("unit_price"),style),currency)


def quantity_groups(case):
    groups={}
    for item in case.get("items",[]):
        if item.get("quantity") in (None,""):
            continue
        unit=str(item.get("unit") or "").strip().upper() or "?"
        groups[unit]=groups.get(unit,ZERO)+decimal_value(item["quantity"],case.get("number_style","auto"))
    return groups


def document_number(case, doc_type):
    fields=case.get("fields",{})
    key=NUMBER_FIELDS.get(doc_type,"invoice_no")
    if key in fields:
        return fields[key] or ""
    return fields.get("invoice_no","") if doc_type in {"PI","CI","PL"} else ""


def document_date(case,doc_type):
    return case.get("document_settings",{}).get(doc_type,{}).get("date",case.get("fields",{}).get("date",""))


def totals(case):
    items = case.get("items", [])
    fields = case.get("fields", {})
    style=case.get("number_style","auto")
    currency=fields.get("currency")
    groups=quantity_groups(case)
    subtotal = sum((line_amount(item,currency,style) for item in items if item.get("quantity") not in (None,"") and item.get("unit_price") not in (None,"")), ZERO)
    def sum_if_complete(key):
        if not items or any(item.get(key) in (None,"") for item in items):
            return None
        return sum((decimal_value(item[key],style) for item in items),ZERO)
    complete_amount=bool(items) and all(i.get("quantity") not in (None,"") and i.get("unit_price") not in (None,"") for i in items)
    return {
        "total_quantity": next(iter(groups.values())) if len(groups)==1 and "?" not in groups and all(i.get("quantity") not in (None,"") for i in items) else None,
        "total_packages": sum_if_complete("packages"),
        "total_net_weight": sum_if_complete("net_weight"),
        "total_gross_weight": sum_if_complete("gross_weight"),
        "total_cbm": sum_if_complete("cbm"),
        "subtotal": money(subtotal,currency) if complete_amount else None,
        "total_amount": money(subtotal + decimal_value(fields.get("freight"),style) + decimal_value(fields.get("insurance"),style) - decimal_value(fields.get("discount"),style),currency) if complete_amount else None,
    }


def empty_case():
    return {"name": "新建单证", "fields": {"currency": "USD", "incoterm": "FOB", "payment_terms": "T/T","pi_no":"","ci_no":"","quote_no":"","contract_no":"","packing_list_no":""}, "items": [{"sku": "", "description": "", "quantity": "", "unit": "PCS", "unit_price": ""}], "external_documents": [],"number_style":"auto","document_settings":{}}
