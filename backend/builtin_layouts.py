"""Built-in layouts for common export documents.

The invoice layouts use the UN/CEFACT aligned-document concept; the commercial
offer, contract and packing layouts retain their own business-specific structure.
All bindings refer to the same editable workbench case.
"""
from .templates import cell, row


class Layout:
    def __init__(self, doc_type, name, title, columns, compact, accent, landscape=False):
        self.doc_type = doc_type
        self.name = name
        self.title = title
        self.columns = columns
        self.compact = compact
        self.accent = "263238" if compact else accent
        self.tint = "F2F2F2" if compact else "EDF3F6"
        self.line = "7F8C91" if compact else "CCD8DE"
        self.rows = []
        self.landscape = landscape
        self.count = len(columns)
        self.middle = min(range(2, self.count-1), key=lambda i: abs(sum(columns[:i])-sum(columns[i:])))
        self.label_style = {"bold":True,"size":9,"color":self.accent,"valign":"center"}
        self.rule = {"border_bottom":self.line}
        self.detail_style = {"size":9,"border":True,"border_color":self.line} if compact else {"size":10,"border_bottom":self.line}
        self.header_style = {**self.detail_style,"bold":True,"align":"center",
                             "fill":"EEEEEE" if compact else self.accent,
                             "color":"263238" if compact else "FFFFFF"}

    def add(self, cells, height=24, *, repeat=False, optional=False):
        entry=row(cells,height,repeat)
        if optional:
            entry["hide_if_empty"]=True
        self.rows.append(entry)

    def text(self, col, value, span=1, style=None):
        return cell(col,value,span=span,style=style)

    def field(self, col, key, span=1, style=None, number_format=None):
        return cell(col,field=key,span=span,style=style,number_format=number_format)

    def title_row(self):
        self.add([self.text(0,self.title,self.count,{"bold":True,"size":19 if self.compact else 23,
            "align":"center","color":self.accent,"border_bottom":self.accent})],40 if self.compact else 46)

    def business_header(self, number_label, number_field):
        """A company header and the document's own identification, in two blocks."""
        if self.compact:
            self.title_row()
            self.add([self.field(0,"seller_name",self.count,{"bold":True,"size":12,"align":"center"})],29)
            self.add([self.field(0,"seller_address",self.count,{"size":9,"align":"center"})],26)
            self.two(number_label,number_field,"Date","date")
            return
        m=self.middle
        self.add([self.field(0,"seller_name",m,{"bold":True,"size":14,"color":self.accent}),
                  self.text(m,self.title,self.count-m,{"bold":True,"size":22,"align":"right","color":self.accent})],47)
        self.add([self.field(0,"seller_address",m,{"size":9,"valign":"top"}),
                  *self.pair_cells(m,self.count,number_label,number_field)],30)
        self.add([self.field(0,"seller_email",m,{"size":9,"color":self.accent}),
                  *self.pair_cells(m,self.count,"Date","date")],25)
        self.add([self.text(0,"",self.count,{"border_bottom":self.accent})],12)

    def pair_cells(self,start,end,label,key):
        available=end-start
        label_span=1
        if available>=3 and self.columns[start]<85 and sum(self.columns[start:start+2])<=175:
            label_span=2
        return [self.text(start,label,label_span,{**self.label_style,**self.rule}),
                self.field(start+label_span,key,available-label_span,self.rule)]

    def one(self,label,key,height=26,optional=False):
        self.add(self.pair_cells(0,self.count,label,key),height,optional=optional)

    def two(self,label1,key1,label2,key2,height=26,optional=False):
        self.add(self.pair_cells(0,self.middle,label1,key1)+
                 self.pair_cells(self.middle,self.count,label2,key2),height,optional=optional)

    def parties(self,left_label,left_name,left_address,right_label,right_name,right_address):
        """Separate party blocks, with a generous editable address area."""
        m=self.middle
        style={**self.label_style,"fill":self.tint,"border_bottom":self.line}
        self.add([self.text(0,left_label,m,style),self.text(m,right_label,self.count-m,style)],25)
        self.add([self.field(0,left_name,m,{"bold":True,"size":11}),
                  self.field(m,right_name,self.count-m,{"bold":True,"size":11})],29)
        self.add([self.field(0,left_address,m,{"size":10,"valign":"top",**self.rule}),
                  self.field(m,right_address,self.count-m,{"size":10,"valign":"top",**self.rule})],35)

    def section(self,label):
        self.add([self.text(0,label,self.count,{"size":11,"bold":True,"fill":self.tint,
                   "color":self.accent,"border_bottom":self.line})],26)

    def table(self, specs):
        self.specs=specs
        self.add([self.text(i,label,style=self.header_style) for i,(label,_,_) in enumerate(specs)],38 if self.compact else 42)
        cells=[]
        for i,(_,key,kind) in enumerate(specs):
            style={**self.detail_style,"align":"right" if kind in {"number","money","price"} else "center" if kind=="short" else "left"}
            fmt={"money":"0.00","price":"0.00##########"}.get(kind)
            cells.append(self.field(i,"item."+key,style=style,number_format=fmt))
        self.add(cells,28 if self.compact else 37,repeat=True)

    def money_summary(self):
        # Align charges with their own editable fields and keep the grand total prominent.
        n=self.count
        charges=(("Subtotal","total.subtotal"),("Freight","freight"),
                 ("Insurance","insurance"),("Discount","discount"))
        if self.compact:
            self.two(*charges[0],*charges[1],height=23)
            self.two(*charges[2],*charges[3],height=23)
        else:
            boundaries=[0,n//4,n//2,3*n//4,n]
            self.add([self.text(boundaries[i],label,boundaries[i+1]-boundaries[i],
                                {"bold":True,"size":9,"color":self.accent,"align":"right",**self.rule})
                      for i,(label,_) in enumerate(charges)],23)
            self.add([self.field(boundaries[i],key,boundaries[i+1]-boundaries[i],
                                 {"align":"right",**self.rule},number_format="0.00")
                      for i,(_,key) in enumerate(charges)],28)
        style={"bold":True,"fill":self.tint,"color":self.accent,"border_top":self.accent}
        self.add([self.text(0,"TOTAL",2,style),
                  self.field(2,"total.total_quantity",n-6,{**style,"align":"right"}),
                  self.field(n-4,"total.unit",style=style),
                  self.field(n-3,"currency",style={**style,"align":"right"}),
                  self.field(n-2,"total.total_amount",2,{**style,"size":12 if self.compact else 15,"align":"right"},number_format="0.00")],39)

    def packing_summary(self):
        bindings={"quantity":"total_quantity","unit":"unit","packages":"total_packages",
                  "net_weight":"total_net_weight","gross_weight":"total_gross_weight","cbm":"total_cbm"}
        style={**self.header_style,"fill":self.tint,"color":self.accent}
        cells=[self.text(0,"TOTAL",2,style)]
        for i,(_,key,_) in enumerate(self.specs[2:],2):
            cells.append(self.field(i,"total."+bindings[key],style=style) if key in bindings else self.text(i,"",style=style))
        self.add(cells,34)

    def signature(self,both=False):
        m=self.middle
        signature_style={"bold":True,"size":9,"align":"center","valign":"bottom","border_bottom":self.accent}
        if both:
            self.add([self.text(0,"",m),self.text(m,"",self.count-m)],42)
            self.add([self.text(0,"Seller Signature",m,signature_style),self.text(m,"Buyer Signature",self.count-m,signature_style)],27)
        else:
            self.add([self.text(m,"",self.count-m)],36)
            self.add([self.text(m,"Authorized Signature",self.count-m,signature_style)],25)

    def finish(self):
        return {"id":f"builtin-{self.doc_type.lower()}"+("-print" if self.compact else ""),
                "name":self.name+(" · 简洁实务版" if self.compact else " · 专业商务版"),
                "type":self.doc_type,"columns":self.columns,"rows":self.rows,
                "page":{"paper":"A4","orientation":"landscape" if self.landscape else "portrait","margin":0.28 if self.compact else 0.35,"repeat_detail_header":self.doc_type!="SC","number_pages":True},
                "images":[],"builtin":True}


def quotation(compact):
    layout=Layout("QT","报价单","QUOTATION",[72,154,96,54,55,44,92,81,88],compact,"245C58")
    layout.business_header("Quotation No.","quote_no")
    if compact:
        layout.one("Buyer","buyer_name")
        layout.one("Address","buyer_address",30)
        layout.two("Contact","buyer_contact","E-mail","buyer_email",optional=True)
    else:
        layout.parties("Prepared for","buyer_name","buyer_address","Contact","buyer_contact","buyer_email")
    layout.two("Reference No.","reference_no","Validity","validity")
    layout.two("Incoterm","incoterm","Named Place","incoterm_place")
    layout.two("Incoterms Version","incoterm_version","Currency","currency",optional=True)
    layout.two("Lead Time","lead_time","ETD","etd")
    layout.one("Payment","payment_terms",30)
    layout.table([("Item No.","sku","short"),("Description of Goods","description","text"),
        ("Specification","specification","text"),("MOQ","moq","number"),("Qty","quantity","number"),("Unit","unit","short"),
        ("Price Tiers","price_tiers","text"),("Unit Price","unit_price","price"),("Amount","amount","money")])
    layout.money_summary()
    layout.one("Remarks","notes",35,optional=True)
    layout.signature()
    return layout.finish()


def proforma(compact):
    layout=Layout("PI","形式发票","PROFORMA INVOICE",[75,140,96,66,77,56,44,83,95],compact,"264E70")
    layout.business_header("Invoice No.","pi_no")
    layout.parties("Buyer","buyer_name","buyer_address","Consignee","consignee","consignee_address")
    layout.two("P.O. No.","po_no","Reference No.","reference_no")
    layout.two("Validity","validity","Lead Time","lead_time")
    layout.two("Incoterm","incoterm","Named Place","incoterm_place")
    layout.two("Incoterms Version","incoterm_version","Currency","currency",optional=True)
    layout.two("From","port_of_loading","To","port_of_discharge")
    layout.two("Transport","transport","ETD","etd")
    layout.one("Payment","payment_terms",30)
    layout.table([("Item No.","sku","short"),("Description of Goods","description","text"),
        ("Specification","specification","text"),("Origin","origin","short"),("HS Code","hs_code","short"),("Qty","quantity","number"),
        ("Unit","unit","short"),("Unit Price","unit_price","price"),("Amount","amount","money")])
    # The total is positioned at the right edge, regardless of line-item column order.
    layout.money_summary()
    layout.section("Bank Details")
    layout.one("Beneficiary","beneficiary_name",28)
    layout.one("Beneficiary Bank","bank_name",28)
    layout.two("Account No.","bank_account","SWIFT/BIC","swift_code",28)
    layout.one("Bank Address","bank_address",28,optional=True)
    layout.one("Remarks","notes",31,optional=True)
    layout.signature()
    return layout.finish()


def sales_contract(compact):
    layout=Layout("SC","销售合同","SALES CONTRACT",[91,188,103,62,51,100,112],compact,"374554")
    layout.title_row()
    layout.two("Contract No.","contract_no","Date","date")
    layout.two("P.O. No.","po_no","Reference No.","reference_no",optional=True)
    layout.parties("Seller","seller_name","seller_address","Buyer","buyer_name","buyer_address")
    layout.two("Incoterm","incoterm","Named Place","incoterm_place")
    layout.two("Incoterms Version","incoterm_version","Currency","currency",optional=True)
    layout.section("Contract Goods")
    layout.table([("Item No.","sku","short"),("Description of Goods","description","text"),
        ("Specification","specification","text"),("Qty","quantity","number"),("Unit","unit","short"),
        ("Unit Price","unit_price","price"),("Amount","amount","money")])
    layout.money_summary()
    layout.section("Contract Terms")
    # Fields hold the parties' agreed wording; no legal clauses or signatures are fabricated.
    for label,key,height in (
        ("Quality Requirements","quality_terms",37),("Packing Terms","packing_terms",31),
        ("Delivery","delivery_terms",37),("Payment","payment_terms",37),
        ("Inspection / Claims","inspection_terms",37),("Documents Required","documents_terms",34),
        ("Breach / Remedies","breach_terms",36),("Force Majeure","force_majeure_terms",36),
        ("Governing Law","governing_law",31),("Dispute Resolution","dispute_terms",36),
        ("Additional Terms","contract_terms",44),
    ):
        # Leave general conditions visible for a new contract, while saving space for unused optional clauses.
        layout.one(label,key,height if not compact else max(27,height-5),
                   optional=key in {"documents_terms","breach_terms","force_majeure_terms","governing_law","dispute_terms","contract_terms"})
    layout.one("Remarks","notes",31,optional=True)
    layout.signature(both=True)
    return layout.finish()


def commercial_invoice(compact):
    layout=Layout("CI","商业发票","COMMERCIAL INVOICE",[74,154,79,69,56,45,76,80,94],compact,"25475B")
    # Aligned transaction information: exporter and invoice reference, then buyer and receiver.
    m=layout.middle
    layout.add([layout.text(0,"Seller",m,{**layout.label_style,"fill":layout.tint}),
        layout.text(m,layout.title,layout.count-m,{"bold":True,"size":18 if compact else 20,"color":layout.accent,"align":"right"})],43)
    layout.add([layout.field(0,"seller_name",m,{"bold":True,"size":11}),
        *layout.pair_cells(m,layout.count,"Invoice No.","ci_no")],30)
    layout.add([layout.field(0,"seller_address",m,{"valign":"top",**layout.rule}),
        *layout.pair_cells(m,layout.count,"Date","date")],35)
    layout.two("Seller Tax ID","seller_tax_id","P.O. No.","po_no",optional=True)
    layout.parties("Buyer","buyer_name","buyer_address","Consignee","consignee","consignee_address")
    layout.two("Buyer Tax ID","buyer_tax_id","Consignee Tax ID","consignee_tax_id",optional=True)
    layout.two("Seller Tel","seller_phone","Consignee Tel","consignee_phone",optional=True)
    layout.two("Seller E-mail","seller_email","Consignee E-mail","consignee_email",optional=True)
    layout.two("Importer of Record","importer_name","Importer Tax ID","importer_tax_id",optional=True)
    layout.one("Importer Address","importer_address",32,optional=True)
    layout.two("Reference No.","reference_no","Transport","transport",optional=True)
    layout.two("From","port_of_loading","To","port_of_discharge")
    layout.two("Shipment Date","shipment_date","B/L No.","bl_no",optional=True)
    layout.one("Final Destination","destination",optional=True)
    layout.two("Incoterm","incoterm","Named Place","incoterm_place")
    layout.two("Incoterms Version","incoterm_version","Currency","currency",optional=True)
    layout.one("Payment","payment_terms",26)
    layout.one("Shipping Marks","shipping_marks",29,optional=True)
    layout.table([("Item No.","sku","short"),("Description of Goods","description","text"),
        ("HS Code","hs_code","short"),("Origin","origin","short"),("Qty","quantity","number"),
        ("Unit","unit","short"),("N.W. (kg)","net_weight","number"),
        ("Unit Price","unit_price","price"),("Amount","amount","money")])
    layout.two("Total Packages","total.total_packages","Total Net Weight","total.total_net_weight",optional=True)
    layout.two("Total Gross Weight","total.total_gross_weight","Total Measurement","total.total_cbm",optional=True)
    layout.money_summary()
    layout.one("Declaration","declaration_text",35,optional=True)
    layout.one("Remarks","notes",32,optional=True)
    layout.signature()
    return layout.finish()


def packing_list(compact):
    layout=Layout("PL","装箱单","PACKING LIST",[69,150,96,75,75,79,75,64,42,72,72,100,70],compact,"3A6479",landscape=True)
    layout.title_row()
    layout.parties("Shipper","seller_name","seller_address","Consignee","consignee","consignee_address")
    layout.two("Packing List No.","packing_list_no","Date","date")
    layout.two("Invoice No.","ci_no","P.O. No.","po_no")
    layout.two("Buyer","buyer_name","Notify Party","notify",optional=True)
    layout.two("Buyer Address","buyer_address","Notify Address","notify_address",height=30,optional=True)
    layout.two("Incoterm","incoterm","Named Place","incoterm_place",optional=True)
    layout.two("Transport","transport","Shipment Date","shipment_date",optional=True)
    layout.two("From","port_of_loading","To","port_of_discharge")
    layout.two("Vessel","vessel","Voyage","voyage",optional=True)
    layout.two("Container No.","container_no","Seal No.","seal_no",optional=True)
    layout.one("Shipping Marks","shipping_marks",28)
    layout.table([("Item No.","sku","short"),("Description of Goods","description","text"),
        ("Specification","specification","text"),("Carton No.","carton_no","short"),("Packing","packing","short"),
        ("Packages","packages","number"),("Qty per Carton","qty_per_carton","number"),("Qty","quantity","number"),
        ("Unit","unit","short"),("N.W. (kg)","net_weight","number"),("G.W. (kg)","gross_weight","number"),
        ("Carton Size","carton_size","short"),("CBM","cbm","number")])
    layout.packing_summary()
    layout.one("Remarks","notes",30,optional=True)
    layout.signature()
    return layout.finish()


def build_builtin_templates():
    return [factory(compact) for factory in (quotation,proforma,sales_contract,commercial_invoice,packing_list)
            for compact in (False,True)]
