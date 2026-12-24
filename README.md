# 教室通风决策系统

[![tests](https://github.com/shark-syh/CO--Decision-Making-System-qingke/actions/workflows/tests.yml/badge.svg)](https://github.com/shark-syh/CO--Decision-Making-System-qingke/actions/workflows/tests.yml)

面向“没有风机、没有暖气、只能人工开窗”的教室，用低成本离线装置和 CO₂ 时序模型回答：**什么时候开窗、开多久。**

2027 年贵阳市青少年科技创新大赛参赛作品 · 软件版本 `v0.8.3`。

> **数据口径说明**：目前仓库报告与 README 中的全部实验数字均由 24 小时仿真算例 `tests/fixtures/good_24h.csv`（由 `app/sim.py` 生成）计算得到，**不是教室实测结果**。装置已完成面包板台架搭建与串口读数演示；教室实测采集、传感器标定和第二间教室复测仍在推进中。

![主界面](evidence/20261103/dashboard.png)

## 核心设计

- **感知层**：ESP32-S3 + NDIR CO₂ 传感器（实物 MH-Z19C）+ 温湿度模块（SHT31）+ 硬件时钟（DS3231）+ microSD，60 s 一条，完全离线、不采图像与声音，基础版预算约 235 元（已购器件明细见 [采购清单](docs/project/青科赛-硬件采购清单.md)）。
- **数据层**：协议格式 `ts,co2_ppm,temp_c,rh_pct,seq`，R1–R12 十二条校验规则；缺失留空，**不补 0、不插值**；串口只读；模拟回放带“模拟数据 · 非实测”水印。
- **交互层**：本地浏览器看板（HTTP + SSE + GSAP）+ PySide6 原生置顶浮层，支持 CSV 回放、串口输入与单文件 exe 打包。
- **分析层（离线）**：质量平衡反推开/关窗等效换气量 `Q` 与时间常数 `τ`、滑动窗口速率与剩余达标时间 `TTC`、CO₂ 暴露剂量、等效温降代价 `α`，以及 B1/B2/P 三策略回放与帕累托前沿。
- **AI 辅助（可选、离线）**：读取已算出的 JSON 做中文讲解、问答与答辩模拟，并逐数字回查防幻觉；**不参与实时决策**。

### 模型与口径

1. 质量平衡：`V · dC/dt = G·n − Q·(C − C_out)`（默认 `V = 179 m³`、`C_out = 420 ppm`，可用命令行覆盖）。
2. 剩余达标时间：`TTC = (C_th − C_now) / rate`，`rate` 为最近窗口（默认 10 min）最小二乘斜率。
3. 暴露剂量：`D = Σ max(C − C_th, 0) · Δt`（ppm·h），比单阈值“达标率”更能区分密闭教室策略差异。
4. 温度代价：`ΔT_obs = α · Q·ΔT_out·t / V`，结果用于策略间横向比较。

## 仿真算例结果（非教室实测）

同一 24 h 算例下：

| 指标 | 结果 |
|---|---|
| 闭窗换气量反演 | 真值 200 → 202 m³/h（+1.0%） |
| 开窗时间常数 / 换气量 | τ 真值 7.16 → 约 7.0 min；Q 真值 1500 → 约 1530 m³/h |
| TTC（W=10 min） | 9 次事件中 5 次连续报出，平均提前 4.0 min，MAE 5.8 min，命中率 55.6% |
| 三策略暴露剂量（ppm·h） | B1 课表 9083 / B2 单阈值 106 / P 速率预测 80 |
| 三策略累计开窗 | B1 225 min / B2 418 min / P 400 min（P 开窗次数为 44 次） |

帕累托前沿为 **B1 与 P**：预测策略显著降低暴露剂量，但增加开窗次数；等效温降是线性外推，不能解读为教室实际降温 30 ℃。

## 快速开始

环境：Windows 10/11 x64 + Python 3.11（推荐）。主界面请使用 Edge 或 Chrome。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 运行
python -m app.desktop                                  # 网页 + 置顶浮层（默认样例回放）
python -m app.server --open                            # 只起网页服务
python -m app.desktop --serial COM5                    # 接硬件串口（只读）
python -m app.desktop --replay tests/fixtures/good_24h.csv --loop

# 校验、验收与分析
python tools/check_csv.py tests/fixtures/good_24h.csv --no-file
python tools/acceptance.py
python tools/analyze.py --in tests/fixtures/good_24h.csv --out out --schedule sim

# 测试
python -m pytest -q
```

Windows 也可直接双击根目录脚本：

- `启动教室通风.bat`：启动完整桌面模式（端口 8765），支持追加 `--serial COM5` 等参数。
- `启动预览.bat`：回放 24 h 仿真样例（端口 8770，0.5 s/条）。

### 打包 exe

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build\build.ps1
```

产物为 `dist\VentMonitor.exe`（约 44 MB，未签名，首次运行可能触发 SmartScreen）。exe 不放进 Git 仓库；本机历史构建包见工作站旁边的本地赛事归档。

### 离线 AI（可选）

```powershell
$env:VENT_AI_KEY = "sk-..."   # 仅从环境变量读取，勿写入仓库
python tools/ai.py run --json out/good_24h.json --task summary --out out/summary.md
python tools/ai.py check --json out/good_24h.json --text out/summary.md
```

## 硬件原型

| 温湿度模块 SHT31 | NDIR CO₂ 模块 | SD 卡模块 | RTC DS3231 | 面包板整体接线 |
|---|---|---|---|---|
| ![SHT31](docs/media/hardware/hardware-01.jpg) | ![CO2](docs/media/hardware/hardware-02.jpg) | ![SD](docs/media/hardware/hardware-03.jpg) | ![RTC](docs/media/hardware/hardware-04.jpg) | ![整体](docs/media/hardware/hardware-05.jpg) |

引脚与联调细节见 [硬件接口速查](docs/01-硬件接口速查.md)，协议唯一权威定义见 [protocol-v1.0.md](docs/protocol-v1.0.md)。注意 pyserial 默认拉高 DTR/RTS 会使部分 ESP32 开发板复位，联调时按文档处理。

## 目录结构

```text
.
├── app/                    # 协议校验、状态机、服务、Qt 浮层、分析与 AI 模块
│   ├── analysis/           # 质量平衡、TTC、剂量、温度代价、策略回放
│   ├── ai/                 # 离线讲解与数字回查
│   └── web/                # 本地看板前端
├── assets/                 # 图标、版本信息与演示数据
├── build/                  # PyInstaller spec 与打包脚本
├── docs/                   # 协议、分析、AI、验收与项目设计文档
│   ├── media/hardware/     # 硬件原型照片
│   └── project/            # 项目方案、采购、开发计划与作品介绍快照
├── evidence/               # 界面截图与验收记录
├── tests/                  # pytest 测试与协议 CSV 样例
├── tools/                  # 校验器、分析 CLI、模拟装置、串口监视器、验收脚本
├── run.py                  # 打包入口
├── requirements.txt
└── pytest.ini
```

> `docs/project/` 与 `docs/00-先读我-交接说明.md` 中的部分文字来自早期交接包，历史目录结构里软件位于 `vent/` 子目录；扁平化后的 Git 仓库中源码直接位于根目录。

## 更多文档

- [分析层规格](docs/analysis.md) · [协议 v1.0](docs/protocol-v1.0.md) · [技术决策](docs/decisions.md) · [AI 辅助说明](docs/ai.md)
- [方案文档](docs/project/青科赛-方案-教室通风决策系统.md) · [软件开发计划](docs/project/青科赛-软件开发计划.md) · [作品架构与交接](docs/project/作品架构与开发交接.md) · [作品介绍（HTML）](docs/project/作品介绍.html)

## 团队与当前进度

- 申报者：沙榆航、韩宇豪（贵阳市第二中学）
- 指导教师：王维秀、付定涛、张文静

已完成：软件 v0.8.3 冻结、协议与离线分析链路、面包板装置搭建与台架读数。下一步：统一实测教室容积 `V` 等参数口径、完成 CO₂/温湿度标定、在至少两间教室采集真实数据并重跑分析替换报告数字。
