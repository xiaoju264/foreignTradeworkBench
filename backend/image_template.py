"""Reconstruct blank form geometry while retaining the uploaded printable artwork."""

import base64
import io
import re
from statistics import median

from PIL import Image, ImageOps

from .intake import FIELD_MAP, ITEM_MAP, normal, template_from_layout
from .templates import cell, row, validate_template


SPECIAL_FIELDS = {
    'plno': ('packing_list_no', '装箱单号'), 'packinglistno': ('packing_list_no', '装箱单号'),
    'refno': ('reference_no', '参考号'), 'tradeterm': ('incoterm', '贸易术语'),
    'totalmeasurement': ('total.total_cbm', '总体积'), 'shipper': ('seller_name', '发货人'),
    'consignee': ('consignee', '收货人'), 'notify party': ('notify', '通知方'),
}
ITEM_HEADERS = {
    'no': ('row_number', '序号'), '序号': ('row_number', '序号'),
    'descriptionofgoods': ('description', '商品名称及描述'), '产品名称及描述': ('description', '商品名称及描述'),
    'specification': ('specification', '规格型号'), '规格型号': ('specification', '规格型号'),
    'cartonno': ('carton_no', '箱号'), '箱号': ('carton_no', '箱号'),
    'packing': ('packing', '包装方式'), '包装方式': ('packing', '包装方式'),
    'qtypercarton': ('qty_per_carton', '每箱数量'), 'qtyper': ('qty_per_carton', '每箱数量'), '每箱数量': ('qty_per_carton', '每箱数量'),
    'totalqty': ('quantity', '总数量'), '总数量': ('quantity', '总数量'),
    'nw': ('net_weight', '净重 kg'), 'gw': ('gross_weight', '毛重 kg'),
    'cartonsize': ('carton_size', '外箱尺寸'), '外箱尺寸': ('carton_size', '外箱尺寸'),
    'measurement': ('cbm', '体积 m³'), 'cbm': ('cbm', '体积 m³'),
}


def _head(text):
    text = re.split(r'[/／：:]', text, maxsplit=1)[0] if not re.match(r'^P/L\s', text, re.I) else text.replace('P/L', 'PL').split('/')[0]
    return normal(text)


def _header(text):
    key = _head(text)
    if key in ITEM_HEADERS:
        return ITEM_HEADERS[key]
    if key in ITEM_MAP:
        return ITEM_MAP[key], text
    return None


def _clusters(values, gap=4):
    groups = []
    for value in sorted(set(int(v) for v in values)):
        if groups and value - groups[-1][-1] <= gap:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [round(median(g)) for g in groups]


