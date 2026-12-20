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
    return horizontal, contour(horizontal), vrules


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
    horizontal, hlines, vlines = _lines(image)
    table = _find_table(image, blocks, horizontal, vlines)
    if not table:
        from .banded_template import banded_template, styled_text_layout
        styled = banded_template(name, doc_type, image, blocks)
        if styled:
            return styled
        # Text-only samples retain the existing editable layout importer.
        return styled_text_layout(name, doc_type, image, blocks)
    xs, table_top, table_bottom, capacity, known = table
    if any('packing list' in b['text'].casefold() or b['text'].strip() == '装箱单' for b in blocks):
        doc_type = 'PL'
    fields = _bind_labels(blocks,width,height,hlines,vlines,table_top,table_bottom)
    remark = next((b for b in blocks if _head(b['text']) in {'remarks','notes','备注'} and b['box'][1]>table_bottom),None)
    if remark:
        underlines=sorted([v for v in hlines if v[1]>remark['box'][3] and v[0]<width*.28 and v[2]>width*.23 and v[3]<8],key=lambda v:v[1])
        if underlines:
            fields=[f for f in fields if f[0]!='notes']
            line_height=max(18,round(height*.019))
            for i,(x,y,w,_) in enumerate(underlines[:4]):
                fields.append(('notes' if i==0 else f'remarks_{i+1}',f'备注 {i+1}',(x+3,y-line_height,x+w-3,y-2)))
    replacements = set()
    for b in blocks:
        original = b['text'].strip()
        if re.fullmatch(r'COMPANY\s+NAME\s+CO[.,\s]+LTD\.?',original,re.I) or original == '公司名称有限公司':
            key='seller_name_cn' if original == '公司名称有限公司' else 'seller_name'
            rect=tuple(b['box'])
            fields.append((key,'中文公司名称' if key.endswith('_cn') else '公司英文名称',rect))
            replacements.add((key,rect))
    if replacements:
        # Clear only the sample company-name glyphs so that the original gradient
        # and surrounding branding remain visible under a new company name.
        import numpy as np
        pixels=np.asarray(image).copy()
        for _,(x1,y1,x2,y2) in replacements:
            left,top,right,bottom=max(0,x1-2),max(0,y1-2),min(width,x2+2),min(height,y2+2)
            if top>=4 and bottom+4<height and right>left:
                above=np.median(pixels[top-4:top,left:right],axis=(0,1))
                below=np.median(pixels[bottom:bottom+4,left:right],axis=(0,1))
                weights=np.linspace(0,1,bottom-top)[:,None,None]
                pixels[top:bottom,left:right]=np.round(above[None,None,:]*(1-weights)+below[None,None,:]*weights)
        image=Image.fromarray(pixels)
    col_fields = []
    for left,right in zip(xs,xs[1:]):
        found = [b for b in known if left <= (b['box'][0]+b['box'][2])/2 < right]
        binding = next((_header(b['text']) for b in found if _header(b['text'])), None)
        if not binding:
            binding = (f'custom_col_{len(col_fields)+1}', '商品字段 ' + str(len(col_fields)+1))
        col_fields.append(binding)
    # Use the reference geometry as the worksheet grid. Tiny near-duplicate edges are snapped together.
    total_labels={'quantity':('total.total_quantity','总数量'),'net_weight':('total.total_net_weight','总净重'),'gross_weight':('total.total_gross_weight','总毛重'),'cbm':('total.total_cbm','总体积'),'packages':('total.total_packages','总件数'),'amount':('total.total_amount','总金额')}
    end_rules=[y for x,y,w,h in hlines if y>table_bottom+12 and y<table_bottom+height*.09 and w>=width*.55 and h<=8]
    if end_rules:
        total_end=min(end_rules)
        for (key,_),left,right in zip(col_fields,xs,xs[1:]):
            if key in total_labels:
                fields.append((*total_labels[key],(left,table_bottom+2,right,total_end-2)))
    x_edges = sorted({0,width,*xs,*(v for _,_,r in fields for v in (r[0],r[2]))})
    x_edges = _clusters(x_edges, max(6,width//100))
    if len(x_edges) > 41:
        x_edges = _clusters(x_edges, max(12,width//75))
    x_edges = sorted({0,width,*x_edges})
    if len(x_edges) > 41:
        x_edges = sorted({0,width,*xs,*(round(v/30)*30 for _,_,r in fields for v in (r[0],r[2]) if 0<v<width)})
    if len(x_edges) > 41:
        from .banded_template import styled_text_layout
        return styled_text_layout(name,doc_type,image,blocks)
    y_edges = _clusters([0,height,table_top,table_bottom,*(v for _,_,r in fields for v in (r[1],r[3]))],max(5,height//160))
    y_edges = sorted({0,height,table_top,table_bottom,*[y for y in y_edges if 0<y<table_top or table_bottom<y<height]})
    # Very large blank bands are split into ordinary rows to stay within Excel's height limit.
    extra = [y for a,b in zip(y_edges,y_edges[1:]) if a!=table_top for y in range(a+400,b,400)]
    y_edges = sorted(set(y_edges+extra))
    row_index = y_edges.index(table_top)
    footer_index = y_edges.index(table_bottom)
    capacity = max(1,min(30,capacity))
    rows = [row([], max(1,(b-a)/capacity if a==table_top else b-a), a==table_top) for a,b in zip(y_edges,y_edges[1:])]
    rows[row_index]['min_repeat'] = capacity
    occupied = set()
    field_labels = {}
    def idx(edges,value):
        return min(range(len(edges)), key=lambda i:abs(edges[i]-value))
    def add(field,label,rect,detail=False):
        x1,y1,x2,y2 = rect
        ci,ce = idx(x_edges,x1),idx(x_edges,x2)
        ri,re = (row_index,row_index+1) if detail else (idx(y_edges,y1),idx(y_edges,y2))
        if ci>=ce or ri>=re or ri>=len(rows) or any((r,c) in occupied for r in range(ri,re) for c in range(ci,ce)):
            return
        if ri!=row_index and ri<=row_index<re:
            return
        occupied.update((r,c) for r in range(ri,re) for c in range(ci,ce))
        field_labels[field]=label
        fill = _color(image,(x1,y1,x2,min(y2,y1+15)))
        style = {'font':'Arial','size':max(10,min(20,(y2-y1)*.48 if not detail else 17)),'color':'162A40','align':'center' if detail else 'left','wrap':True, 'fill':fill, 'border':detail,'border_color':'708090'}
        value = cell(ci,field=field,span=ce-ci,row_span=re-ri,style=style)
        value['artwork_field'] = True
        if (field,tuple(rect)) in replacements:
            value['style'].update(font='Times New Roman',size=min(26,max(12,(y2-y1)*.50)),bold=True,color='15233D',wrap=False)
        rows[ri]['cells'].append(value)
    for field,label,rect in fields:
        add(field,label,rect)
    for (key,label),left,right in zip(col_fields,xs,xs[1:]):
        add('item.'+key,label,(left,table_top,right,table_bottom),True)
    # The bottom segment includes the original totals, footer, logos, graphic accents and attribution.
    assets=[]
    for ri,top,bottom in [(0,0,table_top),(row_index,table_top,table_bottom),(footer_index,table_bottom,height)]:
        if bottom>top:
            assets.append({'row':ri,'col':0,'width':width,'height':bottom-top,'data':_png(image.crop((0,top,width,bottom))),'layer':'background','source_artwork':True})
    from .native_template import native_template
    return native_template(validate_template({'name':name,'type':doc_type,'visual_layout':True,'field_labels':field_labels,'columns':[b-a for a,b in zip(x_edges,x_edges[1:])],'rows':rows,'images':assets,'page':{'paper':'A4','orientation':'portrait' if height>=width else 'landscape','margin':.12},'warnings':['原图版式、底色和图案已保留。蓝绿色区域为识别到的可填写字段，请核对字段绑定。']}))
