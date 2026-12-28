"""Extract printed laboratory results for review, without clinical default ranges."""

import re
from decimal import Decimal
from unicodedata import normalize

from app.services.report_files import ReportError

# The first alias is the display name. Monitoring also uses the lipid aliases.
LABELS = {
    "GLU": (
        "空腹血糖",
        "空腹葡萄糖",
        "空腹血浆葡萄糖",
        "空腹血清葡萄糖",
        "FBG",
        "FPG",
        "FBS",
    ),
    "GLUC": (
        "葡萄糖",
        "血糖",
        "血清葡萄糖",
        "血浆葡萄糖",
        "血葡萄糖",
        "GLU",
        "GLUC",
        "GLUCOSE",
    ),
    "RPG": ("随机血糖", "随机葡萄糖", "随机血浆葡萄糖", "RPG", "RBG"),
    "PPG": (
        "餐后2小时血糖",
        "餐后2小时葡萄糖",
        "餐后2h血糖",
        "餐后两小时血糖",
        "2hPG",
        "2hPPG",
    ),
    "POST": ("餐后血糖", "餐后葡萄糖", "PPG", "PBG"),
    "HBA1C": (
        "糖化血红蛋白",
        "糖化血红蛋白A1c",
        "糖化血色素",
        "HbA1c",
        "A1C",
        "GHbA1c",
    ),
    "TC": ("总胆固醇", "血清总胆固醇", "TC", "CHOL", "TCHO", "T-CHO", "TCH", "T-CHOL"),
    "TG": ("甘油三酯", "甘油三脂", "三酰甘油", "血清甘油三酯", "TG", "TRIG"),
    "LDL-C": ("低密度脂蛋白胆固醇", "低密度脂蛋白", "LDL-C", "LDLC", "LDL", "LDL-CHO"),
    "HDL-C": ("高密度脂蛋白胆固醇", "高密度脂蛋白", "HDL-C", "HDLC", "HDL", "HDL-CHO"),
    "NON-HDL-C": ("非高密度脂蛋白胆固醇", "非高密度脂蛋白", "NON-HDL-C", "NON-HDLC"),
    "APOA1": ("载脂蛋白A1", "载脂蛋白AⅠ", "APOA1", "APO-A1"),
    "APOB": ("载脂蛋白B", "APOB", "APO-B"),
    "LPA": ("脂蛋白(a)", "脂蛋白a", "Lp(a)"),
    "SBP": ("收缩压", "高压", "SBP"),
    "DBP": ("舒张压", "低压", "DBP"),
    "BP": ("血压", "BP"),
    "UA": ("尿酸", "血尿酸", "血清尿酸", "UA", "SUA", "URIC", "URIC ACID"),
    "CREA": ("肌酐", "血肌酐", "血清肌酐", "CREA", "CRE", "Cr", "SCr", "CREAT"),
    "BUN": ("尿素氮", "血尿素氮", "BUN"),
    "UREA": ("尿素", "血尿素", "UREA"),
    "EGFR": ("估算肾小球滤过率", "肾小球滤过率", "估算肾小球过滤率", "eGFR"),
    "CYSC": ("胱抑素C", "胱蛋白酶抑制剂C", "CysC", "Cys-C"),
    "UACR": ("尿白蛋白/肌酐比值", "尿微量白蛋白/肌酐比值", "尿白蛋白肌酐比", "UACR"),
    "ALT": (
        "丙氨酸氨基转移酶",
        "丙氨酸转氨酶",
        "谷丙转氨酶",
        "谷丙转氨酵素",
        "ALT",
        "GPT",
        "SGPT",
    ),
    "AST": (
        "天门冬氨酸氨基转移酶",
        "天冬氨酸氨基转移酶",
        "谷草转氨酶",
        "AST",
        "GOT",
        "SGOT",
    ),
    "GGT": (
        "γ-谷氨酰转移酶",
        "γ-谷氨酰基转移酶",
        "γ-谷氨酰转肽酶",
        "谷氨酰转肽酶",
        "谷氨酰转移酶",
        "谷氨酰基转移酶",
        "GGT",
        "γ-GT",
        "γGT",
        "G-GT",
    ),
    "ALP": ("碱性磷酸酶", "ALP", "AKP"),
    "TBIL": ("总胆红素", "血清总胆红素", "TBIL", "T-BIL"),
    "DBIL": ("直接胆红素", "结合胆红素", "DBIL", "D-BIL"),
    "IBIL": ("间接胆红素", "非结合胆红素", "IBIL", "I-BIL"),
    "TP": ("总蛋白", "血清总蛋白", "TP"),
    "ALB": ("白蛋白", "白朊", "血清白蛋白", "ALB"),
    "GLOB": ("球蛋白", "GLOB", "GLB"),
    "A/G": ("白蛋白/球蛋白", "白球比", "白球比例", "A/G", "ALB/GLB"),
    "WBC": ("白细胞计数", "白细胞", "白血球计数", "WBC"),
    "RBC": ("红细胞计数", "红细胞", "红血球计数", "RBC"),
    "HGB": ("血红蛋白", "血红蛋白浓度", "血色素", "HGB", "Hb"),
    "PLT": ("血小板计数", "血小板", "PLT"),
    "HCT": ("红细胞压积", "红细胞比容", "血细胞比容", "HCT"),
    "MCV": ("平均红细胞体积", "红细胞平均体积", "MCV"),
    "MCH": ("平均红细胞血红蛋白量", "平均血红蛋白量", "MCH"),
    "MCHC": ("平均红细胞血红蛋白浓度", "平均血红蛋白浓度", "MCHC"),
    "MPV": ("平均血小板体积", "血小板平均体积", "MPV"),
    "RDW-CV": ("红细胞分布宽度变异系数", "RDW-CV"),
    "RDW-SD": ("红细胞分布宽度标准差", "RDW-SD"),
    "RDW": ("红细胞分布宽度", "RDW"),
    "PDW": ("血小板分布宽度", "PDW"),
    "PCT": ("血小板压积", "血小板比容"),
}
for _prefix, _name, _short in (
    ("NEUT", "中性粒细胞", "NEU"),
    ("LYM", "淋巴细胞", "LYMPH"),
    ("MONO", "单核细胞", "MON"),
    ("EOS", "嗜酸性粒细胞", "EO"),
    ("BASO", "嗜碱性粒细胞", "BAS"),
):
    LABELS[_prefix + "#"] = (
        _name + "计数",
        _name + "绝对值",
        _prefix + "#",
        _short + "#",
    )
    LABELS[_prefix + "%"] = (
        _name + "百分比",
        _name + "百分率",
        _name + "比率",
        _prefix + "%",
        _short + "%",
    )
    LABELS[_prefix] = (_name, _prefix, _short)

