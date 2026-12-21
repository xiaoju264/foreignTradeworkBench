"""Recover borderless and color-banded document tables from image geometry."""

import base64
import io
import re
from statistics import median

from PIL import Image

from .intake import DOC_TITLE_MAP, ITEM_MAP, _group_blocks, extract_spatial_candidates, items_from_layout, match_field_label, match_item_header, normal, template_from_layout
from .languages import LABELS
from .templates import cell, row, validate_template

_HEADER_ALIASES = {"img": "photo", "image": "photo", "picture": "photo", "photo": "photo",
                   "no": "row_number", "sn": "row_number", "序号": "row_number",
                   "specification": "specification", "规格型号": "specification"}
_TITLES = {"QUOTATION": "QT", "PROFORMA INVOICE": "PI", "SALES CONTRACT": "SC",
           "COMMERCIAL INVOICE": "CI", "PACKING LIST": "PL"}
_LABELS = {"row_number": "No.", "photo": "Photo", "description": "Description of Goods",
           "sku": "Item No.", "specification": "Specification", "quantity": "Qty",
           "unit_price": "Unit Price", "amount": "Amount", "unit": "Unit", "packages": "Packages",
           "net_weight": "N.W. (kg)", "gross_weight": "G.W. (kg)", "cbm": "CBM",
           "hs_code": "HS Code", "origin": "Origin", "moq": "MOQ"}
_FIELD_NAMES = {"seller_name": "出口商名称", "seller_display_name":"出口商简称（可选）", "seller_address": "出口商地址", "buyer_name": "客户名称",
                "buyer_address": "客户地址", "quote_no": "报价编号", "invoice_no": "发票编号",
                "contract_no": "合同编号", "packing_list_no": "装箱单号", "date": "单证日期",
                "currency": "币种", "incoterm": "贸易术语", "incoterm_place": "指定地点"}


def _header_key(text):
    return match_item_header(text, include_extra=True) or _HEADER_ALIASES.get(normal(text))


def _x(block):
    return (block["box"][0]+block["box"][2])/2


def _y(block):
    return (block["box"][1]+block["box"][3])/2


def _png(image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode()


def _color(pixels, rect, dark=False):
    import numpy as np
    h, w = pixels.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in rect]
    patch = pixels[max(0,y1):min(h,max(y1+1,y2)), max(0,x1):min(w,max(x1+1,x2))]
    if not patch.size:
        return "FFFFFF"
    flat = patch.reshape(-1, 3)
    if dark:
        gray = flat.mean(axis=1)
        flat = flat[gray <= np.percentile(gray, 20)]
    return "".join(f"{int(round(v)):02X}" for v in np.median(flat, axis=0))


def _number(text):
    value = re.sub(r"[^\d.,\-]", "", text)
    return value if re.fullmatch(r"-?\d+(?:[.,]\d+)*", value) else ""


