# 教室通风决策系统 · 桌面端（vent）

CO₂ / 温湿度数据的显示与校验工具。数据来自教室里的 ESP32 装置：
串口实时读，或读取装置 SD 卡里的 CSV。

- **主界面**：浏览器打开的本地页面（Python 起 HTTP + SSE，页面用 GSAP 做动效）
- **桌面浮层**：PySide6 原生控件，置顶、不夺焦、不做动效
- **硬件与协议的唯一边界**：`docs/protocol-v1.0.md`（对应《硬件开发交接单》§3）
- **软件排期与验收**：`../青科赛-软件开发计划.md`
- 软件对串口 **只读**，不发送任何字节；缺失值显示 `—`，不补 0、不插值。

## 快速开始

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

python -m pytest -q                                  # 契约测试

python -m app.desktop                                # 浮层 + 浏览器（默认回放样例）
python -m app.server --open                          # 只起网页，不开浮层

python tools/check_csv.py tests/fixtures/good_24h.csv --no-file
python tools/sim_device.py --out logs/SIM_today.csv --hours 24
python tools/monitor.py --list                       # 到货后：python tools/monitor.py COM5
```

## 目录

| 路径 | 内容 |
|---|---|
| `app/protocol.py` | 解析与 R1–R12 校验（唯一入口） |
| `app/status.py` | 六态状态机（预热 200 s、中断 90 s） |
| `app/store.py` | 环形缓冲 + 按天镜像日志 |
| `app/server.py` | 本地 HTTP + SSE + 数据中枢 `DataHub` |
| `app/island.py` | 置顶浮层（原生 Qt，无动效） |
| `app/desktop.py` | 入口：服务 + 浮层 + 浏览器 |
| `app/web/` | 主页面（HTML/CSS/JS + 本地 GSAP） |
| `tools/` | 校验器、模拟装置、串口监视器 |
| `tests/fixtures/` | 12 个协议样例，含 10 个反例 |
| `docs/protocol-v1.0.md` | 冻结的协议与校验规则 R1–R12 |
| `docs/ui-design.md` | 主窗与浮层的设计规格 |
| `docs/decisions.md` | 技术决策（含 D8：网页 + 原生浮层） |

## 当前状态

| 阶段 | 状态 |
|---|---|
| P0 协议冻结 + 骨架 + 样例 | 完成（tag `v0.1`） |
| P1 解析与校验核心 | 完成（tag `v0.2`） |
| P2 阶段 1 页面 | 网页端跑通（回放 + SSE + 图表）；串口、设置待接 |
| P3 单 exe | 未开始 |
| P4 浮层 | 基础版完成（显示 + 置顶 + 不夺焦），交互暂缓 |