CODES = {
    normalize("NFKC", name).upper(): code
    for code, names in LABELS.items()
    for name in names
}
LABEL = re.compile(
    r"(?<![a-zA-Z\u4e00-\u9fff])("
    + "|".join(re.escape(name) for name in sorted(CODES, key=len, reverse=True))
    + r")(?![a-zA-Z])",
    re.I,
)
NUM = r"\d{1,6}(?:\.\d{1,6})?(?![\d.])"
BOUND = rf"(?:[<>]=?|[≤≥])\s*{NUM}"
RANGE = rf"(?:{NUM}\s*[-~至–—]\s*<?\s*{NUM}|[\[(]\s*{NUM}\s*,\s*{NUM}\s*[\])]|{BOUND})"
UNIT = (
    r"(?:[x×*]?\s*10\s*\^?\s*(?:12|9|6)\s*/\s*[lL]"
    r"|ml\s*/\s*min(?:\s*/\s*\(?1\.73\s*m\^?2\)?)?"
    r"|(?:mmol|[μu]mol|nmol|mol|mg|[μu]g|ng|g|i?u|l)\s*/\s*(?:dl|ml|l|mol|g|mmol)"
    r"|mmHg|kPa|fL|pg|%|毫摩尔/升|微摩尔/升|毫米汞柱)"
)
REFERENCE = (
    r"(?:参考(?:值范围|值|范围|区间|限)?|正常(?:范围|值)|ref(?:erence)?(?: range)?)"
)
TOKEN = re.compile(
    rf"(?P<unit>{UNIT})|(?P<ref>{REFERENCE})|(?P<result>检测结果|检验结果|测定值|结果|实测值|result)"
    rf"|(?P<interval>{RANGE})|(?P<number>{NUM})"
    r"|(?P<flag>偏高|偏低|升高|降低|正常|异常|↑|↓|高于|低于|[HL](?![a-z]))"
    r"|(?P<sep>单位|[\s:;=|()\[\]，]+)",
    re.I,
)
FLAGS = {
    "high": {"↑", "偏高", "升高", "高于", "H"},
    "low": {"↓", "偏低", "降低", "低于", "L"},
    "normal": {"正常"},
    "abnormal": {"异常"},
}
PRESSURE = re.compile(
    r"[:( ]*(?:(mmHg|kPa|毫米汞柱)[) :]+)?(\d{2,3})\s*/\s*(\d{2,3})(?![\d./])\s*(mmHg|kPa|毫米汞柱)?",
    re.I,
)


