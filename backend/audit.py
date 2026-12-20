import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .domain import NUMERIC_ITEM_FIELDS, decimal_value, line_amount, money, totals

SKILL_FIELDS = {"seller_name": "seller", "buyer_name": "buyer", "consignee": "consignee", "currency": "currency", "total_amount": "total_amount", "total_quantity": "total_quantity", "total_packages": "packages", "package_type": "package_type", "total_net_weight": "net_weight_kg", "total_gross_weight": "gross_weight_kg", "port_of_loading": "port_of_loading", "port_of_discharge": "port_of_discharge", "incoterm": "incoterm", "incoterm_place": "incoterm_place", "shipping_marks": "shipping_marks", "payment_terms": "payment_terms"}


def _normalized(value):
    return " ".join(str(value or "").casefold().split())


def _skill_path():
    configured = os.getenv("TRADE_SKILL_DIR")
    directory = Path(configured) if configured else Path.home() / ".codex" / "skills" / "check-trade-document-consistency"
    path = directory / "scripts" / "check_trade_documents.py"
    return path if path.is_file() else None


def _stage_difference(doc_type, other_type):
    return bool(other_type and other_type != doc_type and
                ("QT" in {doc_type, other_type} or
                 (doc_type in {"SC", "PI"} and other_type in {"CI", "PL"}) or
                 (other_type in {"SC", "PI"} and doc_type in {"CI", "PL"})))


