"""打包入口：PyInstaller 从这里开始分析依赖。

开发态仍可用 ``python -m app.desktop``；这个文件只是给打包器一个干净的根脚本。
"""

from app.desktop import main

if __name__ == "__main__":
    raise SystemExit(main())