def _status(value, flags, interval):
    evidence = {key for key, symbols in FLAGS.items() if flags & symbols}
    if interval:
        limits = [Decimal(s) for s in re.findall(NUM, interval)]
        val = Decimal(value)
        if len(limits) == 2:
            lower, upper = limits
            if lower >= upper:
                return "unknown"
            if val < lower or val == lower and interval.startswith("("):
                evidence.add("low")
            elif (
                val > upper
                or val == upper
                and ("<" in interval or interval.endswith(")"))
            ):
                evidence.add("high")
            else:
                evidence.add("normal")
        else:
            bound = limits[0]
            strict = interval[0] in "<>" and "=" not in interval
            if interval[0] in "<≤":
                evidence.add(
                    "high" if val > bound or val == bound and strict else "normal"
                )
            else:
                evidence.add(
                    "low" if val < bound or val == bound and strict else "normal"
                )
    return evidence.pop() if len(evidence) == 1 else "unknown"


def _row(code, value, unit, flags=(), interval=None):
    status = _status(value, set(flags), interval)
    return {
        "indicator_code": {"GLUC": "GLU", "POST": "PPG"}.get(code, code),
        "indicator_name": LABELS[code][0],
        "value": value,
        "unit": unit,
        "reference_range": interval,
        "status": status,
        "risk_level": "low" if status in ("normal", "unknown") else "medium",
    }


def _tokens(tail):
    """Consume whole cells. Never search past unrelated words for a number."""
    pos = 0
    while pos < len(tail):
        match = TOKEN.match(tail, pos)
        if not match:
            yield "other", tail[pos:]
            return
        pos = match.end()
        if match.lastgroup != "sep":
            yield match.lastgroup, re.sub(r"\s+", "", match[0])


def _parse(code, tail):
    if code == "BP":
        match = PRESSURE.match(tail)
        if match:
            first, systolic, diastolic, last = match.groups()
            yield _row("SBP", systolic, last or first)
            yield _row("DBP", diastolic, last or first)
        return

    value = unit = interval = None
    flags = set()
    context = None
    for kind, cell in _tokens(tail):
        if kind in ("ref", "result"):
            context = kind
        elif kind == "interval":
            if interval or context == "result":
                return
            interval = cell
            context = None
        elif kind == "number":
            # More than one unlabelled scalar can be a row ID or a previous value.
            if value or context == "ref" or len(cell.split(".")[0]) > 4:
                return
            value = cell
            context = None
        elif kind == "unit":
            if unit and unit.lower() != cell.lower():
                return
            unit = cell
        elif kind == "flag":
            flags.add(cell.upper())
        elif kind == "other":
            if not value or re.match(r"[-~至/.,\d:<>≥≤]|[a-zA-Z]", cell):
                return
            break
    if value:
        yield _row(code, value, unit, flags, interval)


