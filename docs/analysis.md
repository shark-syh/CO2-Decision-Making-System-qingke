# 分析层规格（v1.0 · 离线）

> 对应《作品架构与开发交接》§8；补充的是"怎么跑、输出什么、哪些数不能那么读"。
> 代码：`app/analysis/`、`tools/analyze.py`；测试：`tests/test_analysis_*.py`、`tests/test_analyze_cli.py`。
> 版本：2026-11-04 首版。

---

## 1. 边界：这一层做什么、不做什么

| 做 | 不做 |
|---|---|
| 从一份或多份 CSV 反推 Q、τ、人数 | 进实时链路（页面/浮层不跑这些计算） |
| 滑动窗口速率、TTC、分级建议 | 改协议、改实时数据流 |
| 暴露剂量、策略回放、帕累托前沿 | 替研究拍板 `C_th`（只做参数，默认 1000） |
| 温度代价：降温速率、叠加平均、α 标定 | 预测室温（只给等效值，见 §6） |
| 输出稳定 JSON 供报告/前端复用 | 读写数据库、依赖 PySide6 / 网络 |

**为什么要离线**：实时链路是 60 s 一条、要立刻显示；回归、回放、标定都是"读全量再算"，
放进页面会拖慢显示，也让"同一份数据跑出同一结果"无法验证。

---

## 2. 模块

| 模块 | 入口 | 说明 |
|---|---|---|
| `balance.py` | `fit_closed_dynamic` / `fit_steady_state` / `fit_decay` | 闭窗回归、稳态法、开窗衰减 |
| `rate.py` | `fit_slope` | 最近 W 分钟 OLS 斜率（ppm/min） |
| `predict.py` | `predict` / `evaluate` | TTC 与分级；历史命中与提前量 |
| `dose.py` | `dose` | 暴露剂量 D（ppm·h） |
| `thermal.py` | `find_decay_spans` / `build_events` / `stack_events` / `calibrate_alpha` | 找开窗事件、叠加平均、α 标定 |
| `replay.py` | `replay_strategies` / `pareto_front` | B1/B2/P 策略回放 |
| `base.py` | `ols` / `window` / `co2_points` | 公共件 |

输入统一是 `list[Sample]`（`app.protocol.Sample`），空值是 `None`。
`app/analysis/__init__.py` 只导出稳定 API；模块之间不互相 import UI。

---

## 3. 算法与单位

### 3.1 质量平衡（`balance.py`）

    V · dC/dt = G · n − Q · (C − C_out)

| 量 | 单位 | 默认 |
|---|---|---|
| `V` | m³ | 179（7×8×3.2） |
| `C`, `C_out` | ppm | 实测 / 420 |
| `G` | m³/(h·人) | 0.019 |
| `Q` | m³/h | 待反推 |

- **动态回归**：`dC/dt ~ a + b·(C − C_out)` → `Q = −b·V`，`n ≈ a·V/(G·1e6)`，`τ = 60·V/Q`（min）。
- **稳态法**：`Q = G·n·1e6 / (C_ss − C_out)`，人数必须来自工况记录，不能猜。
- **衰减法**：`C(t) = C_out + (C_0 − C_out)·e^(−t/τ)`，对 `ln(C − C_out)` 回归得 τ，`Q = V/(τ/60)`。

三种方法互为校验：同一段数据动态法与稳态法差得远，说明这段不满足"闭窗稳定"，**如实剔除**。

### 3.2 速率与 TTC（`rate.py` / `predict.py`）

    rate = 最近 W 分钟内 C 对 t 的最小二乘斜率     # ppm/min
    TTC  = (C_th − C_now) / rate                  # min

`W` 默认 10 分钟（可 `--window` 改）。60 s 一条的数据里，单步差分会把 ±20 ppm 的抖动
放大成上千 ppm/h，必须用窗口回归。

### 3.3 剂量（`dose.py`）

    D = Σ max(C − C_th, 0) · Δt        # ppm·h

