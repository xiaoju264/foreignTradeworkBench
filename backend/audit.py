import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .domain import (BANK_FIELDS, NUMBER_FIELDS, NUMERIC_ITEM_FIELDS, decimal_value,
                     document_date, document_number, line_amount, money, quantity_groups, totals)

SKILL_FIELDS = {"seller_name": "seller", "buyer_name": "buyer", "consignee": "consignee", "currency": "currency", "total_amount": "total_amount", "total_quantity": "total_quantity", "total_packages": "packages", "package_type": "package_type", "total_net_weight": "net_weight_kg", "total_gross_weight": "gross_weight_kg", "port_of_loading": "port_of_loading", "port_of_discharge": "port_of_discharge", "incoterm": "incoterm", "incoterm_place": "incoterm_place", "shipping_marks": "shipping_marks", "payment_terms": "payment_terms"}
NUMERIC_TOTALS = {"total_amount","total_quantity","total_packages","total_net_weight","total_gross_weight","total_cbm"}


def _normalized(value):
    return " ".join(str(value or "").casefold().split())


def _missing(value):
    return value is None or (isinstance(value,str) and not value.strip())


def _skill_path():
    configured = os.getenv("TRADE_SKILL_DIR")
    if configured:
        directory = Path(configured)
    else:
        try:
            directory = Path.home() / ".codex" / "skills" / "check-trade-document-consistency"
        except RuntimeError:
            return None
    path = directory / "scripts" / "check_trade_documents.py"
    return path if path.is_file() else None


def _stage_difference(doc_type, other_type):
    return bool(other_type and other_type!=doc_type and ("QT" in {doc_type,other_type} or
        (doc_type in {"SC","PI"} and other_type in {"CI","PL"}) or
        (other_type in {"SC","PI"} and doc_type in {"CI","PL"})))


def _skill_result(case, calculated, doc_type):
    path=_skill_path()
    if not path:
        return None
    fields={**case.get("fields",{}),**{key:format(value.normalize(),"f") for key,value in calculated.items() if value is not None}}
    docs={"当前单证":{dest:fields[src] for src,dest in SKILL_FIELDS.items() if not _missing(fields.get(src))}}
    for i,other in enumerate(case.get("external_documents",[])):
        data=other.get("fields",{})
        if _stage_difference(doc_type,other.get("type")):
            data={k:v for k,v in data.items() if k not in NUMERIC_TOTALS}
        normalized={}
        for src,dest in SKILL_FIELDS.items():
            if _missing(data.get(src)):
                continue
            if src in NUMERIC_TOTALS:
                try:
                    normalized[dest]=format(decimal_value(data[src],other.get("number_style","auto")).normalize(),"f")
                except ValueError:
                    continue
            else:
                normalized[dest]=data[src]
        docs[f"{other.get('name','外部单证')} #{i+1}"]=normalized
    try:
        with tempfile.TemporaryDirectory() as directory:
            payload=Path(directory)/"input.json"
            payload.write_text(json.dumps({"documents":docs},ensure_ascii=False),encoding="utf-8")
            proc=subprocess.run([sys.executable,str(path),str(payload)],capture_output=True,text=True,encoding="utf-8",env={**os.environ,"PYTHONIOENCODING":"utf-8"},timeout=15,check=True)
            return json.loads(proc.stdout)
    except (OSError,subprocess.SubprocessError,json.JSONDecodeError):
        return None