def _labels(line):
    """Collapse adjacent Chinese names and their printed abbreviations."""
    labels = []
    for match in LABEL.finditer(line):
        code = CODES[match[0].upper()]
        if labels:
            start, end, previous = labels[-1]
            gap = line[end : match.start()].strip()
            if gap in ("", "(", "|", "/", ":"):
                if (
                    previous == code
                    or code == "GLUC"
                    and previous in ("GLU", "POST", "PPG", "RPG")
                ):
                    labels[-1] = start, match.end(), previous
                    continue
                if previous == "GLUC" and code in ("GLU", "POST", "PPG", "RPG"):
                    labels[-1] = start, match.end(), code
                    continue
        labels.append((match.start(), match.end(), code))
    return labels


def _lines(text):
    # Preserve line boundaries; only a complete sequence of table cells may
    # continue a row. Blank lines, headings and unrelated fields end it.
    pending = ""
    for raw in normalize("NFKC", text).splitlines():
        line = raw.strip().replace("−", "-").replace("～", "~").replace("〜", "~")
        line = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", line)
        line = re.sub(r"\b(HDL|LDL)\s*-?\s*C\b", r"\1-C", line, flags=re.I)
        if (
            pending
            and line
            and len(pending) + len(line) < 1024
            and not LABEL.search(line)
        ):
            cells = list(_tokens(line))
            if cells and not any(kind == "other" for kind, _ in cells):
                pending += " " + line
                continue
        if pending:
            yield pending
        pending = line if LABEL.search(line) else ""
    if pending:
        yield pending


def extract_indicators(text):
    results = []
    for line in _lines(text):
        labels = _labels(line)
        for i, (start, end, code) in enumerate(labels):
            stop = labels[i + 1][0] if i + 1 < len(labels) else len(line)
            tail = line[end:stop].strip()
            if i + 1 < len(labels):
                tail = re.sub(r"\s+\d{1,3}[.、)]$", "", tail)
            if re.search(r"(?:参考(?:值|范围|区间)?|编号|序号)\s*:?\s*$", line[:start]):
                continue
            results.extend(_parse(code, tail))
            if len(results) > 100:
                raise ReportError("提取结果超过 100 项，请拆分上传或手动录入")
    if not results:
        raise ReportError("未提取到可核对的指标，请手动录入")
    return results


def validate_items(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ReportError("请提供 1 至 100 项指标")
    cleaned = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ReportError(f"第 {i} 项应为对象")
        row = {}
        for field, limit in (
            ("indicator_name", 100),
            ("indicator_code", 50),
            ("unit", 30),
            ("reference_range", 100),
        ):
            raw = item.get(field)
            if raw is None:
                raw = ""
            if (
                not isinstance(raw, str)
                or len(raw.strip()) > limit
                or re.search(r"[\x00-\x1f]", raw)
            ):
                raise ReportError(f"第 {i} 项 {field} 格式错误或过长")
            row[field] = raw.strip() or None
        value = str(item.get("value", "")).strip()
        if not row["indicator_name"] or not re.fullmatch(
            r"(?:[<>]=?|[≤≥])?-?\d{1,12}(?:\.\d{1,12})?|阴性|阳性|弱阳性|[+]{1,4}|-",
            value,
        ):
            raise ReportError(f"第 {i} 项需填写指标名称和有效数值或定性结果")
        status = item.get("status", item.get("result_status", "unknown"))
        risk = item.get("risk_level", "low")
        if status not in (
            "normal",
            "high",
            "low",
            "abnormal",
            "unknown",
        ) or risk not in (
            "low",
            "medium",
            "high",
        ):
            raise ReportError(f"第 {i} 项状态或风险等级无效")
        interval = (row["reference_range"] or "").strip()
        if re.fullmatch(NUM, value) and re.fullmatch(RANGE, interval):
            status = _status(value, set(), interval)
            risk = (
                "low"
                if status in ("unknown", "normal")
                else "high"
                if risk == "high"
                else "medium"
            )
        elif status == "unknown":
            risk = "low"
        cleaned.append(dict(row, value=value, status=status, risk_level=risk))
    return cleaned