- 只对**两端都有读数**的相邻样本积分；空值处断开，不插值、不补 0。
- 相邻间隔 > `max_gap_s`（默认 180 s）视为断档，这段不计。
- "超标时长"按线性插值算跨越点，只影响副指标。

### 3.4 温度代价（`thermal.py`）

    ΔT_obs = α · (Q · ΔT_out · t / V)      # 过原点回归标定 α

- 用 CO₂ 快速下降定位开窗事件（信噪比比温度高得多）；
- `stack_events` 把多次事件按开窗时刻对齐求平均，噪声按 √n 下降；
- `down_rate` 给 ℃/min 的降温速率，与"预计温降"互为参照。

### 3.5 策略回放（`replay.py`）

同一段起止时间、同一份人数曲线，用同一个房间模型跑三种策略：

| 策略 | 规则 |
|---|---|
| B1 固定开窗 | 按课表（一天的分钟区间），不看浓度 |
| B2 单阈值报警 | `C ≥ C_th` 才开，开满 `hold_min` 分钟，冷却 `cooldown_min` |
| P 速率预测 | `TTC ≤ lead_min` 就提前开；开够"降到目标"的时长（受温度预算封顶） |

输出：剂量、开窗总时长、开窗次数、均值/峰值、理论温降、等效温降。

---

## 4. 退化情形（全部显式返回，不静默给数）

| 情形 | 行为 |
|---|---|
| 窗口内有效点 < `min_points` | `fit_slope` → `None`；`predict` → `reason=insufficient_data` |
| 浓度不升（斜率 ≤ 0） | `predict` → `ttc=None, reason=not_rising`，动作"无需通风" |
| 已经超过阈值 | `ttc=0.0, reason=already_exceeded`，动作"立即通风" |
| 拟合 `R² < 0.5` | 仍给值，标 `low_confidence=True`，不作决策依据 |
| 闭窗段回归斜率 ≥ 0 | `Balance.q_m3_h=None` + 说明，不返回负数糊弄 |
| 开窗事件 < 3 次 | `alpha=None` + 说明，回放用默认 0.31 并在 `warnings` 里写明 |
| 整段没有有效 CO₂ | `replay_strategies` 抛 `ValueError`，CLI 退出码 2 |

**约定**：斜率 ≤ 0 时选 `None`（JSON 里是 `null`）而不是 `+∞`。
理由：前端不用处理无穷大，报告里也不会出现"TTC = Infinity 分钟"。

---

## 5. 输出契约（`tools/analyze.py`）

```jsonc
{
  "schema": "vent.analysis/1",
  "file": "20261104.CSV",
  "source": {"kind": "csv", "simulated": false, "is_measured": true},
  "room": {"V_m3": 179.0, "c_out_ppm": 420.0, "G_m3_h_person": 0.019,
           "q_closed_m3_h": 212.4, "q_open_m3_h": 1530.0,
           "alpha": 0.31, "delta_t_out_k": 10.0},
  "data": {"rows": 1440, "co2_valid": 1437, "empty_co2": 3, "bad_lines": 0,
           "first_ts": "2026-11-03 00:00:00", "last_ts": "2026-11-03 23:59:00",
           "span_hours": 23.98},
  "protocol": {"passed": true, "errors": 0, "warnings": 0, "rules": {}},
  "sessions": {"closed": [/* Balance */], "decay": [/* Balance */], "n_decay_events": 10},
  "prediction": {"c_th_ppm": 1000.0, "window_min": 10.0,
                 "snapshot": {/* Prediction */},
                 "evaluation": {"n_events": 9, "n_used": 5, "lead_time_min": 4.0,
                                "mae_min": 5.8, "hit_rate": 0.556},
                 "sensitivity": [{"window_min": 5.0, "...": "..."}]},
  "dose": {"c_th_ppm": 1000.0, "observed": {/* DoseResult */}, "strategies": {"B1": 9083.4}},
  "strategies": [/* StrategyResult */],
  "pareto": ["B1", "P"],
  "thermal": {"delta_t_out_k": 10.0, "events": [], "n_events": 0,
              "drop_per_10min_c": 1.3, "equiv_drop_rate_c_per_h": 4.5,
              "alpha": {/* AlphaFit */}},
  "notes": [/* 口径说明 */],
  "warnings": [/* 缺什么、降级成什么 */]
}
```