def _compare_items(case,other,doc_type,add):
    own=case.get("items",[])
    external=other.get("items",[])
    if not external:
        if other.get("file_id") or other.get("name"):
            add("warning","items","对照单证未提供可核对的商品明细，请核对原件",other.get("name","外部单证"))
        return
    different_stage=_stage_difference(doc_type,other.get("type"))
    matched=set()
    style=case.get("number_style","auto")
    other_style=other.get("number_style","auto")
    for index,observed in enumerate(external,1):
        sku=_normalized(observed.get("sku"))
        desc=_normalized(observed.get("description"))
        candidates=[(i,item) for i,item in enumerate(own) if i not in matched and sku and _normalized(item.get("sku"))==sku]
        if not candidates and not sku and desc:
            candidates=[(i,item) for i,item in enumerate(own) if i not in matched and _normalized(item.get("description"))==desc]
        source=f"{other.get('name','外部单证')} · 商品 {index}"
        if len(candidates)!=1:
            severity="warning" if different_stage or not sku or len(candidates)>1 else "critical"
            add(severity,"sku","未能唯一匹配对照商品，请核对货号与原文",source,{"货号":observed.get("sku"),"品名":observed.get("description")})
            continue
        row,expected=candidates[0]
        matched.add(row)
        for key in ("description","specification","hs_code","origin","unit","quantity","unit_price","packages","net_weight","gross_weight","cbm","carton_no","packing","qty_per_carton","carton_size"):
            a,b=expected.get(key),observed.get(key)
            if _missing(a) or _missing(b):
                if key in ("hs_code","origin","unit","quantity") and _missing(a)!=_missing(b):
                    add("warning",key,"其中一份单证缺少该商品字段",source,{"当前":a,"外部":b})
                continue
            if key in NUMERIC_ITEM_FIELDS:
                try:
                    equal=decimal_value(a,style)==decimal_value(b,other_style)
                except ValueError:
                    add("critical",key,"商品数值格式需核对",source,{"当前":a,"外部":b})
                    continue
            else:
                equal=_normalized(a)==_normalized(b)
            if equal:
                continue
            severity="warning" if key in {"description","specification","packages","net_weight","gross_weight","cbm","carton_no","packing","qty_per_carton","carton_size"} or (different_stage and key in NUMERIC_ITEM_FIELDS) else "critical"
            add(severity,key,"商品明细与对照单证不同，核对原文及交易阶段",source,{"当前":a,"外部":b})
    if not different_stage and len(matched)<len(own):
        add("warning","items","当前资料存在未匹配到对照单证的商品，请核对是否遗漏",other.get("name","外部单证"))