def _header_band(pixels, headers):
    import cv2
    import numpy as np
    h, w = pixels.shape[:2]
    center = round(median(_y(b) for _,b in headers))
    # A colored strip spans the table, while the OCR boxes identify its label row.
    sample_y = max(0, min(h-1, center))
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    colored = ((pixels.max(axis=2).astype(int)-pixels.min(axis=2)) > 23) & (gray < 220)
    row_mask = (colored[max(0,sample_y-8):min(h,sample_y+9)].mean(axis=0) > .35).astype("uint8")
    closed = cv2.morphologyEx(row_mask.reshape(1,-1), cv2.MORPH_CLOSE,
                              np.ones((1,max(3,w//28)), np.uint8)).ravel()
    starts = np.flatnonzero(np.diff(np.pad(closed,(1,1))) == 1)
    ends = np.flatnonzero(np.diff(np.pad(closed.astype(int),(1,1))) == -1)
    ranges = [(int(a),int(b)) for a,b in zip(starts,ends) if b-a > w*.48]
    if ranges:
        left,right = max(ranges,key=lambda pair:pair[1]-pair[0])
        coverage = colored[:,left:right].mean(axis=1)
        top,bottom = sample_y,sample_y+1
        while top>0 and coverage[top-1]>.43:
            top-=1
        while bottom<h and coverage[bottom]>.43:
            bottom+=1
        if bottom-top >= 12 and bottom-top < h*.2:
            return left,right,top,bottom,_color(pixels,(left+5,top+3,right-5,bottom-3)),True
    left,right = max(0, min(b["box"][0] for _,b in headers)-w*.03), min(w,max(b["box"][2] for _,b in headers)+w*.03)
    top,bottom = min(b["box"][1] for _,b in headers)-5,max(b["box"][3] for _,b in headers)+5
    return round(left),round(right),max(0,top),min(h,bottom),_color(pixels,(left,top,right,bottom)),False


def _table_columns(headers, blocks, left, right, bottom, height):
    by_key = {key:b for key,b in headers}
    qty = by_key.get("quantity")
    if not qty:
        return None
    qty_x = _x(qty)
    # Numeric quantity cells anchor each product row even when descriptions wrap.
    quantities = [b for b in blocks if _y(b)>bottom and abs(_x(b)-qty_x)<max(22,(right-left)*.045)
                  and re.fullmatch(r"[\d,.]+",b["text"].strip()) and _number(b["text"])]
    quantities.sort(key=_y)
    description = by_key["description"]
    first = min((_y(b) for b in quantities),default=bottom+height*.045)
    if quantities and "row_number" not in by_key:
        small = [b for b in blocks if abs(_y(b)-first) < height*.035 and b["box"][2] < description["box"][0]
                 and re.fullmatch(r"\d{1,3}",b["text"].strip())]
        if small:
            headers.insert(0,("row_number",{**small[0],"text":"#"}))
    headers.sort(key=lambda x:_x(x[1]))
    starts = [left]
    numeric = {"quantity","unit_price","amount","packages","net_weight","gross_weight","cbm","moq"}
    for i,(key,b) in enumerate(headers[1:],1):
        previous_key,previous = headers[i-1]
        if key in {"description","photo","sku","specification"}:
            edge=b["box"][0]-max(3,(right-left)*.005)
        elif key in numeric and previous_key in {"description","specification","photo","sku"} and i+1<len(headers):
            edge=_x(b)-(_x(headers[i+1][1])-_x(b))/2
        else:
            edge=(_x(previous)+_x(b))/2
        starts.append(round(max(starts[-1]+13,min(right-13,edge))))
    starts.append(right)
    if any(b-a<12 for a,b in zip(starts,starts[1:])):
        return None
    pitch = median([_y(b)-_y(a) for a,b in zip(quantities,quantities[1:])]) if len(quantities)>1 else max(42,height*.09)
    pitch = max(30,min(height*.22,pitch))
    return headers,starts,quantities,pitch


def _sample_items(image, blocks, headers, starts, quantities, pitch):
    import numpy as np
    source_pixels=np.asarray(image)
    result=[]
    keys=[key for key,_ in headers]
    for q in quantities:
        center=_y(q)
        top,bottom=round(center-pitch/2),round(center+pitch/2)
        positions={}
        for b in blocks:
            if top<=_y(b)<bottom:
                index=next((i for i,(a,z) in enumerate(zip(starts,starts[1:])) if a<=_x(b)<z),None)
                if index is not None:
                    positions.setdefault(keys[index],[]).append(b)
        if not positions.get("description"):
            continue
        item={}
        for key,parts in positions.items():
            parts.sort(key=lambda b:(b["box"][1],b["box"][0]))
            if key=="description":
                text="\n".join(b["text"] for b in parts)
                item["description"]=text
                item["description_parts"]={"en":[{"text":b["text"] if i==0 else "\n"+b["text"],"bold":i==0,
                                                    "color":_color(source_pixels,b["box"],dark=True),
                                                    "size":max(9,min(17,round((b["box"][3]-b["box"][1])*.60)))}
                                                    for i,b in enumerate(parts)]}
            elif key in {"quantity","unit_price","amount","packages","net_weight","gross_weight","cbm","moq"}:
                item[key]=_number(parts[0]["text"])
            elif key not in {"row_number","photo"}:
                item[key]=" ".join(b["text"] for b in parts)
        if "photo" in keys:
            ci=keys.index("photo")
            x1,x2=starts[ci]+2,starts[ci+1]-2
            cropped=image.crop((x1,max(0,top+4),x2,min(image.height,bottom-4)))
            # Trim white space and light row rules without inventing new product imagery.
            pixels=np.asarray(cropped)
            mask=(pixels.mean(axis=2)<205) | ((pixels.max(axis=2).astype(int)-pixels.min(axis=2))>35)
            ys,xs=np.where(mask)
            if len(xs)>15:
                photo=cropped.crop((int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)))
                item["photos"]=[{"data":_png(photo),"width":photo.width,"height":photo.height}]
        result.append(item)
    return result


def banded_template(name, doc_type, image, blocks):
    """Use aligned numeric/product columns and visual bands when no vertical rules exist."""
    import numpy as np
    if not blocks:
        return None
    width,height=image.size
    pixels=np.asarray(image)
    groups=_group_blocks(blocks)
    headers=None
    for group in groups:
        found=[(key,b) for b in group if (key:=_header_key(b["text"]))]
        keys={key for key,_ in found}
        if len(keys)>=3 and {"description","quantity"}.issubset(keys):
            headers=found
            break
    if not headers:
        return None
    left,right,band_top,band_bottom,header_fill,colored=_header_band(pixels,headers)
    # Only use compact banded-card reconstruction for borderless color-band quotes/invoices
    # that do NOT have a rich multi-field form header (P/L No., POL, POD, Shipping Marks, etc.).
    if not colored:
        return None
    pre_header_labels = {match_field_label(re.split(r"[:：]", b["text"], maxsplit=1)[0], allow_short_party=False) for b in blocks if _y(b) < band_top}
    rich_form_fields = pre_header_labels - {None, "seller_name", "buyer_name", "date", "quote_no", "invoice_no"}
    if len(rich_form_fields) >= 2:
        return None
    # With no colored strip, extend to aligned body columns where the first label can be missing.
    if not colored:
        left=min(left,max(0,round(width*.025)))
        right=max(right,min(width,round(width*.97)))
    table=_table_columns(headers,blocks,left,right,band_bottom,height)
    if not table:
        return None
    headers,starts,quantities,pitch=table
    title=next((b for b in blocks if any(k in b["text"].strip().upper() for k in DOC_TITLE_MAP)),None)
    if title:
        upper_t=title["text"].strip().upper()
        doc_type=next((code for k,code in DOC_TITLE_MAP.items() if k in upper_t),doc_type)
    title_text=next((k for k,v in _TITLES.items() if v==doc_type),name)
    header_color="FFFFFF" if sum(int(header_fill[i:i+2],16) for i in (0,2,4))/3<150 else "203746"
    ink=_color(pixels,title["box"],dark=True) if title else "203746"
    if sum(int(ink[i:i+2],16) for i in (0,2,4))/3>130:
        ink="26343C"
    page_width=right-left
    half=round((left+right)/2)
    number_start=round(left+page_width*.70)
    date_start=round(left+page_width*.885)
    footer_port=round(left+page_width*.05)
    footer_currency=round(left+page_width*.15)
    footer_qty=round(left+page_width*.22)
    footer_end=round(left+page_width*.29)
    total_start=round(left+page_width*.70)
    total_value=round(left+page_width*.80)
    edges=list(starts)
    for p in (half,number_start,date_start,footer_port,footer_currency,footer_qty,footer_end,total_start,total_value):
        if min(abs(p-q) for q in edges)>=10:
            edges.append(p)
    edges.sort()
    def index(x):
        return min(range(len(edges)),key=lambda i:abs(edges[i]-x))
    def make(a,b,text="",field=None,style=None,**options):
        ci,ce=index(a),index(b)
        if ci>=ce:
            return None
        result=cell(ci,text,field=field,span=ce-ci,style=style,number_format=options.pop("number_format",None))
        result.update(options)
        return result
    def R(*cells,height=25,repeat=False):
        return row([c for c in cells if c],height,repeat)
    def span(text,style,height):
        return R(make(left,right,text,style=style),height=height)
    normal_style={"font":"Arial","size":13,"color":"253139"}
    accent={**normal_style,"color":ink,"bold":True}
    header_style={**normal_style,"fill":header_fill,"color":header_color,"bold":True,"align":"center"}
    detail_style={**normal_style,"border_bottom":"E4E6E3"}
    source_header_blocks=[b for b in blocks if _y(b)<band_top]
    party_names=[b for b in source_header_blocks if normal(b["text"]) in {"from","to","seller","buyer","shipper","consignee","发货人","收货人","卖方","买方"}]
    party_top=min([b["box"][1] for b in party_names] or [round(band_top*.58)])
    party_fill=_color(pixels,(left+5,party_top-3,right-5,max(party_top+2,band_top-12)))
    party_style={**normal_style,"fill":party_fill}
    images=[]
    rows=[]
    # The logo is cropped as an independent image. Its anchor contains no form data.
    start_header=max(5, min((title["box"][1] if title else 20), party_top-30))
    top_blocks=[b for b in source_header_blocks if b["box"][0]<half and b["box"][3]<party_top*.49]
    logo_bottom=max([b["box"][3] for b in top_blocks] or [0])
    logo_right=max([b["box"][2] for b in top_blocks] or [left])
    if title and logo_bottom>start_header and logo_right>left+15:
        crop=image.crop((max(0,left-2),max(0,start_header-6),min(half,logo_right+7),logo_bottom+3))
        # A dark logo icon may have no OCR box; keep the whole source wordmark region.
        images.append({"row":0,"col":0,"data":_png(crop),"width":crop.width,"height":crop.height,
                       "layer":"foreground","x_offset":2,"y_offset":2})
    title_size=max(18,min(30,round((title["box"][3]-title["box"][1])*.7))) if title else 23
    title_row_height=max(44,(images[0]["height"]+5) if images else 44)
    rows.append(R(make(left,half,""),make(half,right,title_text,style={**accent,"size":title_size,"align":"right"}),height=title_row_height))
    number_field={"QT":"quote_no","SC":"contract_no","PL":"packing_list_no"}.get(doc_type,"invoice_no")
    rows.append(R(make(left,number_start,field="seller_name",style={**accent,"size":17}),
                  make(number_start,date_start,field=number_field,style={**normal_style,"size":12,"align":"right"},prefix="No. "),
                  make(date_start,right,field="date",style={**normal_style,"size":12,"align":"right"},prefix="· "),height=33))
    rows.append(span("",{"border_bottom":ink},12))
    rows.append(span("",{},12))
    labels=[("FROM","Seller"),("TO","Buyer")]
    party_cells=[]
    for i,(raw,canonical) in enumerate(labels):
        a,b=(left,half) if i==0 else (half,right)
        party_cells.append(make(a,b,canonical,style={**party_style,"bold":True,"size":11},translations={"en":raw}))
    rows.append(R(*party_cells,height=25))
    rows.append(R(make(left,half,field="seller_display_name",style={**party_style,"bold":True}),
                  make(half,right,field="buyer_name",style={**party_style,"bold":True}),height=28))
    rows.append(R(make(left,half,field="seller_address",style=party_style),
                  make(half,right,field="consignee_address" if doc_type=="PL" else "buyer_address",style=party_style),height=31))
    # Preserve any extra labeled metadata fields detected above the table (e.g. POL/POD, P.O. No., Shipping Marks)
    extra_meta_keys=[]
    skip_meta={"seller_name","seller_display_name","seller_address","buyer_name","buyer_address","consignee","consignee_address",number_field,"date"}
    for b in source_header_blocks:
        raw_label=re.split(r"[:：]", b["text"], maxsplit=1)[0]
        fk=match_field_label(raw_label, allow_short_party=False)
        if fk and fk not in skip_meta and not fk.startswith("total_") and fk not in extra_meta_keys:
            extra_meta_keys.append(fk)
    for i in range(0, len(extra_meta_keys), 2):
        k1=extra_meta_keys[i]
        k2=extra_meta_keys[i+1] if i+1<len(extra_meta_keys) else None
        l1=_FIELD_NAMES.get(k1, k1.replace("_"," ").title())
        l2=_FIELD_NAMES.get(k2, k2.replace("_"," ").title()) if k2 else ""
        c1=make(left,half,field=k1,style={**normal_style,"size":11},prefix=l1+": ")
        c2=make(half,right,field=k2,style={**normal_style,"size":11},prefix=l2+": ") if k2 else make(half,right,"",style=normal_style)
        rows.append(R(c1,c2,height=26))
    rows.append(span("",{},15))
    header_cells=[];detail_cells=[]
    for i,(key,block) in enumerate(headers):
        a,b=starts[i],starts[i+1]
        label=_LABELS.get(key,block["text"])
        label_style={**header_style,"align":"left" if key=="description" else "center"}
        header_cells.append(make(a,b,label,style=label_style,translations={"en":block["text"]}))
        style={**detail_style,"align":"left" if key in {"description","specification","sku"} else "center",
               "bold":key not in {"row_number","photo"}}
        if key in {"unit_price","amount"}:
            style["align"]="right"
        options={}
        if key in {"unit_price","amount"}:
            options={"currency_format":True,"number_format":"#,##0.00"}
        elif key=="quantity":
            options={"grouped_quantity":True,"number_format":"#,##0.########"}
        detail_cells.append(make(a,b,field="item."+key,style=style,**options))
    rows.append(R(*header_cells,height=max(37,min(55,band_bottom-band_top))))
    rows.append(R(*detail_cells,height=max(52,min(105,round(pitch))),repeat=True))
    rows.append(span("",{"border_top":ink},14))
    # Build footer matching the actual document type (packing totals for PL, monetary total for QT/PI/CI/SC).
    if doc_type=="PL" and not any(k=="amount" for k,_ in headers):
        pl_totals={"quantity":"total.total_quantity","packages":"total.total_packages","net_weight":"total.total_net_weight","gross_weight":"total.total_gross_weight","cbm":"total.total_cbm"}
        tot_cells=[]
        label_added=False
        for i,(key,_) in enumerate(headers):
            a,b=starts[i],starts[i+1]
            if key in pl_totals:
                tot_cells.append(make(a,b,field=pl_totals[key],style={**accent,"size":12,"align":"center"}))
            elif not label_added:
                label_added=True
                tot_cells.append(make(a,b,"TOTAL",style={**accent,"size":13,"align":"center"}))
            else:
                tot_cells.append(make(a,b,"",style=normal_style))
        rows.append(R(*tot_cells,height=40))
    else:
        rows.append(R(make(left,footer_port,field="incoterm",style={**normal_style,"bold":True}),
                      make(footer_port,footer_currency,field="incoterm_place",style=normal_style),
                      make(footer_currency,footer_qty,field="currency",style=normal_style,prefix="· "),
                      make(footer_qty,footer_end,field="total.total_quantity",style=normal_style,grouped_quantity=True,quantity_prefix="· ",number_format="#,##0.########"),
                      make(footer_end,half,field="total.unit",style=normal_style),
                      make(total_start,total_value,"TOTAL",style={**accent,"size":18,"align":"right"},translations={"en":"TOTAL:"}),
                      make(total_value,right,field="total.total_amount",style={**accent,"size":20,"align":"right"},
                           currency_format=True,number_format="#,##0.00"),height=45))
    sample_fields={}
    if title:
        doc_line=next((b for b in source_header_blocks if re.search(r"\d{4}[-/]\d{2}[-/]\d{2}",b["text"])),None)
        if doc_line:
            match=re.search(r"\d{4}[-/]\d{2}[-/]\d{2}",doc_line["text"])
            sample_fields["date"]=match.group().replace("/","-")
            sample_fields[number_field]=re.sub(r"^\s*(?:No\.?|#)\s*","",doc_line["text"][:match.start()],flags=re.I).strip(" ·-")
    company=next((b for b in source_header_blocks if b["box"][0]<half and logo_bottom<=b["box"][1]<party_top-5),None)
    if company:
        sample_fields["seller_name"]=company["text"]
    for a,b,name_key,address_key in ((left,half,"seller_name","seller_address"),(half,right,"buyer_name","buyer_address")):
        party=[block for block in source_header_blocks if a<=_x(block)<b and _y(block)>party_top+18 and _y(block)<band_top-11]
        party.sort(key=_y)
        if party:
            sample_fields.setdefault(name_key,party[0]["text"])
            if name_key=="seller_name":
                sample_fields["seller_display_name"]=party[0]["text"]
        if len(party)>1:
            sample_fields[address_key]=" ".join(x["text"] for x in party[1:])
    footer_text=" ".join(b["text"] for b in blocks if _y(b)>( _y(quantities[-1])+pitch*.55 if quantities else height*.75))
    currency=re.search(r"\b(USD|EUR|GBP|CNY|JPY|AUD|CAD|CHF)\b",footer_text)
    term=re.search(r"\b(EXW|FOB|FCA|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+([\w -]+)",footer_text,re.I)
    if currency: sample_fields["currency"]=currency.group()
    if term:
        sample_fields["incoterm"]=term.group(1).upper()
        sample_fields["incoterm_place"]=term.group(2).split(" USD")[0].strip(" -")
    spatial_cands, spatial_meta = extract_spatial_candidates(blocks, width, height, doc_type=doc_type)
    for c in spatial_cands:
        if not c["field"].startswith("total_"):
            sample_fields.setdefault(c["field"], c["value"])
    sample_items=_sample_items(image,blocks,headers,starts,quantities,pitch) or items_from_layout(blocks, image=image, default_unit=spatial_meta.get("default_unit"))
    # Preserve the original numeric spelling. Prices with clear decimal separators
    # provide evidence of the source convention, including grouped quantities.
    styles=set()
    for item in sample_items:
        for key in ("unit_price","amount"):
            value=str(item.get(key,""))
            if "." in value and "," in value:
                styles.add("dot" if value.rfind(".")>value.rfind(",") else "comma")
            elif re.search(r"\.\d{1,2}$",value):
                styles.add("dot")
            elif re.search(r",\d{1,2}$",value):
                styles.add("comma")
    number_style=next(iter(styles)) if len(styles)==1 else "auto"
    for item in sample_items:
        if re.search(r"\bPCS\b",footer_text,re.I):
            item.setdefault("unit","PCS")
    bound_fields={c.get("field") for r in rows for c in r["cells"]}
    field_labels={**{key:value for key,value in _FIELD_NAMES.items() if key in bound_fields},
                  **{"item."+key:_LABELS.get(key,b["text"]) for key,b in headers}}
    return validate_template({"name":name,"type":doc_type,"columns":[b-a for a,b in zip(edges,edges[1:])],
        "rows":rows,"images":images,"page":{"paper":"A4","orientation":"landscape" if width>height else "portrait","margin":.28},
        "field_labels":field_labels,"native_image_layout":True,"style_import":"banded","watermark_revision":2,
        "default_language":"en","reference_images":[{"row":0,"col":0,"width":width,"height":height,"data":_png(image),"source_artwork":True}],
        "sample_case":{"name":"原图识别样例","fields":sample_fields,"items":sample_items,"external_documents":[],"language":"en","number_style":number_style},
        "warnings":["按原图色带、字体颜色、横向分隔线和表格列重建。Logo 与商品图独立；原图样例数据识别后请核对。"]})


def styled_text_layout(name,doc_type,image,blocks):
    """Keep sampled typography and background colors even for atypical layouts."""
    import numpy as np
    template=template_from_layout(name,doc_type,blocks,image.width)
    pixels=np.asarray(image)
    groups=_group_blocks(blocks)
    for index,rendered in enumerate(template["rows"]):
        if index>=len(groups):
            break
        group=groups[index]
        for c in rendered["cells"]:
            # Match static labels to their OCR region; otherwise use the relative horizontal position.
            x=sum(template["columns"][:c["col"]])/sum(template["columns"])*image.width
            target=next((b for b in group if c.get("text") and c["text"] in b["text"]),None)
            target=target or min(group,key=lambda b:abs(b["box"][0]-x))
            a,y,z,bottom=target["box"]
            fill=_color(pixels,(a-3,y-3,z+3,bottom+3))
            ink=_color(pixels,target["box"],dark=True)
            if sum(int(fill[i:i+2],16) for i in (0,2,4))/3<130:
                ink="FFFFFF"
            style={"font":"Arial","size":max(9,min(27,round((bottom-y)*.48))),"color":ink,
                   "border":False,"bold":bottom-y>image.height*.033,"wrap":True}
            if fill not in {"FFFFFF","FEFEFE","FDFDFD"}:
                style["fill"]=fill
            c["style"].update(style)
    template.update(reference_images=[{"row":0,"col":0,"width":image.width,"height":image.height,
        "data":_png(image),"source_artwork":True}],style_import="text-styled",
        warnings=["已保留原图参考并按文字区域重建颜色及字号，请核对字段及缺失的图形。"])
    return validate_template(template)
