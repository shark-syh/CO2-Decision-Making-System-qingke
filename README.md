# 教室通风决策系统 · 桌面端（vent）

CO₂ / 温湿度数据的显示与校验工具。数据来自教室里的 ESP32 装置：
串口实时读，或读取装置 SD 卡里的 CSV。

- **主界面**：浏览器打开的本地页面（Python 起 HTTP + SSE，页面用 GSAP 做动效）
- **桌面浮层**：PySide6 原生控件，置顶、不夺焦、不做动效
- **硬件与协议的唯一边界**：`docs/protocol-v1.0.md`（对应《硬件开发交接单》§3）
- **软件排期与验收**：`../资料/青科赛-软件开发计划.md`（项目文档已收进上一级的 `资料\`）
- 软件对串口 **只读**，不发送任何字节；缺失值显示 `—`，不补 0、不插值。
- 主界面需要 **Edge / Chrome**。学校机器若默认浏览器是 IE11，会白屏/排版散掉；
  打包版会优先启动 Edge/Chrome，并在 IE 中显示一张“请换浏览器”的提示页。

## 快速开始

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

python -m pytest -q                                  # 契约测试

python -m app.desktop                                # 浮层 + 浏览器（默认回放样例）
python -m app.server --open                          # 只起网页，不开浮层
python -m app.desktop --serial COM5 --aux-port COM6   # 硬件到货后：主串口 + 预留读写口

python tools/check_csv.py tests/fixtures/good_24h.csv --no-file
python tools/acceptance.py                           # P5 自动验收 8 项 + 人工清单
python tools/sim_device.py --out logs/SIM_today.csv --hours 24
python tools/monitor.py --list                       # 到货后：python tools/monitor.py COM5

# 分析层（离线）：反推 Q、TTC、剂量、温度代价、三策略回放
python tools/analyze.py --in tests/fixtures/good_24h.csv --out out --schedule sim
python tools/analyze.py --in D:\DATA --out out --n-person 45 --delta-t-out 8
```