def _lines(image):
    import cv2
    import numpy as np
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    width, height = image.size
    dark = cv2.threshold(gray, 125, 255, cv2.THRESH_BINARY_INV)[1]
    vertical = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, height // 31))))
    dark = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)[1]
    horizontal = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(25, width // 20), 1)))
    contour = lambda bitmap: [cv2.boundingRect(c) for c in cv2.findContours(bitmap, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]]
    vrules = contour(vertical)
    # A dark header can connect all vertical contours at the top. Recover the
    # individual long rules using the vertical pixel projection as well.
    if sum(h >= height*.17 and w <= width*.055 for _,_,w,h in vrules) < 4:
        columns = _clusters(np.flatnonzero((vertical > 0).sum(axis=0) >= height*.17), max(2,width//200))
        for x in columns:
            ys = np.flatnonzero(vertical[:,x] > 0)
            if len(ys):
                vrules.append((x,int(ys[0]),1,int(ys[-1]-ys[0]+1)))
    return horizontal, vertical, contour(horizontal), vrules


def _find_table(image, blocks, horizontal, vertical):
    width, height = image.size
    long = [v for v in vertical if v[3] >= height * .17 and v[2] <= width * .055]
    if len(long) < 4:
        return None
    # Select the dense set of column rules that overlap at a common y-coordinate.
    midpoint = max((v[1] + v[3] // 2 for v in long), key=lambda y: sum(v[1] <= y <= v[1] + v[3] for v in long))
    long = [v for v in long if v[1] <= midpoint <= v[1] + v[3]]
    xs = _clusters([x + w // 2 for x, y, w, h in long], max(4, width // 120))
    if len(xs) < 4 or xs[-1] - xs[0] < width * .50:
        return None
    y0, y1 = min(v[1] for v in long), max(v[1] + v[3] for v in long)
    # Find the bilingual detail headers using their positions, instead of mistaking blank rows for absent rows.
    known = [b for b in blocks if _header(b['text']) and y0 - height * .11 <= b['box'][1] <= y0 + height * .10 and xs[0] <= (b['box'][0] + b['box'][2]) / 2 <= xs[-1]]
    if len(known) < 3:
        return None
    header_center = median((b['box'][1] + b['box'][3]) / 2 for b in known)
    candidates = [i for i in range(max(0, int(header_center)), min(height, y1 + 4)) if (horizontal[i, xs[0]:xs[-1]] > 0).sum() >= (xs[-1] - xs[0]) * .35]
    ys = _clusters(candidates, max(4, height // 260))
    if len(ys) < 3:
        return None
    # The first strong rule underneath the header is the start of the item rows.
    start = next((y for y in ys if y >= header_center + max(8, height * .012)), ys[0])
    near_header_bottom = [b['box'][3] for b in known if abs(b['box'][3]-start) <= height*.018]
    if near_header_bottom:
        start = max(start, max(near_header_bottom))
    end = ys[-1]
    for b in blocks:
        text = _head(b['text'])
        center = (b['box'][1] + b['box'][3]) / 2
        if text in ('total', 'subtotal', '合计', '总计') and start < center < end and b['box'][0] < xs[0] + (xs[-1] - xs[0]) * .6:
            end = max(y for y in ys if y < center)
            break
    rules = sorted({start, end, *[y for y in ys if start < y <= end]})
    if end - start < height * .07 or len(rules) < 2:
        return None
    row_count = len(rules) - 1
    return xs, start, end, row_count, known


def _color(image, rect):
    crop = image.crop(tuple(int(v) for v in rect)).resize((12,12))
    pixels = list(crop.get_flattened_data() if hasattr(crop,'get_flattened_data') else crop.getdata())
    pixel = tuple(round(median(p[i] for p in pixels)) for i in range(3))
    return ''.join(f'{n:02X}' for n in pixel[:3])


def _bind_labels(blocks, width, height, hlines, vlines, table_top, table_bottom):
    labels = []
    party_headers = [b for b in blocks if _head(b['text']) in {'shipper', 'consignee', 'seller', 'buyer'}]
    for block in blocks:
        x1, y1, x2, y2 = block['box']
        if table_top - height * .05 <= y1 < table_bottom:
            continue
        key = _head(block['text'])
        value = SPECIAL_FIELDS.get(key)
        if not value and key in FIELD_MAP:
            field = FIELD_MAP[key]
            value = (('total.' if field.startswith('total_') else '') + field, block['text'].strip('：: '))
        elif key in {'add', 'address', 'appd', 'tel', 'telephone', 'email', 'e-mail', 'web', 'contact'}:
            preceding = [b for b in party_headers if b['box'][1] < y1 and abs(b['box'][0] - x1) < width * .22 and y1 - b['box'][1] < height * .17]
            party = _head(max(preceding,key=lambda b:b['box'][1])['text']) if preceding else 'seller'
            role = 'consignee' if party == 'consignee' else 'buyer' if party == 'buyer' else 'seller'
            suffix = 'address' if key in {'add','address','appd'} else 'phone' if key in {'tel','telephone'} else 'email' if key in {'email','e-mail'} else 'contact' if key == 'contact' else 'website'
            title = {'seller':'发货人/公司','buyer':'客户','consignee':'收货人'}[role] + {'address':'地址','phone':'电话','email':'邮箱','contact':'联系人','website':'网址'}[suffix]
            value = (role + '_' + suffix, title)
        if not value:
            # Generic labelled blanks: preserve the label and expose a newly named field.
            if not re.search(r'[:：]\s*$', block['text']) or y1 > table_bottom:
                continue
            description = re.sub(r'[:：]+$', '', block['text']).strip()
            value = ('custom_' + re.sub(r'[^\w]+', '_', description.casefold()).strip('_')[:60], description)
        center = (y1 + y2) / 2
        right = min([x for x,y,w,h in vlines if x > x2 + 12 and y-4 <= center <= y+h+4] or [width - width*.025])
        # Bilingual labels in neighbouring columns must keep their respective value regions.
        following = [b['box'][0] for b in blocks if b['box'][0] > x2 + 12 and abs((b['box'][1]+b['box'][3])/2-center) < max(10,(y2-y1)*.45)]
        if following:
            right = min(right, min(following)-5)
        underline = [v for v in hlines if v[0]+v[2] > x2+width*.10 and v[0] < right and abs(v[1]-(y2-3)) < max(16,height*.01) and v[3] < 8]
        start = x2 + max(5, width*.005)
        if underline:
            line = min(underline,key=lambda v:abs(v[1]-y2))
            start = max(start,line[0]+3)
            right = min(right,line[0]+line[2]-2)
            y2 = min(y2,line[1]-2)
            y1 = y2-max(22,block['box'][3]-block['box'][1]-2)
        right -= max(4,width*.004)
        if right-start >= width*.035 and y2-y1 >= 10:
            # All value regions are editable; the original labels remain in artwork.
            labels.append((value[0],value[1],(round(start),max(0,round(y1)),round(right),min(height,round(y2)))))
    return labels


def _png(image):
    out = io.BytesIO()
    image.save(out, format='PNG', optimize=True)
    return base64.b64encode(out.getvalue()).decode()


def deskew_template_image(payload):
    """Correct small camera rotation using the dominant horizontal table rules."""
    import cv2
    import numpy as np
    with Image.open(io.BytesIO(payload)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    # Strip dark smartphone screenshot letterbox bars (e.g. WeChat image viewer black top/bottom)
    arr_raw = np.asarray(image)
    row_luma = arr_raw.mean(axis=(1, 2))
    non_dark_y = np.flatnonzero(row_luma > 42)
    if len(non_dark_y) >= image.height * 0.25:
        top_bar, bot_bar = int(non_dark_y[0]), int(non_dark_y[-1]) + 1
        if top_bar > image.height * 0.06 or (image.height - bot_bar) > image.height * 0.06:
            col_luma = arr_raw[top_bar:bot_bar].mean(axis=(0, 2))
            non_dark_x = np.flatnonzero(col_luma > 42)
            left_bar = int(non_dark_x[0]) if len(non_dark_x) else 0
            right_bar = int(non_dark_x[-1]) + 1 if len(non_dark_x) else image.width
            if right_bar - left_bar >= image.width * 0.45 and bot_bar - top_bar >= image.height * 0.25:
                image = image.crop((left_bar, top_bar, right_bar, bot_bar))
    sample = image.copy()
    sample.thumbnail((1400, 1400))
    gray = cv2.cvtColor(np.asarray(sample), cv2.COLOR_RGB2GRAY)
    lines = cv2.HoughLinesP(cv2.Canny(gray, 60, 170), 1, np.pi / 1800, 55,
                            minLineLength=max(35, sample.width // 5), maxLineGap=15)
    if lines is not None:
        angles = []
        for x1, y1, x2, y2 in lines[:, 0]:
            if x1 == x2:
                continue
            angle = np.degrees(np.arctan((y2-y1)/(x2-x1)))
            if abs(angle) <= 10:
                angles.append(angle)
        if len(angles) >= 3:
            angle = float(median(angles))
            if abs(angle) >= .35:
                image = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor="white")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def image_template(name, doc_type, payload, blocks, width, height):
    with Image.open(io.BytesIO(payload)) as original:
        image = ImageOps.exif_transpose(original).convert('RGB').resize((width,height))
    horizontal, vertical, hlines, vlines = _lines(image)
    table = _find_table(image, blocks, horizontal, vlines)
    if not table:
        from .banded_template import banded_template, styled_text_layout
        from .layout_reconstructor import reconstruct_freeform_template
        # Only use the compact FROM/TO card-style banded template when the header actually has that minimal card structure.
        styled = banded_template(name, doc_type, image, blocks)
        if styled:
            return styled
        freeform = reconstruct_freeform_template(name, doc_type, image, blocks, horizontal, vertical, hlines, vlines)
        if freeform:
            return freeform
        return styled_text_layout(name, doc_type, image, blocks)
    from .layout_reconstructor import reconstruct_ruled_template
    return reconstruct_ruled_template(name, doc_type, image, blocks, horizontal, vertical, hlines, vlines, table)
