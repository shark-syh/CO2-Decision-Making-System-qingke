"""协议解析与校验：全项目唯一的 CSV 入口。

对应 ``docs/protocol-v1.0.md``（v1.0 冻结）。解析器"宽进严出"：
容忍 BOM、CRLF、未知 ``#`` 行、开机半行；对数据行严格按 R1–R12 判定。

设计约束：

- 纯标准库，不 import UI / 串口，方便在 pytest 与 ``--check`` 里复用。
- 空值是 ``None``，不是 0；判错的字段也置 ``None``，绝不把 0 当读数传下去。
- 每条问题都带规则号，B 拿到报告能直接定位到协议条款。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Literal

FIELDS: tuple[str, ...] = ("ts", "co2_ppm", "temp_c", "rh_pct", "seq")

# 串口参数：软件只读，所以只声明读侧需要的三个
BAUDRATE = 115200
BYTESIZE = 8
PARITY = "N"
STOPBITS = 1

SAMPLE_PERIOD_S = 60
STALE_AFTER_S = 90.0

TS_FORMAT = "%Y-%m-%d %H:%M:%S"
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
TEMP_RE = re.compile(r"^-?\d+\.\d$")
RH_RE = re.compile(r"^\d+\.\d$")
INT_RE = re.compile(r"^\d+$")
CSV_NAME_RE = re.compile(r"^(\d{8})(?:[._-].*)?\.csv$", re.IGNORECASE)

CO2_MIN, CO2_MAX = 400, 5000
TEMP_MIN, TEMP_MAX = -20.0, 50.0
RH_MIN, RH_MAX = 0.0, 100.0

ERROR = "ERROR"
WARN = "WARN"

Kind = Literal["blank", "comment", "data"]


@dataclass(frozen=True)
class Issue:
    """一条校验问题。``rule`` 对应协议 R1–R12。"""

    rule: str
    level: str
    message: str
    line_no: int = 0
    raw: str = ""

    @property
    def is_error(self) -> bool:
        return self.level == ERROR


@dataclass(frozen=True)
class Sample:
    """一条合法数据行。读不到的字段是 ``None``，不是 0。"""

    ts: datetime
    seq: int
    co2_ppm: int | None = None
    temp_c: float | None = None
    rh_pct: float | None = None
    line_no: int = 0

    def formatted(self) -> str:
        """按协议格式化成一行 CSV（用于测试、模拟器、镜像日志）。"""
        co2 = "" if self.co2_ppm is None else str(self.co2_ppm)
        temp = "" if self.temp_c is None else f"{self.temp_c:.1f}"
        rh = "" if self.rh_pct is None else f"{self.rh_pct:.1f}"
        return f"{self.ts.strftime(TS_FORMAT)},{co2},{temp},{rh},{self.seq}"


@dataclass
class ParsedLine:
    kind: Kind
    raw: str
    line_no: int = 0
    sample: Sample | None = None
    issues: list[Issue] = field(default_factory=list)

    @property
    def has_error(self) -> bool:
        return any(issue.is_error for issue in self.issues)

    @property
    def is_boot(self) -> bool:
        return self.kind == "comment" and self.raw.startswith("# fw=")


def _clip(text: str, limit: int = 120) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def parse_line(line: str, line_no: int = 0) -> ParsedLine:
    """解析一行原始文本（不管来自串口还是文件）。

    - 空行 → ``blank``
    - ``#`` 开头 → ``comment``（内容不解析，交给上层看 ``is_boot`` / ERR）
    - 其余 → ``data``；字段数或时间戳/seq 不合法时 ``sample is None``
    """
    raw = line.rstrip("\r\n")
    issues: list[Issue] = []

    if raw.startswith("\ufeff"):
        raw = raw[1:]
        issues.append(Issue("R10", WARN, "行首有 UTF-8 BOM", line_no, _clip(raw)))

    if not raw.strip():
        return ParsedLine("blank", raw, line_no, issues=issues)
    if raw.startswith("#"):
        return ParsedLine("comment", raw, line_no, issues=issues)

    if '"' in raw:
        issues.append(Issue("R10", ERROR, "数据行出现引号", line_no, _clip(raw)))
    non_ascii = [ch for ch in raw if ord(ch) > 126]
    if non_ascii:
        sample_chars = "".join(sorted(set(non_ascii)))[:10]
        issues.append(Issue("R10", ERROR, f"数据行含非 ASCII 字符 {sample_chars!r}", line_no, _clip(raw)))

    fields = raw.split(",")
    if len(fields) != len(FIELDS):
        issues.append(Issue("R1", ERROR, f"字段数 {len(fields)}，应为 5", line_no, _clip(raw)))
        return ParsedLine("data", raw, line_no, issues=issues)

    for index, value in enumerate(fields[1:], start=1):
        if " " in value:
            issues.append(Issue("R10", WARN, f"字段 {FIELDS[index]} 含空格", line_no, _clip(raw)))

    ts = _parse_ts(fields[0], line_no, raw, issues)
    co2 = _parse_co2(fields[1], line_no, raw, issues)
    temp = _parse_temp(fields[2], line_no, raw, issues)
    rh = _parse_rh(fields[3], line_no, raw, issues)
    seq = _parse_seq(fields[4], line_no, raw, issues)

    sample = None
    if ts is not None and seq is not None:
        sample = Sample(ts=ts, seq=seq, co2_ppm=co2, temp_c=temp, rh_pct=rh, line_no=line_no)
    return ParsedLine("data", raw, line_no, sample=sample, issues=issues)


def _parse_ts(value: str, line_no: int, raw: str, issues: list[Issue]) -> datetime | None:
    if not TS_RE.match(value):
        issues.append(Issue("R2", ERROR, f"时间戳格式错: {value!r}", line_no, _clip(raw)))
        return None
    try:
        return datetime.strptime(value, TS_FORMAT)
    except ValueError:
        issues.append(Issue("R2", ERROR, f"时间戳不是真实时刻: {value!r}", line_no, _clip(raw)))
        return None


def _parse_co2(value: str, line_no: int, raw: str, issues: list[Issue]) -> int | None:
    if value == "":
        return None
    if not INT_RE.match(value):
        issues.append(Issue("R5", ERROR, f"CO₂ 不是整数: {value!r}", line_no, _clip(raw)))
        return None
    number = int(value)
    if number == 0:
        issues.append(Issue("R5", ERROR, "CO₂ = 0，疑似把读失败写成了 0", line_no, _clip(raw)))
        return None
    if not CO2_MIN <= number <= CO2_MAX:
        issues.append(Issue("R5", ERROR, f"CO₂ 超范围 {number}（400–5000）", line_no, _clip(raw)))
        return None
    return number


def _parse_temp(value: str, line_no: int, raw: str, issues: list[Issue]) -> float | None:
    if value == "":
        return None
    if not TEMP_RE.match(value):
        issues.append(Issue("R6", ERROR, f"温度必须 1 位小数: {value!r}", line_no, _clip(raw)))
        return None
    number = float(value)
    if not TEMP_MIN <= number <= TEMP_MAX:
        issues.append(Issue("R6", WARN, f"温度超出 -20~50: {number}", line_no, _clip(raw)))
    return number


def _parse_rh(value: str, line_no: int, raw: str, issues: list[Issue]) -> float | None:
    if value == "":
        return None
    if not RH_RE.match(value):
        issues.append(Issue("R7", ERROR, f"湿度必须 1 位小数: {value!r}", line_no, _clip(raw)))
        return None
    number = float(value)
    if not RH_MIN <= number <= RH_MAX:
        issues.append(Issue("R7", WARN, f"湿度超出 0~100: {number}", line_no, _clip(raw)))
    return number


def _parse_seq(value: str, line_no: int, raw: str, issues: list[Issue]) -> int | None:
    if not INT_RE.match(value) or int(value) < 1:
        issues.append(Issue("R8", ERROR, f"seq 不是正整数: {value!r}", line_no, _clip(raw)))
        return None
    return int(value)


def date_from_filename(filename: str | Path) -> date | None:
    """文件名以 8 位日期开头时返回该日期，否则 None（R3 只在这种文件上生效）。"""
    match = CSV_NAME_RE.match(Path(filename).name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return None


ERR_LINE_RE = re.compile(r"^#\s*ERR\s+code=([A-Z][A-Z0-9_]*)\s*$")


def error_code(comment: str) -> str | None:
    """从 ``# ERR code=XXX`` 调试行里取错误码；不是这种行就返回 None。"""
    match = ERR_LINE_RE.match(comment.strip())
    return match.group(1) if match else None


