# AI 辅助层（离线）：放在哪、能做什么、不能做什么

> 版本：2026-11-04　｜　代码：`app/ai/`、`tools/ai.py`　｜　测试：`tests/test_ai.py`
> 相关决策：D9（分析离线）、D11（回放=推演）、D12（AI 只做解释与写作）

---

## 1. 结论：放在"分析之后、写作之前"

```text
装置 → SD 卡 CSV ──► tools/analyze.py ──► out/YYYYMMDD.json ──► tools/ai.py ──► 报告 / 答辩稿
                                              │
                                              └──► 页面、浮层（本地、不联网、不接 AI）
```

AI 只读 `out/*.json`——**数字已经由确定性算法算好**。它负责把数字讲成中文、
按问题检索、模拟答辩追问；它不算数、不决策、不进实时链路。

## 2. 为什么不是别的位置

| 候选位置 | 否决理由 |
|---|---|
| 实时页面 / 浮层气泡 | 教室**没有 WiFi**（方案 §F）；60 s 一条的显示不能被 1–3 s 的网络延迟拖住；断网演示即失效 |
| 决策算法（何时开窗） | 研究声称的是"速率 + 温度代价"的可复现模型；LLM 每次输出不同，无法写进方法与复现实验 |
| 数据分析（算 Q、剂量） | 数字必须可回溯到公式与原始行；LLM 算数不可信，出错也查不出来 |
| 打进 exe 分发 | API key 会随 exe 泄露；教室电脑不该要求联网和配 key |
| 自动写完整份报告 | 申报材料的主体必须是学生自己的研究判断；AI 只适合整理与润色 |

## 3. 三个任务

| 任务 | 命令 | 产出 |
|---|---|---|
| `summary` 数据讲解 | `--task summary` | 500–700 字，四段：数据概况 / 反推结果 / 暴露与预警 / 策略与缺口 |
| `qa` 问答 | `--task qa --ask "…"` | 结论 + 2–4 条带数字的证据 + 一句局限 |
| `defense` 答辩模拟 | `--task defense --extra 方案要点.md` | 12 个追问 + 每个 2–3 句答法，没做的实验必须说没做 |

## 4. 防幻觉：三层

1. **上下文只给死数字**：`app/ai/context.py` 把 JSON 压成一页要点，模型看不到原始曲线，
   也就没有"自己发挥"的空间；
2. **提示词硬规则**：`app/ai/prompts.py` 写明"只用【数据】里的数字""不许估算"
   "回放必须写（模型推演）""非实测必须标注""不替作者下结论""不编文献"；
3. **写完回查**：`app/ai/verify.py` 把文字里每个数字抠出来，回查 JSON。
   普通数字允许四舍五入（`9173` ← `9173.438`），**百分数只认精确值**
   （写"降低 42%"就必须真有 42），日期必须是数据里出现过的时间。
   不通过就退出码 1，并在文件顶部打上"⚠ 数字核对未通过"。

> 这一层是保守的：宁可误报，也不放过编造的数。误报时作者改个说法，或用
> `--allow 80,42` 人工确认。

## 5. 配置

只从环境变量读，**不写进仓库、不写进 config.ini、不打进 exe**：

```powershell
$env:VENT_AI_KEY = "sk-..."                       # 必填
$env:VENT_AI_BASE_URL = "https://api.deepseek.com/v1"   # 可选，默认 DeepSeek
$env:VENT_AI_MODEL = "deepseek-chat"                    # 可选
```

- 任何 OpenAI 兼容端点都能用（换供应商只改 base_url / model）；
- 响应缓存在 `.cache/ai/`（已 gitignore）：同样的提示词第二次直接读缓存，
  **省钱、可复现、离线也能重看**；
- 没有 key 时 `run` 不报错，改为把完整提示词导出，可粘到任意对话框里用。

## 6. 用法

```powershell
cd vent
.\.venv\Scripts\activate

# 先看会发什么（不联网、不需要 key）
python tools\ai.py prompt --json out\good_24h.json --task summary --out out\prompt.txt

# 生成数据讲解
python tools\ai.py run --json out\good_24h.json --task summary --out out\good_24h.summary.md

# 问答
python tools\ai.py run --json out\good_24h.json --task qa --ask "下午剂量为什么比上午高？" --out out\qa.md

# 答辩模拟
python tools\ai.py run --json out\good_24h.json --task defense --extra 方案要点.md --out out\defense.md

# 单独核对（改完文字后再跑一遍）
python tools\ai.py check --json out\good_24h.json --text out\good_24h.summary.md
```

退出码：`0` 通过（或仅导出提示词）；`1` 数字核对未通过；`2` 用法/读取/AI 不可用。

## 7. 合规与披露

- 生成的文件自带两行声明：来源 JSON、生成命令、数字核对结论；
- 申报材料里建议写一句："本文文字由 AI 辅助整理，数据采集、计算与结论由作者完成，
  文中数字可用 `vent/tools/analyze.py` 与 `vent/tools/ai.py check` 复现核对"；
- 评委若问"这是不是 AI 写的"，可当场跑 `analyze.py` 复现数字、跑 `check` 复现核对——
  这比辩解有用；
- **AI 不得代写研究结论、实验设计、查新结论**；也不得生成"我们做了三组对照实验"这类
  与事实不符的表述（D11 的红线）。

## 8. 红线

1. 不进实时页面、浮层、决策算法（D12）；
2. key 不进仓库、不进 exe、不进 config.ini；
3. 生成文字必须过 `check` 才能进材料；
4. 不把 AI 输出直接当"研究结果"，它只是对已有数字的中文表述；
5. 不联网也要能演示：断网时页面、浮层、`analyze.py` 全部照常工作（AI 是可选增强）。

## 9. 测试

`tests/test_ai.py`（23 项，全部离线）：

- 上下文包含关键事实、标注非实测、百分比变体正确；
- 数字核对：放行报告里的数、拦住编造的数、拒绝未知日期、剥掉行首序号、`--allow` 生效；
- 客户端：无 key 抛 `AIUnavailable`、解析响应、缓存命中不重复请求、网络错误归一；
- 提示词：三道红线在系统消息里；
- CLI：`prompt` 不联网、无 key 降级、生成文件含声明与页脚、编造数字时退出码 1、`check` 两种结果、缺文件退出码 2。
