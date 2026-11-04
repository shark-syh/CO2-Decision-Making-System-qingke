# 单 exe 重打包与实跑记录（2026-11-04 14:02）

## 为什么重打

昨天 21:57 那个包确实包含了 11-03 最后一处修复（归档里有 `app.pagewatch`，是 commit `4ff53f0`
新增的模块），但它不是今天代码打出来的，而且版本资源还停在 `0.1.0`：

- 今天 P8/P9 改了 `app/server.py`（`load_samples` / `is_simulated` 抽到 `app/dataset.py`），
  属于运行时路径，虽然行为等价，包内仍是旧实现；
- `docs/使用说明.txt` 与 `docs/媒体机验收清单.txt` 都还写着 0.1.0，镜像日志头也是 `# app=v0.1`，
  与代码（tag `v0.8`）对不上。

## 结果

| 项 | 值 |
|---|---|
| 产物 | `dist\VentMonitor.exe`，44,118,012 B（42.1 MB），构建于 2026-11-04 14:02:42 |
| 版本资源 | `FileVersion 0.8.0.0` / `ProductVersion 0.8.0.0`（重打前为 0.1.0.0） |
| 归档内容 | 含 `app.pagewatch`（11-03 修复）、`app.dataset`（今日重构）；**不含** `app.analysis` / `app.ai`（离线层不进包） |
| 镜像日志头 | `# app=v0.8.0,src=serial,port=COMx` |
| 使用说明 | 随包复制，版本行已改为 0.8.0（2026-11-04） |

## 实跑验证（隔离目录 `C:\Users\hw\vent_test`，非工作区）

1. `VentMonitor.exe --check good_2h.csv --quiet`
   → 退出码 **0**，`check_report.txt` 生成，结论 `PASS（0 ERROR / 0 WARN）`。
2. `VentMonitor.exe --no-browser --replay good_2h.csv --interval 0.05 --preload 20 --port 8799`
   → `GET /api/state` 返回 `status.state = LIVE`，20 条样本，坏行 0，设置项齐全；
   `taskkill /T` 后无残留进程。
3. 中文路径：把 exe 放到 `C:\Users\hw\测试目录\科技创新大赛\` 下运行同样正常，
   说明中文目录/文件名不影响启动。

## 注意（环境限制，不是 exe 缺陷）

在工作区 `C:\Users\hw\Desktop\科技创新大赛\vent\` 里直接运行 exe，会报
`[PYI-xxxx:ERROR] Could not create temporary directory!` 并退出 -1：
这套工作区沙箱下，子进程的 `TEMP` 被重定向/限制，PyInstaller 的 onefile 解包失败。
**复制到普通目录（如 `D:\教室通风\`）再运行即可**，教室多媒体机不受影响。

## 仍未做

- 干净机（没装 Python 的 Win10/11）双击验收：需要人工在另一台机器上做，
  记录表见 `docs/媒体机验收清单.txt`；
- 真实串口（装置未插上）：见 P6 联调清单。

---

## 验收包（2026-11-04 17:51）

在重打 exe 之后另做一个带版本号的验收包，不覆盖桌面上的旧包：

| 项 | 值 |
|---|---|
| 文件 | `C:\Users\hw\Desktop\教室通风-媒体机验收包-v0.8.0.zip` |
| 大小 | 41.6 MB（压缩后）/ 44.1 MB（exe） |
| SHA256 | `D06334BA61355738F0FD0C79E2D9D64BCED7A93F1E31D3CADE6F118ABF1917F8` |
| 内容 | VentMonitor.exe、使用说明.txt、验收清单.txt、浮层兼容检查.txt、构建信息.txt、校验样例（正例/反例）、两张界面示意图 |

### 包内自检（解压到普通目录后实跑）

- `VentMonitor.exe` 版本资源：`0.8.0.0`；
- `--check 校验样例\20261103.csv --quiet` → 退出码 **0**，`PASS（0 ERROR / 0 WARN）`；
- `--check 校验样例-反例\20261103.csv --quiet` → 退出码 **1**，`FAIL（1 ERROR）`，命中 **R5**（CO₂ 写成 0）；
- `使用说明.txt`、`验收清单.txt` 的版本行均为 0.8.0（2026-11-04）。

### 旧包

`教室通风-媒体机验收包.zip`（2026-11-03 21:57，41.6 MB）是**上一版**：版本资源 0.1.0、
exe SHA256 `C317FD3F…12E71`、构建信息写"0.1.0 / 4ff53f0 / v0.6.1"。
它包含 11-03 的修复，但版本号与今天代码不一致，**不要拿去当最新版用**。

## v0.8.2 浮层左键修复（2026-11-04 21:29）

**现象**：点顶部胶囊没有任何反应，打不开网页。

**两处原因**
1. `open_dashboard()` 里 `if hub.subscriber_count() > 0: return`——页面已开就什么都不做。
   但浮层能活着本身往往说明页面开着（关页 3–5 秒程序就退出），所以这个按钮几乎永远失效；
2. 浮层的子控件（CO₂ 文字、圆点、分割线）默认接收鼠标事件，点在文字上不一定传到浮层本体，
   只有点边缘空白才有反应。

**修复**
- 页面已开：按窗口标题（`教室通风`）找到浏览器窗口，`ShowWindow(SW_RESTORE)` +
  `AttachThreadInput` + `SetForegroundWindow` 把它提到前台；找不到才新开标签；
- 子控件设 `WA_TransparentForMouseEvents`，点哪里都算点浮层；
- 新增 8 项测试（`tests/test_open_page.py`、`tests/test_island.py` 子控件透明），全套 264 项通过；
- 用独立 Qt 探针实测：向浮层窗口 `PostMessage` 左键按下/抬起，回调命中 1 次，确认点击链路通。

**产物**
| 项 | 值 |
|---|---|
| exe | 44,120,773 B，版本 `0.8.2.0`，SHA256 `6A848EF4E002DE30E612DCD5A13894BE4EA015750134F6D3436E42F6C832F18F` |
| 包 | `教室通风-媒体机验收包-v0.8.2.zip`，SHA256 `E15CC2F784BE4278395980528077F08409B525966FF7787B0206A1E8934E5D23` |
| 包内自检 | `--check` 正例退出码 0、反例退出码 1；`VersionInfo 0.8.2.0` |
| 文档 | 新增 `docs/浮层兼容检查.txt`（纳入版本库，随包分发），左键一项改为"没开就打开、已开就提到前台" |