class StreamChecker:
    """逐行喂入，负责需要上下文的规则：R3、R4、R8、R11、R12。

    单行规则（R1、R2、R5–R7、R10）在 :func:`parse_line` 里做。
    """

    def __init__(self, filename: str | Path | None = None) -> None:
        self.expected_date = date_from_filename(filename) if filename else None
        self.issues: list[Issue] = []
        self.samples = 0
        self.data_lines = 0
        self.bad_lines = 0
        self.boots = 0
        self.empty_co2 = 0
        self.gaps = 0
        self.first_ts: datetime | None = None
        self.last_ts: datetime | None = None
        self.last_seq: int | None = None

    def add_issue(self, issue: Issue) -> None:
        self.issues.append(issue)

    def feed_line(self, line: str, line_no: int = 0) -> ParsedLine:
        parsed = parse_line(line, line_no)
        self.feed(parsed)
        return parsed

    def feed(self, parsed: ParsedLine) -> None:
        self.issues.extend(parsed.issues)

        if parsed.kind == "blank":
            return
        if parsed.kind == "comment":
            if parsed.is_boot:
                self.boots += 1
            return

        self.data_lines += 1
        sample = parsed.sample
        if sample is None:
            self.bad_lines += 1
            return

        self.samples += 1

        if self.expected_date is not None and sample.ts.date() != self.expected_date:
            self.issues.append(
                Issue(
                    "R3",
                    ERROR,
                    f"时间戳日期 {sample.ts.date()} 与文件名日期 {self.expected_date} 不一致",
                    sample.line_no,
                    _clip(parsed.raw),
                )
            )

        if self.last_ts is not None and sample.ts <= self.last_ts:
            self.issues.append(
                Issue("R4", ERROR, "时间戳未严格递增（重复或回退）", sample.line_no, _clip(parsed.raw))
            )

        if self.last_seq is None:
            if sample.seq != 1:
                self.issues.append(
                    Issue("R8", ERROR, f"首条 seq={sample.seq}，应为 1", sample.line_no, _clip(parsed.raw))
                )
        elif sample.seq != self.last_seq + 1:
            self.issues.append(
                Issue(
                    "R8",
                    ERROR,
                    f"seq 不连续：{self.last_seq} → {sample.seq}",
                    sample.line_no,
                    _clip(parsed.raw),
                )
            )

        if self.last_ts is not None:
            delta = (sample.ts - self.last_ts).total_seconds()
            if delta > 0:
                if not 58 <= delta <= 62:
                    self.issues.append(
                        Issue("R11", WARN, f"采样间隔 {delta:.0f} s（应 60±2）", sample.line_no, "")
                    )
                if delta > 120:
                    self.gaps += 1

        if sample.co2_ppm is None and not any(issue.rule == "R5" for issue in parsed.issues):
            self.empty_co2 += 1

        if self.first_ts is None:
            self.first_ts = sample.ts
        self.last_ts = sample.ts
        self.last_seq = sample.seq

    def finish(self) -> list[Issue]:
        """收尾规则 R12：覆盖率。空文件直接判 ERROR。"""
        if self.data_lines == 0:
            self.issues.append(Issue("R12", ERROR, "文件没有任何数据行（覆盖率 0）"))
            return self.issues
        if self.first_ts is None or self.last_ts is None:
            return self.issues
        span = (self.last_ts - self.first_ts).total_seconds()
        if span < 3600:
            return self.issues

        expected = round(span / SAMPLE_PERIOD_S) + 1
        coverage = self.samples / expected if expected else 0.0
        if coverage < 0.95:
            self.issues.append(
                Issue(
                    "R12",
                    ERROR,
                    f"覆盖率 {coverage:.1%}（{self.samples}/{expected} 条，跨度 {span / 3600:.1f} h）",
                )
            )
        elif abs(self.samples - expected) > 2:
            self.issues.append(
                Issue("R12", WARN, f"条数 {self.samples}，按跨度应为 {expected}")
            )
        return self.issues


