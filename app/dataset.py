"""CSV 读取与"非实测"判定：分析层、验收脚本、服务器共用同一套口径。

``is_simulated`` 的三条判定与 ``docs/decisions.md`` D4 一致：

1. 路径落在 ``tests/fixtures`` 里；
2. 文件名以 ``SIM_`` 开头；
3. 开头 2 KB 里没有 ``# fw=`` 头行，或头行写着 ``fw=sim``。

判定只影响"要不要打水印"，不影响解析。解析永远走 :mod:`app.protocol`。
"""

from __future__ import annotations

from pathlib import Path

from app.protocol import Sample, parse_line


def load_samples(path: str | Path) -> list[Sample]:
    """读一个 CSV，返回其中所有合法数据行（坏行、``#`` 行不进结果）。"""
    source = Path(path)
    text = source.read_bytes().decode("utf-8", errors="replace")
    samples: list[Sample] = []
    for line_no, line in enumerate(text.split("\n"), start=1):
        parsed = parse_line(line, line_no)
        if parsed.sample is not None:
            samples.append(parsed.sample)
    return samples


def is_simulated(path: str | Path) -> bool:
    """三条判定，任一命中即视为非实测（docs/decisions.md D4）。"""
    source = Path(path)
    parts = {part.lower() for part in source.parts}
    if "tests" in parts and "fixtures" in parts:
        return True
    if source.name.upper().startswith("SIM_"):
        return True
    head = source.read_text(encoding="utf-8", errors="replace")[:2000]
    if "# fw=" not in head:
        return True
    return "fw=sim" in head


def list_csv_files(folder: str | Path) -> list[Path]:
    """目录里所有 ``*.csv``，按文件名排序（日期前缀天然就是时间序）。"""
    return sorted(path for path in Path(folder).glob("*") if path.suffix.lower() == ".csv")
