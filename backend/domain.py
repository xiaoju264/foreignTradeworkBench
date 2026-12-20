from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

ZERO = Decimal("0")
CENT = Decimal("0.01")

FIELDS = [
    ("invoice_no", "发票编号", "Invoice No."), ("date", "单证日期", "Date"),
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


def decimal_value(value):
    if value is None or value == "":
        return ZERO
    try:
        result = Decimal(str(value).strip().replace(",", ""))
        if not result.is_finite():
            raise ValueError("数字必须是有限值")
        return result
    except (InvalidOperation, ValueError):
        raise ValueError(f"无效数字：{value}") from None


def money(value):
    return decimal_value(value).quantize(CENT, rounding=ROUND_HALF_UP)


def line_amount(item):
    return money(decimal_value(item.get("quantity")) * decimal_value(item.get("unit_price")))


def totals(case):
    items = case.get("items", [])
    fields = case.get("fields", {})
    subtotal = sum((line_amount(item) for item in items), ZERO)
    return {
        "total_quantity": sum((decimal_value(i.get("quantity")) for i in items), ZERO),
        "total_packages": sum((decimal_value(i.get("packages")) for i in items), ZERO),
        "total_net_weight": sum((decimal_value(i.get("net_weight")) for i in items), ZERO),
        "total_gross_weight": sum((decimal_value(i.get("gross_weight")) for i in items), ZERO),
        "total_cbm": sum((decimal_value(i.get("cbm")) for i in items), ZERO),
        "subtotal": subtotal,
        "total_amount": money(subtotal + decimal_value(fields.get("freight")) + decimal_value(fields.get("insurance")) - decimal_value(fields.get("discount"))),
    }


def empty_case():
    return {"name": "新建单证", "fields": {"currency": "USD", "incoterm": "FOB", "payment_terms": "T/T"}, "items": [{"sku": "", "description": "", "quantity": "", "unit": "PCS", "unit_price": ""}], "external_documents": []}