- **可复现**：不写生成时间、键排序、浮点保留 3 位；同一份 CSV 跑两次逐字节一致（有测试）。
- **不出现 NaN/Infinity**：`json.dumps(allow_nan=False)`，出现就直接崩，不带进报告。
- 目录模式额外写 `index.json`（逐文件汇总 + 总量）。
- 退出码：`0` 成功；`1` 分析完成但协议有 ERROR；`2` 用法/读取失败。

---

## 6. 已知局限（报告里要写）

1. **策略回放是模型推演，不是三组对照实验。** 实测只能提供"实际发生了什么"；
   B1/B2/P 的差异来自同一个模型，报告里必须写明这一点。
2. **等效温降是线性外推。** `α × 理论温降` 没有计人体、日照、围护结构的复热，
   所以"全天累计等效温降"只能横向比较策略，不能读成"教室会冷 30 ℃"。
   真实可用的是单次事件的温降（`thermal.events`，1–3 ℃ 量级）。
3. **B2 的优势有相当一部分是"人因成本"换来的**：一天开 38 次窗，模型不惩罚这件事，
   所以比较时必须把 `open_minutes` / `n_openings` 一起看。
4. **α 依赖现场记录**：每次开窗都要有室内外温差与反推 Q，否则标定不出来；
   标定不出来时回放用默认 0.31，并在 `warnings` 里标注。
5. **合成数据的 α 没有物理意义**：样例由 `app/sim.py` 的温度模型生成，
   反推出的 α 只证明"方法能跑通"。
6. `C_th` 尚未拍板（1000 / 1500 / 2000）。代码里全是参数，没有写死。

---

## 7. 反演自检（`good_24h.csv`，由 `app/sim.py` 已知参数生成）

| 量 | 真值 | 反推 | 误差 |
|---|---|---|---|
| 闭窗 Q | 200 m³/h | 202 | +1.0% |
| 开窗 τ | 7.16 min | 7.0 | −2.2% |
| 开窗 Q | 1500 m³/h | 1530 | +2.0% |
| 暴露剂量（B1 回放 vs 实测） | 9173 ppm·h（实测） | 9083 | −1.0% |

这张表是算法的"体检报告"：已知真值能反推回来，才敢用到真实数据上。
`pytest` 里把它固化成断言（误差 < 10% / < 5%）。

---

## 8. 怎么跑

```powershell
cd vent
.\.venv\Scripts\activate

# 单个文件（样例用 sim 课表，人数与开窗时刻才算得准）
python tools/analyze.py --in tests\fixtures\good_24h.csv --out out --schedule sim

# 真实数据：一天一个文件，有工况记录就传人数
python tools/analyze.py --in D:\DATA --out out --n-person 45 --delta-t-out 8

# 只做反推与剂量，不回放
python tools/analyze.py --in D:\DATA --out out --no-replay

# stdout 只有 JSON（给别的脚本吃）
python tools/analyze.py --in tests\fixtures\good_24h.csv --schedule sim --json
```

输出：`out\<文件名>.json`；目录模式再写 `out\index.json`。

---

## 9. 与报告的对应

| 报告小节 | 用哪个字段 |
|---|---|
| 数据集概况 | `data.*`、`protocol.*` |
| 教室换气量 Q（Q1） | `sessions.closed[].q_m3_h`、`sessions.decay[].tau_min` |
| 上升速率与 TTC（Q2） | `prediction.evaluation.lead_time_min` / `mae_min` |
| 暴露剂量（主指标） | `dose.observed.ppm_h` |
| 三策略对比 | `strategies[]`、`pareto` |
| 温度代价（Q3） | `thermal.events[].drop_per_10min_c`、`thermal.alpha` |
| 局限与诚实声明 | `notes[]`、`warnings[]` 原样引用 |