@dataclass
class CheckResult:
    path: Path
    issues: list[Issue]
    samples: int
    data_lines: int
    bad_lines: int
    boots: int
    empty_co2: int
    gaps: int
    first_ts: datetime | None
    last_ts: datetime | None
    crlf: bool
    bom: bool

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.is_error]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if not issue.is_error]

    @property
    def passed(self) -> bool:
        return not self.errors

    @property
    def span_seconds(self) -> float:
        if self.first_ts is None or self.last_ts is None:
            return 0.0
        return (self.last_ts - self.first_ts).total_seconds()

    @property
    def expected_rows(self) -> int | None:
        if self.span_seconds < 3600:
            return None
        return round(self.span_seconds / SAMPLE_PERIOD_S) + 1

    @property
    def coverage(self) -> float | None:
        expected = self.expected_rows
        return None if not expected else self.samples / expected


def check_path(path: str | Path) -> CheckResult:
    """按协议校验一个 CSV 文件（读全量，供 --check 与测试使用）。"""
    source = Path(path)
    data = source.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    crlf = b"\r\n" in data

    text = data.decode("utf-8", errors="replace")
    checker = StreamChecker(source.name)
    if crlf:
        checker.add_issue(Issue("R9", WARN, "行尾是 CRLF，协议要求 \\n"))
    for line_no, line in enumerate(text.split("\n"), start=1):
        checker.feed_line(line, line_no)
    checker.finish()

    return CheckResult(
        path=source,
        issues=checker.issues,
        samples=checker.samples,
        data_lines=checker.data_lines,
        bad_lines=checker.bad_lines,
        boots=checker.boots,
        empty_co2=checker.empty_co2,
        gaps=checker.gaps,
        first_ts=checker.first_ts,
        last_ts=checker.last_ts,
        crlf=crlf,
        bom=bom,
    )


def issues_by_rule(issues: Iterable[Issue]) -> dict[str, list[Issue]]:
    """按规则号分组，报告用（组内保持出现顺序）。"""
    grouped: dict[str, list[Issue]] = {}
    for issue in issues:
        grouped.setdefault(issue.rule, []).append(issue)
    return grouped
