"""打包入口：PyInstaller 从这里开始分析依赖。

开发态仍可用 ``python -m app.desktop``；这个文件给打包器一个干净的根脚本。
打包版默认把自带样例按 1 秒 1 条循环播放，适合在教室机器上长时间演示；
命令行显式给的 ``--interval`` / ``--loop`` 仍然优先。
"""

import sys

from app.desktop import main


def _argv() -> list[str]:
    args = sys.argv[1:]
    if not any(arg == "--check" or arg.startswith("--check=") for arg in args):
        args = ["--loop", "--interval", "1", *args]
    return args


if __name__ == "__main__":
    raise SystemExit(main(_argv()))