def audit_case(case, doc_type, template=None, previous=None):
    findings=[]
    def add(severity,field,message,source="当前资料",observed=None):
        findings.append({"severity":severity,"field":field,"message":message,"source":source,"observed":observed})

    fields=case.get("fields",{})
    style=case.get("number_style","auto")
    currency=fields.get("currency")
    bound={c.get("field") for row in (template or {}).get("rows",[]) for c in row.get("cells",[])}
    if not document_number(case,doc_type):
        add("critical",NUMBER_FIELDS.get(doc_type,"invoice_no"),"请填写单证编号或自动编号")
    if not document_date(case,doc_type):
        add("critical","date","请填写单证日期")
    for key,label in [("seller_name","出口商"),("consignee" if doc_type=="PL" and fields.get("consignee") else "buyer_name","收货方" if doc_type=="PL" else "客户")]:
        if _missing(fields.get(key)):
            add("critical",key,f"请填写{label}")
    if doc_type!="PL" and not currency:
        add("critical","currency","请填写结算币种")
    def has_value(key):
        return not _missing(fields.get(key)) or any(not _missing(value) for value in case.get("translations",{}).get(key,{}).values())

    if doc_type in {"QT","PI"}:
        if (not template or "validity" in bound) and not has_value("validity"):
            add("warning","validity","请核对报价或形式发票的有效期")
        if (not template or "lead_time" in bound) and not (has_value("lead_time") or fields.get("etd")):
            add("warning","lead_time","请核对交货周期或预计出运日期")
    if doc_type=="PI" and any(not _missing(fields.get(k)) for k in BANK_FIELDS):
        absent=[label for key,label in (("beneficiary_name","收款人"),("bank_name","收款银行"),("bank_account","账号"),("swift_code","SWIFT/BIC")) if _missing(fields.get(key))]
        if absent:
            add("warning","bank_account","已填写部分收款信息，请确认实际付款所需的 "+ "、".join(absent))
    if doc_type=="SC":
        structured=[("quality_terms","质量要求"),("packing_terms","包装条款"),("delivery_terms","交货条件"),("payment_terms","付款条件"),
                    ("inspection_terms","检验索赔"),("breach_terms","违约责任"),("force_majeure_terms","不可抗力"),("dispute_terms","争议解决")]
        missing=[label for key,label in structured if key in bound and not has_value(key)]
        if missing:
            add("warning","contract_terms","请确认双方约定是否覆盖这些条款："+ "、".join(missing))
        elif not has_value("contract_terms") and not any(has_value(key) for key,_ in structured):
            add("warning","contract_terms","请核对双方约定的合同条款")
    for key,label in (("seller_address","出口商地址"),("buyer_address","买方地址"),("consignee_address","收货人地址")):
        if key in bound and _missing(fields.get(key)) and (key!="consignee_address" or fields.get("consignee")):
            add("warning",key,f"请核对{label}")
    if "incoterm_version" in bound and fields.get("incoterm") and _missing(fields.get("incoterm_version")):
        add("warning","incoterm_version","请确认贸易术语所采用的版本")
    if doc_type=="PL" and "ci_no" in bound and not document_number(case,"CI"):
        add("warning","ci_no","请核对该装箱单对应的商业发票号")
    if doc_type=="PL" and "consignee" in bound and _missing(fields.get("consignee")):
        add("warning","consignee","请确认实际收货人资料")
    if doc_type=="PL" and "shipping_marks" in bound and _missing(fields.get("shipping_marks")):
        add("warning","shipping_marks","请核对货物唛头，无唛头时按实际情况注明")
    carton_ranges=[]
    if fields.get("incoterm") and not fields.get("incoterm_place"):
        add("warning","incoterm_place","贸易术语缺少指定地点")
    if not case.get("items"):
        add("critical","items","请添加至少一项商品")
    for key in ("freight","insurance","discount"):
        try:
            if decimal_value(fields.get(key),style)<0:
                add("critical",key,"费用不能为负")
        except ValueError as exc:
            add("critical",key,str(exc))
    for i,item in enumerate(case.get("items",[]),1):
        source=f"商品第 {i} 行"
        if _missing(item.get("description")):
            add("critical","description","商品品名缺失",source)
        values={}
        for key in NUMERIC_ITEM_FIELDS:
            if _missing(item.get(key)):
                continue
            try:
                values[key]=decimal_value(item[key],style)
                if values[key]<0:
                    add("critical",key,"数值不能为负",source,item.get(key))
            except ValueError as exc:
                add("critical",key,str(exc),source,item.get(key))
        if _missing(item.get("quantity")) or values.get("quantity")==0:
            add("critical","quantity","商品数量未填写或为零",source)
        if _missing(item.get("unit")):
            add("warning","unit","商品计量单位未填写，请核对",source)
        if doc_type!="PL" and _missing(item.get("unit_price")):
            add("critical","unit_price","单价未填写",source)
        logistics=("packages","net_weight","gross_weight","cbm")
        for key in logistics:
            if doc_type=="PL" and (not template or f"item.{key}" in bound or f"total.total_{key}" in bound) and _missing(item.get(key)):
                add("critical" if key!="cbm" else "warning",key,"装箱单缺少此项包装重量或体积数据",source)
        if doc_type=="PL":
            for key,label in (("carton_no","箱号"),("packing","包装形式"),("qty_per_carton","每箱数量"),("carton_size","外箱尺寸")):
                if f"item.{key}" in bound and _missing(item.get(key)) and not (key=="packing" and fields.get("package_type")):
                    add("warning",key,f"请核对{label}",source)
            carton=_normalized(item.get("carton_no"))
            if carton:
                match=re.fullmatch(r"(\d+)\s*(?:[-–—]\s*(\d+))?",carton)
                interval=(int(match.group(1)),int(match.group(2) or match.group(1))) if match else None
                for previous_carton,previous_interval,previous_row in carton_ranges:
                    if carton==previous_carton or interval and previous_interval and max(interval[0],previous_interval[0])<=min(interval[1],previous_interval[1]):
                        add("warning","carton_no",f"与商品第 {previous_row} 行箱号重复或重叠，请核对混装及件数、重量是否重复统计",source)
                        break
                carton_ranges.append((carton,interval,i))
        if doc_type=="CI":
            if "item.net_weight" in bound and _missing(item.get("net_weight")):
                add("warning","net_weight","请核对清关所需的商品净重",source)
            for key in ("hs_code","origin"):
                if (not template or f"item.{key}" in bound) and _missing(item.get(key)):
                    add("warning",key,"商业发票显示此字段，请核对是否需要填写",source)
        if not _missing(item.get("amount")):
            try:
                if money(item["amount"],currency,style)!=line_amount(item,currency,style):
                    add("critical","amount","原始商品金额与数量乘单价不符",source,item["amount"])
            except ValueError as exc:
                add("critical","amount",str(exc),source)
        if values.get("gross_weight",0)<values.get("net_weight",0) and "gross_weight" in values:
            add("critical","gross_weight","毛重低于净重，请复核",source)
        if all(key in values for key in ("qty_per_carton","packages","quantity")) and values["qty_per_carton"]*values["packages"]!=values["quantity"]:
            add("warning","packages","每箱数量乘箱数与总数量不符，请核对尾箱、混装或包装单位",source)
    try:
        calculated=totals(case)
        groups=quantity_groups(case)
        if len(groups)>1:
            add("warning","quantity","商品使用不同计量单位，数量已分单位汇总",observed={k:str(v) for k,v in groups.items()})
        if calculated.get("total_amount") is not None and calculated["total_amount"]<0:
            add("critical","total_amount","折扣等费用导致合计金额为负，请核对")
    except ValueError as exc:
        calculated={}
        add("critical","totals",str(exc))
    if previous:
        old=previous.get("fields",{})
        for key in BANK_FIELDS:
            if _normalized(old.get(key))!=_normalized(fields.get(key)) and (old.get(key) or fields.get(key)):
                add("critical",key,"与上一份正式单证的收款信息不同，请独立核实后确认",observed={"上一版":old.get(key),"当前":fields.get(key)})
    own={**fields,**calculated}
    comparable=set(SKILL_FIELDS)|{"invoice_no","po_no","total_cbm"}
    for other in case.get("external_documents",[]):
        other_fields=other.get("fields",{})
        other_type=other.get("type")
        different_stage=_stage_difference(doc_type,other_type)
        if not _missing(other_fields.get("total_net_weight")) and not _missing(other_fields.get("total_gross_weight")):
            try:
                other_style=other.get("number_style","auto")
                if decimal_value(other_fields["total_net_weight"],other_style)>decimal_value(other_fields["total_gross_weight"],other_style):
                    add("critical","total_gross_weight","外部单证的毛重低于净重",other.get("name","外部单证"))
            except ValueError:
                pass
        for key,observed in other_fields.items():
            expected=own.get(key)
            if key not in comparable or _missing(expected) or _missing(observed):
                continue
            if key=="invoice_no":
                if other_type and other_type!=doc_type:
                    continue
                expected=document_number(case,doc_type)
            if key in NUMERIC_TOTALS:
                try:
                    equal=decimal_value(expected,style)==decimal_value(observed,other.get("number_style","auto"))
                except ValueError:
                    add("warning",key,"外部数字格式需要人工核对",other.get("name","外部单证"),observed)
                    continue
            else:
                equal=_normalized(expected)==_normalized(observed)
            if not equal:
                severity="critical" if key in {"invoice_no","currency","total_amount","total_quantity","buyer_name","seller_name","consignee"} else "warning"
                if different_stage and key in NUMERIC_TOTALS:
                    severity="warning"
                add(severity,key,"业务阶段可能存在差异，请核对" if different_stage and key in NUMERIC_TOTALS else "与外部单证字段不一致，请核对",other.get("name","外部单证"),{"当前":str(expected),"外部":str(observed)})
        _compare_items(case,other,doc_type,add)
    skill=_skill_result(case,calculated,doc_type) if calculated else None
    if skill:
        reverse={destination:source for source,destination in SKILL_FIELDS.items()}
        for finding in skill.get("findings",[]):
            key=reverse.get(finding.get("field"),finding.get("field","document"))
            severity=finding.get("severity","warning")
            observed=finding.get("observed") or {}
            if finding.get("type")=="conflict" and key in NUMERIC_TOTALS:
                try:
                    if len({decimal_value(value) for value in observed.values()})<=1:
                        continue
                except ValueError:
                    pass
            same=[f for f in findings if f["field"]==key]
            if same and finding.get("type")=="conflict":
                if severity=="critical" and not any("业务阶段" in f["message"] for f in same):
                    for f in same:
                        f["severity"]="critical"
                continue
            if finding.get("type")=="internal_error" and key=="total_net_weight" and any(f["field"]=="gross_weight" for f in findings):
                continue
            add(severity,key,finding.get("action","请核对相关单证"),finding.get("document","一致性预审 Skill"),observed)
    critical=sum(f["severity"]=="critical" for f in findings)
    return {"status":"hold" if critical else "review" if findings else "pass","findings":findings,"critical":critical,"warning":len(findings)-critical,"skill":skill,"skill_available":skill is not None}