## 打包（P3）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build\build.ps1
```

（如果本机执行策略允许本地脚本，也可以直接 `.\build\build.ps1`。）

产物：`dist\VentMonitor.exe`（onefile、无控制台）+ `dist\使用说明.txt`。

- `config.ini` 不打进包，首次保存设置时生成在 exe 旁边（决策 D5）。
- 打包版默认循环回放自带样例（1 秒 1 条）；命令行 `--interval` / `--loop` 可覆盖。
- 校验 CSV：`VentMonitor.exe --check D:\DATA\20261103.CSV`；也可以把 CSV 直接拖到 exe 上。
- 干净机验收：没装 Python 的 Win10/11 x64，双击后应 ≤10 s 出页面，U 盘可运行。
- 已在本机隔离目录实跑：网页/`api/state`、浮层截图、`--check` 报告与弹窗；**无 Python 的干净机仍待人工验收**。

## 目录

| 路径 | 内容 |
|---|---|
| `app/protocol.py` | 解析与 R1–R12 校验（唯一入口） |
| `app/status.py` | 六态状态机（预热 200 s、中断 90 s） |
| `app/store.py` | 环形缓冲 + 按天镜像日志 `MirrorLog` |
| `app/config.py` | `config.ini` 读写与校验（exe 同目录，不写注册表） |
| `app/server.py` | 本地 HTTP + SSE + 数据中枢 `DataHub` |
| `app/island.py` | 置顶浮层（原生 Qt，无动效） |
| `app/desktop.py` | 入口：服务 + 浮层 + 浏览器；`--check` 校验模式 |
| `app/analysis/` | 离线分析层：质量平衡、速率/TTC、剂量、温度代价、策略回放 |
| `app/ai/` | AI 辅助层（离线）：上下文压缩、提示词、数字回查、OpenAI 兼容客户端 |
| `app/dataset.py` | CSV 读取与"非实测"判定（server 与分析层共用一套口径） |
| `app/web/` | 主页面（HTML/CSS/JS + 本地 GSAP） |
| `run.py` | 打包入口（PyInstaller 从这里分析依赖） |
| `build/app.spec` | onefile / windowed 打包配置 |
| `build/build.ps1` | 一键打包并复制使用说明 |
| `assets/` | 图标与版本信息 |
| `tools/` | 校验器、模拟装置、串口监视器 |
| `tools/acceptance.py` | P5 自动验收：12 项里 8 项自动 + 4 项人工清单 |
| `tools/analyze.py` | 分析 CLI：CSV → JSON（反推 / TTC / 剂量 / 回放） |
| `tools/ai.py` | AI 辅助 CLI：讲解 / 问答 / 答辩模拟 + 数字核对（离线） |
| `evidence/acceptance.md` | 验收记录（自动项结果） |
| `tests/fixtures/` | 12 个协议样例，含 10 个反例 |
| `docs/protocol-v1.0.md` | 冻结的协议与校验规则 R1–R12 |
| `docs/analysis.md` | 分析层规格：算法、单位、JSON 契约、已知局限 |
| `docs/ai.md` | AI 辅助层：放在哪、能做什么、防幻觉三层、合规披露 |
| `docs/ui-design.md` | 主窗与浮层的设计规格 |
| `docs/island-compat.md` | 浮层 DPI / 双屏 / 任务栏 / 全屏兼容矩阵 |
| `docs/decisions.md` | 技术决策（含 D8：网页 + 原生浮层） |
| `docs/使用说明.txt` | 随 exe 分发的说明 |

## 当前状态

| 阶段 | 状态 |
|---|---|
| P0 协议冻结 + 骨架 + 样例 | 完成（tag `v0.1`） |
| P1 解析与校验核心 | 完成（tag `v0.2`） |
| P2 阶段 1 页面 | 完成：回放 + 串口 + SSE + 设置（`config.ini`）+ 镜像日志 |
| P3 单 exe | 首版完成：`dist\VentMonitor.exe` 42.1 MB；`--check` / 浮层 / 网页均已实跑；**干净机验收待做** |
| P4 浮层 | 代码收尾：屏幕/DPI 重定位；左键开页、右键退出；网页断线后服务与浮层保留；100/125/150% 已验；双屏/任务栏/全屏**待现场** |
| P5 冻结验收 | 自动项 8/12 通过；4 项人工待现场（`evidence/acceptance.md`）；冻结 tag 待干净机/真机 |
| P6 真机联调 | 等硬件到货（串口/自检/吹气/拔插/校验） |
| P7 材料 | 进行中：主界面/设置/浮层图已有；24h、告警浮层、check 报告、现场图待补 |
| P8 分析层（v1.0 提前开工） | 代码完成：质量平衡反推 Q、滑动速率/TTC、暴露剂量、温度代价 α、B1/B2/P 回放；反演自检通过（Q 误差 1%、τ 误差 2%） |
| P9 AI 辅助层（离线） | 完成：`tools/ai.py` 讲解/问答/答辩 + 数字回查；不进实时链路（D12） |

## 分析层（离线，v1.0）

`app/analysis/` 把"数据 → 研究结论"这一步做成可复现的纯函数，`tools/analyze.py` 是它的命令行。

- **反推**：闭窗段动态回归得 Q（m³/h）与人数估计；开窗段衰减得 τ 与 Q_open；稳态法交叉校验；
- **预测**：最近 W 分钟斜率 → TTC（分钟），给出分级建议，并在历史上量出提前量与误差；
- **指标**：暴露剂量 `D = Σ max(C−C_th,0)·Δt`（ppm·h），阈值用 `--c-th` 传，不写死；
- **温度**：开窗事件的降温速率、多次事件叠加平均、有效热容系数 α（过原点回归标定）；
- **回放**：B1 固定开窗 / B2 单阈值 / P 速率预测，输出剂量-开窗时长与帕累托前沿。

三条口径（详见 `docs/analysis.md` §6）：回放是**模型推演**、不是三组对照实验；
等效温降是线性外推、只用于策略间比较；`C_th` 取多少尚未拍板，代码里只有参数。

## AI 辅助（离线，可选）

`tools/ai.py` 读 `out/*.json`，把已经算好的数字讲成中文、回答问题、模拟答辩追问。
**它不参与计算，也不进实时链路**（决策 D12）：教室没有 WiFi，页面和浮层必须本地可用。

```powershell
$env:VENT_AI_KEY = "sk-..."        # 只从环境变量读，不写进仓库/exe
python tools\ai.py prompt --json out\good_24h.json   # 不联网，先看会发什么
python tools\ai.py run --json out\good_24h.json --task summary --out out\summary.md
python tools\ai.py check --json out\good_24h.json --text out\summary.md   # 数字回查
```

防幻觉三层：上下文只给死数字 → 提示词硬规则 → 写完用 `check` 把每个数字回查 JSON
（百分数只认精确值）。核对不过就退出码 1，并在文件顶部标"⚠ 数字核对未通过"。
没有 key 时 `run` 不报错，改为导出提示词。细节见 `docs/ai.md`。

## 串口与预留

| 参数 | 作用 |
|---|---|
| `--serial COM5` | 主数据串口，只读，拔插后每 2 s 自动重连 |
| `--baud 115200` | 波特率，默认 115200 8N1 |
| `--aux-port COM6` | 为"读写模块"预留的串口：只登记、不打开，状态面板显示"已预留" |

主串口收到 `# ERR code=...` 会把状态切到异常，收到下一条合法数据自动恢复；
坏行计入"坏行"并广播给页面。协议仍以 `docs/protocol-v1.0.md` 为准。

## 设置与镜像日志

页面右上角「设置」可改 COM 口、回放文件、提醒/告警阈值，保存到程序同目录的
`config.ini`（UTF-8，不写注册表，见决策 D5）。优先级：**命令行 > config.ini > 内置默认**。

- 阈值保存后立即生效（只改显示，不改研究口径，见 D6）；
- COM 口 / 回放文件在下次启动时生效；
- 配置里的 `baud` / `aux_port` 不常用，默认 115200 / 空。

串口模式下，收到的**原始行**（含 `#` 调试行与坏行）会按天追加到
`logs/YYYYMMDD.csv`，首行 `# app=v...,src=serial,port=COM5`。它和装置自己写的
`/DATA` 是两份独立数据；重启时从最近一份镜像回填曲线，之后继续追加同一天的文件，
可直接用 `tools/check_csv.py` 复核。
