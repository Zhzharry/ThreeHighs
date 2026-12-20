"""Extract only labelled results. Never supply reference intervals from a template."""

import re
from decimal import Decimal
from unicodedata import normalize

from app.services.report_files import ReportError

LABELS = {
    "GLU": ("空腹血糖", "空腹葡萄糖", "FBG", "FPG"),
    "GLUC": ("葡萄糖", "血糖", "GLU", "GLUC", "GLUCOSE"),
    "PPG": ("餐后2小时血糖", "餐后血糖", "2hPG"),
    "HBA1C": ("糖化血红蛋白", "HbA1c"),
    "TC": ("总胆固醇", "TC", "CHOL"),
    "TG": ("甘油三酯", "甘油三脂", "TG"),
    "LDL-C": ("低密度脂蛋白胆固醇", "低密度脂蛋白", "LDL-C", "LDL"),
    "HDL-C": ("高密度脂蛋白胆固醇", "高密度脂蛋白", "HDL-C", "HDL"),
    "UA": ("尿酸", "UA"),
    "SBP": ("收缩压", "SBP"),
    "DBP": ("舒张压", "DBP"),
}
CODES = {label.upper(): code for code, labels in LABELS.items() for label in labels}
LABEL = re.compile(
    r"(?<![a-zA-Z\u4e00-\u9fff])("
    + "|".join(sorted(CODES, key=len, reverse=True))
    + r")(?![a-zA-Z])",
    re.I,
)
NUM = r"\d{1,6}(?:\.\d{1,6})?"
FLAG = r"(?:↑|↓|偏高|偏低|[HL]\b)"
UNIT = r"(?:mmol/L|mg/dL|[μu]mol/L|mmHg|%)"
INTERVAL = rf"(?:{NUM}\s*[-~至–—]\s*{NUM}|(?:[<>]=?|[≤≥])\s*{NUM})"
RESULT = re.compile(
    rf"^\s*(?:\([A-Z0-9-]+\))?\s*[:=]?\s*({FLAG})?\s*({NUM})(?![.\d,/]|\s*[-~至–—])"
    rf"\s*({FLAG})?\s*({UNIT})?\s*({FLAG})?",
    re.I,
)
REFERENCE = re.compile(rf"^\s*(?:参考(?:值|范围|区间)?\s*:?)?\s*[\[(]?\s*({INTERVAL})", re.I)
PRESSURE = re.compile(
    r"(?<![\u4e00-\u9fffA-Za-z])(?:血压|BP)\s*:?\s*(\d{2,3})\s*/\s*(\d{2,3})(?![\d.])\s*(mmHg)?",
    re.I,
)


def _status(value, flag, interval):
    if flag:
        return "high" if flag.upper() in ("↑", "偏高", "H") else "low"
    numbers = [Decimal(s) for s in re.findall(NUM, interval or "")]
    val = Decimal(value)
    if len(numbers) == 2:
        if val < numbers[0]:
            return "low"
        if val > numbers[1]:
            return "high"
    elif numbers:
        bound = numbers[0]
        if interval.startswith(("<", "≤")) and (
            val > bound or val == bound and interval.startswith("<") and "=" not in interval
        ):
            return "high"
        if interval.startswith((">", "≥")) and (
            val < bound or val == bound and interval.startswith(">") and "=" not in interval
        ):
            return "low"
    return "normal" if numbers else "unknown"


def extract_indicators(text):
    results = []

    def add(code, value, unit, flag=None, interval=None):
        status = _status(value, flag, interval)
        results.append(
            {
                "indicator_code": "GLU" if code == "GLUC" else code,
                "indicator_name": LABELS[code][0],
                "value": value,
                "unit": unit,
                "reference_range": interval,
                "status": status,
                "risk_level": "low" if status in ("normal", "unknown") else "medium",
            }
        )

    for line in normalize("NFKC", text).splitlines():
        for systolic, diastolic, unit in PRESSURE.findall(line):
            add("SBP", systolic, unit or None)
            add("DBP", diastolic, unit or None)
        labels = [m for m in LABEL.finditer(line) if not line[: m.start()].endswith("(")]
        for idx, label in enumerate(labels):
            end = labels[idx + 1].start() if idx + 1 < len(labels) else len(line)
            tail = line[label.end() : end]
            match = RESULT.match(tail)
            if not match:
                continue
            first, value, second, unit, third = match.groups()
            rest = tail[match.end() :]
            ref = REFERENCE.match(rest)
            if not ref and not unit and rest and rest[0].isalpha():
                continue
            add(
                CODES[label[1].upper()],
                value,
                unit,
                first or second or third,
                ref[1] if ref else None,
            )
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
            r"(?:[<>]=?|[≤≥])?-?\d{1,12}(?:\.\d{1,12})?|阴性|阳性|弱阳性|[+]{1,4}|-", value
        ):
            raise ReportError(f"第 {i} 项需填写指标名称和有效数值或定性结果")
        status = item.get("status", item.get("result_status", "unknown"))
        risk = item.get("risk_level", "low")
        if status not in ("normal", "high", "low", "abnormal", "unknown") or risk not in (
            "low",
            "medium",
            "high",
        ):
            raise ReportError(f"第 {i} 项状态或风险等级无效")
        cleaned.append(dict(row, value=value, status=status, risk_level=risk))
    return cleaned
