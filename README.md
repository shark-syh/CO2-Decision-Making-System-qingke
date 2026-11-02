# 教室通风决策系统 · 桌面端（vent）

CO₂ / 温湿度数据的离线显示与校验工具。数据来自教室里的 ESP32 装置：
串口实时读，或读取装置 SD 卡里的 CSV。

- **硬件与协议的唯一边界**：`docs/protocol-v1.0.md`（对应《硬件开发交接单》§3）
- **软件排期与验收**：`../青科赛-软件开发计划.md`
- 软件对串口 **只读**，不发送任何字节；缺失值显示 `—`，不补 0、不插值。

## 快速开始

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

python -m pytest -q                                  # 契约测试
python tests/fixtures/build_fixtures.py              # 重新生成 12 个样例（确定性）

python tools/check_csv.py tests/fixtures/good_24h.csv --no-file
python tools/sim_device.py --out logs/SIM_today.csv --hours 24
python tools/monitor.py --list                       # 到货后：python tools/monitor.py COM5
```

## 目录

| 路径 | 内容 |
|---|---|
| `app/` | 应用代码（P1 起：protocol / store / status / ui） |
| `tools/` | 校验器、模拟装置、串口监视器（P1 起） |
| `tests/fixtures/` | 12 个协议样例，含 10 个反例 |
| `docs/protocol-v1.0.md` | 冻结的协议与校验规则 R1–R12 |
| `docs/decisions.md` | 已拍板的技术决策与推翻成本 |
| `build/app.spec` | PyInstaller 打包配置（P3 起） |

## 当前状态

| 阶段 | 状态 |
|---|---|
| P0 协议冻结 + 骨架 + 样例 | 完成（tag `v0.1`） |
| P1 解析与校验核心 | 完成（tag `v0.2`） |
| P2 阶段 1 页面 | 下一步 |
| P3 单 exe | 未开始 |
| P4 浮层 | 未开始 |