def _skill_result(case, calculated, doc_type):
    path = _skill_path()
    if not path:
        return None
    fields = {**case.get("fields", {}), **{key: float(value) for key, value in calculated.items()}}
    docs = {"当前单证": {dest: fields[src] for src, dest in SKILL_FIELDS.items() if fields.get(src) not in (None, "")}}
    for i, other in enumerate(case.get("external_documents", [])):
        data = other.get("fields", {})
        if _stage_difference(doc_type, other.get("type")):
            data = {k: v for k, v in data.items() if k not in {"total_amount", "total_quantity", "total_packages", "total_net_weight", "total_gross_weight", "total_cbm"}}
        docs[f"{other.get('name', '外部单证')} #{i + 1}"] = {dest: data[src] for src, dest in SKILL_FIELDS.items() if data.get(src) not in (None, "")}
    try:
        with tempfile.TemporaryDirectory() as directory:
            payload = Path(directory) / "input.json"
            payload.write_text(json.dumps({"documents": docs}, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(path), str(payload)], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=15, check=True)
            return json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def audit_case(case, doc_type):
    findings = []

    def add(severity, field, message, source="当前资料", observed=None):
        findings.append({"severity": severity, "field": field, "message": message, "source": source, "observed": observed})

    fields = case.get("fields", {})
    required = [("invoice_no", "单证编号"), ("seller_name", "出口商"), ("buyer_name", "客户"), ("date", "单证日期")]
    if doc_type in ("QT", "SC"):
        required[0] = ("quote_no" if doc_type == "QT" else "contract_no", "单证编号")
    if doc_type == "QT":
        if not fields.get("validity"):
            add("warning", "validity", "请核对报价有效期")
        if not fields.get("lead_time"):
            add("warning", "lead_time", "请核对交货周期")
    if doc_type == "SC" and not fields.get("contract_terms"):
        add("warning", "contract_terms", "请核对双方约定的合同条款")
    if doc_type == 'PL':
        required[0] = ('packing_list_no' if fields.get('packing_list_no') else 'invoice_no','单证编号')
        required[2] = ('consignee' if fields.get('consignee') else 'buyer_name','收货方')
    for field, display in required:
        if not fields.get(field):
            add("critical", field, f"请填写{display}")
    if not fields.get("currency") and doc_type != "PL":
        add("critical", "currency", "请填写结算币种")
    if fields.get("incoterm") and not fields.get("incoterm_place"):
        add("warning", "incoterm_place", "贸易术语缺少指定地点")
    if not case.get("items"):
        add("critical", "items", "请添加至少一项商品")
    for i, item in enumerate(case.get("items", []), 1):
        source = f"商品第 {i} 行"
        if not item.get("description"):
            add("critical", "description", "商品品名缺失", source)
        for key in NUMERIC_ITEM_FIELDS:
            try:
                if decimal_value(item.get(key)) < 0:
                    add("critical", key, "数值不能为负", source, item.get(key))
            except ValueError:
                add("critical", key, "数值格式错误", source, item.get(key))
        if item.get("amount") not in (None, ""):
            try:
                money(item["amount"])
            except ValueError:
                add("critical", "amount", "原始商品金额格式错误", source, item["amount"])
        try:
            if item.get("quantity") in (None, "") or decimal_value(item.get("quantity")) == 0:
                add("warning", "quantity", "请核对商品数量", source)
            if doc_type != "PL" and item.get("unit_price") in (None, ""):
                add("critical", "unit_price", "单价未填写", source)
            if item.get("amount") not in (None, "") and money(item["amount"]) != line_amount(item):
                add("critical", "amount", "原始商品金额与数量乘单价不符", source, item["amount"])
            net, gross = item.get("net_weight"), item.get("gross_weight")
            if net not in (None, "") and gross not in (None, "") and decimal_value(net) > decimal_value(gross):
                add("critical", "gross_weight", "毛重低于净重，请复核", source, {"net_weight": net, "gross_weight": gross})
        except ValueError:
            pass
    try:
        calculated = totals(case)
    except ValueError:
        calculated = {}
        add("critical", "totals", "部分数字无法计算，请修改后重试")
    own = {**fields, **calculated}
    comparable = set(SKILL_FIELDS) | {"invoice_no", "po_no", "total_cbm"}
    numeric = {"total_amount", "total_quantity", "total_packages", "total_net_weight", "total_gross_weight", "total_cbm"}
    for other in case.get("external_documents", []):
        other_fields = other.get("fields", {})
        try:
            net, gross = other_fields.get("total_net_weight"), other_fields.get("total_gross_weight")
            if net not in (None, "") and gross not in (None, "") and decimal_value(net) > decimal_value(gross):
                add("critical", "gross_weight", "外部单证毛重低于净重", other.get("name", "外部单证"), {"净重": net, "毛重": gross})
        except ValueError:
            pass
        for key, observed in other.get("fields", {}).items():
            expected = own.get(key)
            if key not in comparable or expected in (None, "") or observed in (None, ""):
                continue
            other_type = other.get("type")
            if other_type and other_type != doc_type and key == "invoice_no":
                continue
            different_stage = _stage_difference(doc_type, other_type)
            if key in numeric:
                try:
                    equal = decimal_value(expected) == decimal_value(observed)
                except ValueError:
                    equal = _normalized(expected) == _normalized(observed)
            else:
                equal = _normalized(expected) == _normalized(observed)
            if not equal:
                severity = "critical" if key in {"invoice_no", "currency", "total_amount", "total_quantity", "buyer_name", "seller_name", "consignee"} else "warning"
                if different_stage and key in numeric:
                    severity = "warning"
                add(severity, key, "业务阶段可能存在差异，请核对" if different_stage and key in numeric else "与外部单证字段不一致，请核对", other.get("name", "外部单证"), {"当前": str(expected), "外部": str(observed)})
    skill = _skill_result(case, calculated, doc_type) if calculated else None
    if skill:
        reverse = {destination: source for source, destination in SKILL_FIELDS.items()}
        for finding in skill.get("findings", []):
            field = reverse.get(finding.get("field"), finding.get("field", "document"))
            severity = finding.get("severity", "warning")
            observed = finding.get("observed") or {}
            if finding.get("type") == "conflict" and field in numeric:
                try:
                    if len({decimal_value(value) for value in observed.values()}) <= 1:
                        continue
                except ValueError:
                    pass
            same = [f for f in findings if f["field"] == field]
            if same and finding.get("type") == "conflict":
                if severity == "critical":
                    for f in same:
                        f["severity"] = "critical"
                continue
            if finding.get("type") == "internal_error" and field == "total_net_weight" and any(f["field"] == "gross_weight" for f in findings):
                continue
            add(severity, field, finding.get("action", "请核对相关单证"), finding.get("document", "一致性预审 Skill"), observed)
    critical = sum(f["severity"] == "critical" for f in findings)
    return {"status": "hold" if critical else "review" if findings else "pass", "findings": findings, "critical": critical, "warning": len(findings) - critical, "skill": skill, "skill_available": skill is not None}
