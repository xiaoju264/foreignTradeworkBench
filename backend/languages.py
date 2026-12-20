"""Stable field identifiers and editable document-language labels."""

LANGUAGES = {"en": "English", "zh": "简体中文", "en-zh": "中英双语", "es": "Español", "ru": "Русский", "fr": "Français", "ar": "العربية"}
DOC_TYPES = ("QT", "PI", "SC", "CI", "PL", "CUSTOM")

# English is the label key. The other columns follow zh, es, ru, fr, ar.
_ROWS = [
    ("QUOTATION", "报价单", "COTIZACIÓN", "КОММЕРЧЕСКОЕ ПРЕДЛОЖЕНИЕ", "DEVIS", "عرض أسعار"),
    ("PROFORMA INVOICE", "形式发票", "FACTURA PROFORMA", "ПРОФОРМА-ИНВОЙС", "FACTURE PRO FORMA", "فاتورة أولية"),
    ("SALES CONTRACT", "销售合同", "CONTRATO DE VENTA", "ДОГОВОР КУПЛИ-ПРОДАЖИ", "CONTRAT DE VENTE", "عقد بيع"),
    ("COMMERCIAL INVOICE", "商业发票", "FACTURA COMERCIAL", "КОММЕРЧЕСКИЙ ИНВОЙС", "FACTURE COMMERCIALE", "فاتورة تجارية"),
    ("PACKING LIST", "装箱单", "LISTA DE EMPAQUE", "УПАКОВОЧНЫЙ ЛИСТ", "LISTE DE COLISAGE", "قائمة التعبئة"),
    ("Invoice No.", "发票编号", "N.º de factura", "№ инвойса", "N° de facture", "رقم الفاتورة"),
    ("Quotation No.", "报价单号", "N.º de cotización", "№ предложения", "N° de devis", "رقم العرض"),
    ("Contract No.", "合同编号", "N.º de contrato", "№ договора", "N° de contrat", "رقم العقد"),
    ("Packing List No.", "装箱单号", "N.º de lista", "№ упаковочного листа", "N° de colisage", "رقم قائمة التعبئة"),
    ("Date", "日期", "Fecha", "Дата", "Date", "التاريخ"),
    ("P.O. No.", "订单编号", "N.º de pedido", "№ заказа", "N° de commande", "رقم الطلب"),
    ("Reference No.", "参考号", "Referencia", "Ссылка", "Référence", "الرقم المرجعي"),
    ("Currency", "币种", "Moneda", "Валюта", "Devise", "العملة"),
    ("Seller", "卖方", "Vendedor", "Продавец", "Vendeur", "البائع"),
    ("Shipper", "发货人", "Expedidor", "Грузоотправитель", "Expéditeur", "المرسل"),
    ("Buyer", "买方", "Comprador", "Покупатель", "Acheteur", "المشتري"),
    ("Address", "地址", "Dirección", "Адрес", "Adresse", "العنوان"),
    ("Contact", "联系人", "Contacto", "Контакт", "Contact", "جهة الاتصال"),
    ("Tel", "电话", "Teléfono", "Телефон", "Téléphone", "الهاتف"),
    ("E-mail", "邮箱", "Correo electrónico", "Эл. почта", "E-mail", "البريد الإلكتروني"),
    ("Web", "网址", "Sitio web", "Сайт", "Site web", "الموقع الإلكتروني"),
    ("Consignee", "收货人", "Consignatario", "Грузополучатель", "Destinataire", "المرسل إليه"),
    ("Notify Party", "通知方", "Parte a notificar", "Уведомляемая сторона", "Partie à notifier", "جهة الإخطار"),
    ("Incoterm", "贸易术语", "Incoterm", "Инкотермс", "Incoterm", "شروط التجارة"),
    ("Named Place", "指定地点", "Lugar convenido", "Согласованное место", "Lieu convenu", "المكان المتفق عليه"),
    ("Payment", "付款方式", "Pago", "Оплата", "Paiement", "الدفع"),
    ("Transport", "运输方式", "Transporte", "Транспорт", "Transport", "النقل"),
    ("From", "装运港", "Puerto de carga", "Порт погрузки", "Port de chargement", "ميناء التحميل"),
    ("To", "卸货港", "Puerto de descarga", "Порт выгрузки", "Port de déchargement", "ميناء التفريغ"),
    ("Shipping Marks", "唛头", "Marcas de envío", "Маркировка", "Marques d'expédition", "علامات الشحن"),
    ("Vessel", "船名", "Buque", "Судно", "Navire", "السفينة"),
    ("Voyage", "航次", "Viaje", "Рейс", "Voyage", "الرحلة"),
    ("B/L No.", "提单号", "N.º de conocimiento", "№ коносамента", "N° de connaissement", "رقم بوليصة الشحن"),
    ("Booking No.", "订舱号", "N.º de reserva", "№ бронирования", "N° de réservation", "رقم الحجز"),
    ("Container No.", "集装箱号", "N.º de contenedor", "№ контейнера", "N° de conteneur", "رقم الحاوية"),
    ("Seal No.", "封条号", "N.º de precinto", "№ пломбы", "N° de scellé", "رقم الختم"),
    ("ETD", "预计开船日期", "Salida estimada", "Ожидаемое отправление", "Départ estimé", "المغادرة المتوقعة"),
    ("ETA", "预计到港日期", "Llegada estimada", "Ожидаемое прибытие", "Arrivée estimée", "الوصول المتوقع"),
    ("Final Destination", "最终目的地", "Destino final", "Конечный пункт", "Destination finale", "الوجهة النهائية"),
    ("Item No.", "货号", "Artículo", "Артикул", "Référence", "رقم الصنف"),
    ("No.", "序号", "N.º", "№", "N°", "الرقم"),
    ("Photo", "图片", "Foto", "Фото", "Photo", "الصورة"),
    ("Description of Goods", "商品描述", "Descripción de mercancías", "Описание товаров", "Description des marchandises", "وصف البضائع"),
    ("Specification", "规格型号", "Especificación", "Спецификация", "Spécification", "المواصفات"),
    ("Carton No.", "箱号", "N.º de caja", "№ коробки", "N° de carton", "رقم الكرتون"),
    ("Packing", "包装方式", "Embalaje", "Упаковка", "Emballage", "التعبئة"),
    ("Qty per Carton", "每箱数量", "Cant. por caja", "Кол-во в коробке", "Qté par carton", "عدد القطع بالكرتون"),
    ("Carton Size", "外箱尺寸", "Tamaño de caja", "Размер коробки", "Dimensions du carton", "أبعاد الكرتون"),
    ("HS Code", "海关编码", "Código SA", "Код ТН ВЭД", "Code SH", "رمز النظام المنسق"),
    ("Qty", "数量", "Cant.", "Кол-во", "Qté", "الكمية"),
    ("MOQ", "最小起订量", "Pedido mínimo", "Мин. заказ", "Qté minimale", "الحد الأدنى للطلب"),
    ("Price Tiers", "阶梯报价", "Tramos de precio", "Ценовые уровни", "Paliers de prix", "شرائح السعر"),
    ("Unit", "单位", "Unidad", "Ед.", "Unité", "الوحدة"),
    ("Unit Price", "单价", "Precio unitario", "Цена за ед.", "Prix unitaire", "سعر الوحدة"),
    ("Amount", "金额", "Importe", "Сумма", "Montant", "المبلغ"),
    ("Origin", "原产国", "Origen", "Происхождение", "Origine", "المنشأ"),
    ("Packages", "件数", "Bultos", "Места", "Colis", "عدد الطرود"),
    ("N.W. (kg)", "净重 (kg)", "Peso neto (kg)", "Нетто (кг)", "Poids net (kg)", "الوزن الصافي (كغ)"),
    ("G.W. (kg)", "毛重 (kg)", "Peso bruto (kg)", "Брутто (кг)", "Poids brut (kg)", "الوزن الإجمالي (كغ)"),
    ("CBM", "体积 (m³)", "Volumen (m³)", "Объём (м³)", "Volume (m³)", "الحجم (م³)"),
    ("Total Packages", "总件数", "Total de bultos", "Всего мест", "Total colis", "إجمالي الطرود"),
    ("Total Net Weight", "总净重", "Peso neto total", "Вес нетто всего", "Poids net total", "إجمالي الوزن الصافي"),
    ("Total Gross Weight", "总毛重", "Peso bruto total", "Вес брутто всего", "Poids brut total", "إجمالي الوزن الإجمالي"),
    ("Total Measurement", "总体积", "Volumen total", "Общий объём", "Volume total", "إجمالي الحجم"),
    ("Freight", "运费", "Flete", "Фрахт", "Fret", "أجرة الشحن"),
    ("Insurance", "保险费", "Seguro", "Страхование", "Assurance", "التأمين"),
    ("Discount", "折扣", "Descuento", "Скидка", "Remise", "الخصم"),
    ("TOTAL", "合计", "TOTAL", "ИТОГО", "TOTAL", "الإجمالي"),
    ("Remarks", "备注", "Observaciones", "Примечания", "Remarques", "ملاحظات"),
    ("Validity", "报价有效期", "Validez", "Срок действия", "Validité", "صلاحية العرض"),
    ("Lead Time", "交货周期", "Plazo de entrega", "Срок поставки", "Délai de livraison", "مدة التسليم"),
    ("Delivery", "交货条件", "Entrega", "Поставка", "Livraison", "التسليم"),
    ("Inspection / Claims", "检验及索赔", "Inspección / reclamaciones", "Приёмка / претензии", "Inspection / réclamations", "الفحص والمطالبات"),
    ("Contract Terms", "合同条款", "Condiciones del contrato", "Условия договора", "Conditions contractuelles", "شروط العقد"),
    ("Authorized Signature", "授权签字", "Firma autorizada", "Подпись", "Signature autorisée", "التوقيع المعتمد"),
    ("Seller Signature", "卖方签章", "Firma del vendedor", "Подпись продавца", "Signature du vendeur", "توقيع البائع"),
    ("Buyer Signature", "买方签章", "Firma del comprador", "Подпись покупателя", "Signature de l'acheteur", "توقيع المشتري"),
]
LABELS = {key: dict(zip(("zh", "es", "ru", "fr", "ar"), values)) for key, *values in _ROWS}
_LABEL_KEYS = {key.casefold(): key for key in LABELS}
for key, translations in LABELS.items():
    for translated in translations.values():
        _LABEL_KEYS.setdefault(translated.casefold(), key)


def translate(text, language, overrides=None):
    text = str(text or "")
    if not text:
        return text
    if overrides and language in overrides:
        return overrides[language]
    clean = text.strip()
    trailing = text[len(text.rstrip()):]
    suffix = ""
    if clean.endswith((":", "：")):
        clean = clean[:-1].strip()
        suffix = ": " if language != "zh" else "："
    canonical = _LABEL_KEYS.get(clean.casefold())
    if not canonical and " / " in clean:
        canonical = _LABEL_KEYS.get(clean.split(" / ", 1)[0].casefold())
    values = LABELS.get(canonical)
    if not values:
        return text
    if language == "en":
        return canonical + (suffix or trailing)
    if language == "en-zh":
        return f"{canonical}\n{values['zh']}{suffix or trailing}"
    return values.get(language, text) + (suffix or trailing)


def localized_value(data, key, language):
    translations = data.get("translations", {}).get(key, {})
    if language == "en-zh":
        en = translations.get("en", data.get(key, ""))
        zh = translations.get("zh", "")
        return f"{en}\n{zh}" if en and zh and en != zh else en or zh
    return translations.get(language, data.get(key, ""))
