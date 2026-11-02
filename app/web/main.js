/* 主窗：暗色控制台。数据由 Python 通过 HTTP 快照 + SSE 推入。 */

const COLORS = {
  green: "#30d158",
  greenSoft: "rgba(48, 209, 88, 0.22)",
  amber: "#ffd60a",
  amberSoft: "rgba(255, 214, 10, 0.2)",
  red: "#ff453a",
  redSoft: "rgba(255, 69, 58, 0.2)",
  blue: "#0a84ff",
  blueSoft: "rgba(10, 132, 255, 0.2)",
  grid: "rgba(255, 255, 255, 0.06)",
  axis: "#6b7280",
};

const $ = (id) => document.getElementById(id);

const el = {
  clock: $("clock"),
  sourceKind: $("sourceKind"),
  sourceName: $("sourceName"),
  statusDot: $("statusDot"),
  statusDot2: $("statusDot2"),
  statusLabel: $("statusLabel"),
  statusLabel2: $("statusLabel2"),
  statusAge: $("statusAge"),
  livePill: $("livePill"),
  simBanner: $("simBanner"),
  co2: $("co2"),
  temp: $("temp"),
  rh: $("rh"),
  co2Badge: $("co2Badge"),
  co2Min: $("co2Min"),
  co2Avg: $("co2Avg"),
  co2Max: $("co2Max"),
  co2Sub: $("co2Sub"),
  metaSource: $("metaSource"),
  metaCount: $("metaCount"),
  metaBad: $("metaBad"),
  metaAux: $("metaAux"),
  lastUpdate: $("lastUpdate"),
  range: $("range"),
  linkState: $("linkState"),
  ventPill: $("ventPill"),
  ventAction: $("ventAction"),
  ventNote: $("ventNote"),
  ventFill: $("ventFill"),
  ventMark: $("ventMark"),
  overlay: $("overlay"),
  modal: $("modal"),
  modalBody: $("modalBody"),
  modalClose: $("modalClose"),
};

const state = {
  co2: null,
  temp: null,
  rh: null,
  count: 0,
  bad: 0,
  lastAt: 0,
  status: null,
  alertLevel: "",
};

/* ------------------------------------------------------------------ 工具 */

const format = (value, decimals = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(decimals);

const levelOf = (co2) => {
  if (co2 === null || co2 === undefined) return null;
  if (co2 >= 2000) return "alert";
  if (co2 >= 1000) return "warn";
  return "ok";
};

const LEVEL_TEXT = { ok: "正常", warn: "提醒", alert: "告警" };

const STATE_PILL = {
  LIVE: ["LIVE", "ok"],
  WAITING: ["WAIT", "idle"],
  STALE: ["STALE", "warn"],
  OFFLINE: ["OFFLINE", "alert"],
  ERROR: ["ERROR", "alert"],
  NO_SOURCE: ["IDLE", "idle"],
};

function pulse(node) {
  if (!node) return;
  gsap.fromTo(node, { scale: 1.03 }, { scale: 1, duration: 0.18, ease: "power2.out", overwrite: true });
}

function niceStep(range, target = 5) {
  const raw = range / Math.max(1, target);
  const magnitude = Math.pow(10, Math.floor(Math.log10(raw)));
  const normalized = raw / magnitude;
  let step;
  if (normalized <= 1) step = 1;
  else if (normalized <= 2) step = 2;
  else if (normalized <= 2.5) step = 2.5;
  else if (normalized <= 5) step = 5;
  else step = 10;
  return step * magnitude;
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

/* ------------------------------------------------------------------ 主图 */

class Chart {
  constructor(canvas, options) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.options = Object.assign(
      {
        color: COLORS.green,
        color2: "#64d2ff",
        fill: COLORS.greenSoft,
        min: null,
        minTop: null,
        thresholds: [],
        hours: 2,
        decimals: 0,
        area: true,
        padTop: 14,
        padBottom: 26,
      },
      options
    );
    this.points = [];
    this.progress = 0;
    this.width = 0;
    this.height = 0;

    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(canvas);
    this.resize();
  }

  destroy() {
    this.observer.disconnect();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.width = Math.max(120, rect.width);
    this.height = Math.max(90, rect.height);
    this.canvas.width = Math.round(this.width * dpr);
    this.canvas.height = Math.round(this.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }

  push(t, value, redraw = true) {
    this.points.push({ t, v: value });
    const cap = this.options.hours * 60;
    while (this.points.length > cap) this.points.shift();
    if (redraw) this.draw();
  }

  setHours(hours) {
    this.options.hours = hours;
    const cutoff = this.lastTime() - hours * 3600 * 1000;
    this.points = this.points.filter((p) => p.t >= cutoff);
    this.draw();
  }

  lastTime() {
    return this.points.length ? this.points[this.points.length - 1].t : Date.now();
  }

  reveal(duration = 2.0, ease = "power4.out") {
    if (this.progress >= 1) return;
    gsap.to(this, {
      progress: 1,
      duration,
      ease,
      onUpdate: () => this.draw(),
    });
  }

  draw() {
    const { ctx, width, height } = this;
    ctx.clearRect(0, 0, width, height);
    if (!width || !height) return;

    const padL = 46;
    const padR = 16;
    const padT = this.options.padTop;
    const padB = this.options.padBottom;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;
    if (plotW <= 10 || plotH <= 10) return;

    const t1 = this.lastTime();
    let t0 = t1 - this.options.hours * 3600 * 1000;
    if (this.points.length && this.points[0].t > t0) t0 = this.points[0].t;
    if (t1 - t0 < 60 * 1000) t0 = t1 - 60 * 1000;

    // 只统计窗口内的点，窗口外的旧点不参与坐标轴，也不会把曲线压扁
    const visible = this.points.filter((point) => point.t >= t0);
    const stride = Math.max(1, Math.ceil(visible.length / 600));
    const sampled =
      stride === 1
        ? visible
        : visible.filter((point, index) => index % stride === 0 || index === visible.length - 1);

    let yMin = this.options.min;
    let yMax = null;
    const values = sampled.filter((p) => p.v !== null).map((p) => p.v);
    if (values.length) {
      const lo = Math.min(...values);
      const hi = Math.max(...values);
      const pad = Math.max(1, (hi - lo) * 0.18);
      if (yMin === null) yMin = lo - pad;
      yMax = hi + pad;
      if (this.options.minTop !== null) yMax = Math.max(this.options.minTop, yMax);
    } else {
      if (yMin === null) yMin = 0;
      yMax = yMin + 1;
    }
    if (yMax <= yMin) yMax = yMin + 1;

    const xOf = (t) => padL + ((t - t0) / (t1 - t0)) * plotW;
    const yOf = (v) => padT + (1 - (v - yMin) / (yMax - yMin)) * plotH;

    // 网格与 Y 轴刻度
    const step = niceStep(yMax - yMin, 4);
    const firstTick = Math.ceil(yMin / step) * step;
    ctx.font = '11px "Cascadia Mono", Consolas, monospace';
    ctx.textBaseline = "middle";
    for (let tick = firstTick; tick <= yMax + 1e-9; tick += step) {
      const y = Math.round(yOf(tick)) + 0.5;
      if (y < padT - 1 || y > padT + plotH + 1) continue;
      ctx.beginPath();
      ctx.strokeStyle = COLORS.grid;
      ctx.lineWidth = 1;
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + plotW, y);
      ctx.stroke();

      ctx.fillStyle = COLORS.axis;
      ctx.textAlign = "right";
      ctx.fillText(tick.toFixed(this.options.decimals), padL - 10, y);
    }

    // 时间刻度（左右两端贴边对齐，避免被裁）
    ctx.fillStyle = COLORS.axis;
    ctx.font = '11px "Cascadia Mono", Consolas, monospace';
    for (let i = 0; i <= 2; i += 1) {
      const t = t0 + ((t1 - t0) * i) / 2;
      const d = new Date(t);
      const label = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      ctx.textAlign = i === 0 ? "left" : i === 2 ? "right" : "center";
      const x = i === 0 ? padL : i === 2 ? padL + plotW : padL + plotW / 2;
      ctx.fillText(label, x, height - 8);
    }

    // 阈值线 + 右侧胶囊标签
    this.options.thresholds.forEach((threshold) => {
      if (threshold < yMin || threshold > yMax) return;
      const color = threshold >= 2000 ? COLORS.red : COLORS.amber;
      const y = yOf(threshold);
      ctx.save();
      ctx.setLineDash([3, 5]);
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.5;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + plotW, y);
      ctx.stroke();
      ctx.restore();

      const text = String(threshold);
      ctx.font = '10px "Cascadia Mono", Consolas, monospace';
      const textWidth = ctx.measureText(text).width;
      const boxW = textWidth + 12;
      const boxX = padL + plotW - boxW - 2;
      const boxY = Math.max(padT + 1, y - 18);

      ctx.globalAlpha = 0.14;
      ctx.fillStyle = color;
      roundRect(ctx, boxX, boxY, boxW, 15, 4);
      ctx.fill();
      ctx.globalAlpha = 0.4;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = color;
      ctx.textAlign = "center";
      ctx.fillText(text, boxX + boxW / 2, boxY + 8);
    });

    // 折线 / 面积（null 处断开；按窗口裁剪，从左向右揭示）
    const revealing = this.progress < 1;
    if (revealing) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(padL, padT - 2, plotW * this.progress, plotH + 4);
      ctx.clip();
    }

    const segments = [];
    let current = [];
    sampled.forEach((point) => {
      if (point.v === null) {
        if (current.length) segments.push(current);
        current = [];
      } else {
        current.push(point);
      }
    });
    if (current.length) segments.push(current);

    const gradient = ctx.createLinearGradient(0, padT, 0, padT + plotH);
    gradient.addColorStop(0, this.options.fill);
    gradient.addColorStop(1, "rgba(0, 0, 0, 0)");

    const lineGradient = ctx.createLinearGradient(padL, 0, padL + plotW, 0);
    lineGradient.addColorStop(0, this.options.color);
    lineGradient.addColorStop(1, this.options.color2);

    segments.forEach((segment) => {
      if (this.options.area && segment.length > 1) {
        ctx.beginPath();
        ctx.moveTo(xOf(segment[0].t), padT + plotH);
        segment.forEach((point) => ctx.lineTo(xOf(point.t), yOf(point.v)));
        ctx.lineTo(xOf(segment[segment.length - 1].t), padT + plotH);
        ctx.closePath();
        ctx.fillStyle = gradient;
        ctx.fill();
      }

      if (segment.length === 1) {
        ctx.beginPath();
        ctx.fillStyle = this.options.color;
        ctx.arc(xOf(segment[0].t), yOf(segment[0].v), 2.4, 0, Math.PI * 2);
        ctx.fill();
        return;
      }

      ctx.beginPath();
      segment.forEach((point, index) => {
        const x = xOf(point.t);
        const y = yOf(point.v);
        if (index === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = lineGradient;
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      if (!revealing) {
        ctx.save();
        ctx.shadowColor = this.options.color;
        ctx.shadowBlur = 14;
        ctx.globalAlpha = 0.85;
        ctx.stroke();
        ctx.restore();
      }
      ctx.stroke();
    });

    if (revealing) ctx.restore();

    // 最新点：光晕 + 实心 + 白芯
    const last = sampled[sampled.length - 1];
    if (this.progress >= 1 && last && last.v !== null) {
      const x = xOf(last.t);
      const y = yOf(last.v);
      ctx.beginPath();
      ctx.fillStyle = this.options.color;
      ctx.globalAlpha = 0.16;
      ctx.arc(x, y, 9, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.beginPath();
      ctx.fillStyle = this.options.color;
      ctx.arc(x, y, 3.4, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.fillStyle = "#0b0c0f";
      ctx.arc(x, y, 1.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }
}

/* ------------------------------------------------------------------ 迷你曲线 */

class Spark {
  constructor(canvas, color) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.color = color;
    this.values = [];
    this.width = 0;
    this.height = 0;
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(canvas);
    this.resize();
  }

  destroy() {
    this.observer.disconnect();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.width = Math.max(20, rect.width);
    this.height = Math.max(12, rect.height);
    this.canvas.width = Math.round(this.width * dpr);
    this.canvas.height = Math.round(this.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }

  push(value, redraw = true) {
    if (value === null || value === undefined) return;
    this.values.push(Number(value));
    while (this.values.length > 48) this.values.shift();
    if (redraw) this.draw();
  }

  draw() {
    const { ctx, width, height } = this;
    ctx.clearRect(0, 0, width, height);
    if (!this.values.length) return;

    const lo = Math.min(...this.values);
    const hi = Math.max(...this.values);
    const span = hi - lo || 1;
    const xOf = (i) => (i / Math.max(1, this.values.length - 1)) * (width - 2) + 1;
    const yOf = (v) => height - 3 - ((v - lo) / span) * (height - 6);

    ctx.beginPath();
    this.values.forEach((value, index) => {
      const x = xOf(index);
      const y = yOf(value);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = this.color;
    ctx.lineWidth = 1.5;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.globalAlpha = 0.9;
    ctx.stroke();
    ctx.globalAlpha = 1;

    const lastX = xOf(this.values.length - 1);
    const lastY = yOf(this.values[this.values.length - 1]);
    ctx.beginPath();
    ctx.fillStyle = this.color;
    ctx.arc(lastX, lastY, 2, 0, Math.PI * 2);
    ctx.fill();
  }
}

/* ------------------------------------------------------------------ 初始化 */

const co2Chart = new Chart($("co2Chart"), {
  color: COLORS.green,
  color2: "#64d2ff",
  fill: COLORS.greenSoft,
  min: 400,
  minTop: 1200,
  thresholds: [1000, 2000],
  decimals: 0,
  hours: 2,
});

const tempChart = new Chart($("tempChart"), {
  color: COLORS.amber,
  color2: "#ff9f0a",
  fill: COLORS.amberSoft,
  decimals: 1,
  hours: 2,
  area: true,
  padTop: 10,
  padBottom: 22,
});

const rhSpark = new Spark($("rhSpark"), COLORS.blue);

/* ------------------------------------------------------------------ 渲染 */

function applySample(sample, redraw = true) {
  state.co2 = sample.co2;
  state.temp = sample.temp;
  state.rh = sample.rh;
  state.count += 1;
  state.lastAt = performance.now();

  const t = Date.parse(sample.ts.replace(" ", "T"));
  co2Chart.push(t, sample.co2, redraw);
  if (modalChart) modalChart.push(t, sample.co2, true);
  tempChart.push(t, sample.temp, redraw);
  rhSpark.push(sample.rh, redraw);
}

function updateCo2Stats() {
  const values = co2Chart.points.map((point) => point.v).filter((value) => value !== null);
  if (!values.length) {
    el.co2Min.textContent = "—";
    el.co2Avg.textContent = "—";
    el.co2Max.textContent = "—";
    return;
  }
  let min = Infinity;
  let max = -Infinity;
  let sum = 0;
  values.forEach((value) => {
    min = Math.min(min, value);
    max = Math.max(max, value);
    sum += value;
  });
  el.co2Min.textContent = String(min);
  el.co2Avg.textContent = String(Math.round(sum / values.length));
  el.co2Max.textContent = String(max);
}

function updateBadge() {
  const level = levelOf(state.co2);
  el.co2Badge.textContent = level ? LEVEL_TEXT[level] : "—";
  el.co2Badge.className = `badge ${level || ""}`;
}

function updateDot() {
  let level = "";
  const status = state.status;
  if (status) {
    if (status.state === "LIVE") level = levelOf(state.co2) || "";
    else if (status.state === "WAITING" || status.state === "NO_SOURCE") level = "";
    else if (status.state === "STALE") level = "warn";
    else level = "alert";
  }
  el.statusDot.className = `dot ${level}`;
  el.statusDot2.className = `dot lg ${level}`;
}

function updateMeta() {
  el.metaCount.textContent = String(state.count);
  el.metaBad.textContent = String(state.bad);
}

function updateFooter() {
  updateMeta();
  if (!state.lastAt) {
    el.lastUpdate.textContent = "最后更新 —";
    return;
  }
  const seconds = Math.max(0, Math.round((performance.now() - state.lastAt) / 1000));
  el.lastUpdate.textContent = `最后更新 ${seconds} 秒前`;
  el.statusAge.textContent = `${seconds} 秒前`;
}

function updateVent() {
  const co2 = state.co2;
  const status = state.status;
  const live = status && status.state === "LIVE";
  let level = "idle";
  let action = "等待数据";
  let note = "接通数据后给出开窗建议";

  if (status && !live) {
    action = status.label;
    note = status.detail || "检查数据源与装置";
    level = status.state === "STALE" ? "warn" : "alert";
  } else if (live && (co2 === null || co2 === undefined)) {
    action = "CO₂ 无读数";
    note = "传感器超时，先检查装置再决定是否开窗";
    level = "warn";
  } else if (live) {
    if (co2 < 1000) {
      action = "无需通风";
      note = "低于 1000，保持现状";
      level = "ok";
    } else if (co2 < 2000) {
      action = "建议开窗";
      note = "课间开窗 5 分钟，优先对侧穿堂";
      level = "warn";
    } else {
      action = "立即开窗";
      note = "已超 2000，尽快形成穿堂风";
      level = "alert";
    }
  }

  el.ventAction.textContent = action;
  el.ventAction.className = `vent-action ${level}`;
  el.ventNote.textContent = note;

  const labels = { ok: "良好", warn: "提醒", alert: "告警", idle: "待机" };
  el.ventPill.textContent = labels[level];
  el.ventPill.className = `vent-pill ${level}`;

  const pct =
    !live || co2 === null || co2 === undefined
      ? 0
      : gsap.utils.clamp(0, 100, ((co2 - 400) / (5000 - 400)) * 100);
  el.ventFill.style.width = `${pct}%`;
  el.ventFill.style.background =
    level === "alert" ? COLORS.red : level === "warn" ? COLORS.amber : COLORS.green;
  el.ventMark.style.left = `${pct}%`;
}

function renderValues(sample, silent) {
  const co2Text = sample.co2 === null ? "—" : String(sample.co2);
  if (el.co2.textContent !== co2Text) {
    el.co2.textContent = co2Text;
    if (!silent) pulse(el.co2);
  }
  if (el.temp.textContent !== format(sample.temp)) {
    el.temp.textContent = format(sample.temp);
    if (!silent) pulse(el.temp);
  }
  if (el.rh.textContent !== format(sample.rh)) {
    el.rh.textContent = format(sample.rh);
    if (!silent) pulse(el.rh);
  }

  updateBadge();
  updateDot();
  updateFooter();
  updateVent();
  updateCo2Stats();
}

function setLink(ok) {
  if (!el.linkState) return;
  el.linkState.textContent = ok ? "实时连接" : "重连中…";
  el.linkState.className = ok ? "link ok" : "link warn";
}

/* ------------------------------------------------------------------ API */

window.vm = {
  setSource(info) {
    el.sourceKind.textContent = info.kind === "serial" ? "串口" : "回放";
    el.sourceKind.className = `chip ${info.kind}`;
    el.sourceName.textContent = info.name || "—";
    el.metaSource.textContent = `${info.kind === "serial" ? "串口" : "回放"} · ${info.name || "—"}`;
    el.metaSource.classList.add("accent");
    el.metaAux.textContent = info.aux_port ? `已预留 · ${info.aux_port}` : "未配置";

    if (info.simulated) {
      el.simBanner.style.display = "flex";
      gsap.to(el.simBanner, { height: 30, opacity: 1, duration: 0.35, ease: "power2.out" });
    } else {
      gsap.to(el.simBanner, {
        height: 0,
        opacity: 0,
        duration: 0.2,
        onComplete: () => {
          el.simBanner.style.display = "none";
        },
      });
    }
  },

  pushSample(sample) {
    applySample(sample);
    renderValues(sample, false);
    if (state.count === 1) {
      co2Chart.reveal();
    }
  },

  pushHistory(samples) {
    if (!Array.isArray(samples) || samples.length === 0) return;
    samples.forEach((sample) => applySample(sample, false));
    renderValues(samples[samples.length - 1], true);
    co2Chart.progress = 0;
    co2Chart.draw();
    tempChart.progress = 0;
    tempChart.draw();
    gsap.delayedCall(0.5, () => co2Chart.reveal(2.0, "power4.out"));
    gsap.delayedCall(0.72, () => tempChart.reveal(1.8, "power4.out"));
    rhSpark.draw();
  },

  setStatus(status) {
    state.status = status;
    el.statusLabel.textContent = status.label;
    el.statusLabel2.textContent = status.label;

    const pill = STATE_PILL[status.state] || ["IDLE", "idle"];
    el.livePill.innerHTML = `<i></i>${pill[0]}`;
    el.livePill.className = `live-pill ${pill[1]}`;

    const level =
      status.state === "LIVE"
        ? levelOf(state.co2) || ""
        : status.state === "STALE"
        ? "warn"
        : status.state === "WAITING" || status.state === "NO_SOURCE"
        ? ""
        : "alert";

    if (level === "alert" && state.alertLevel !== "alert") {
      gsap.fromTo(
        [el.statusDot2, el.livePill],
        { scale: 1 },
        { scale: 1.12, duration: 0.35, yoyo: true, repeat: 1, ease: "sine.inOut" }
      );
    }
    state.alertLevel = level;

    updateDot();
    updateFooter();
    updateVent();
  },

  setStats(stats) {
    if (typeof stats.bad_rows === "number") state.bad = stats.bad_rows;
    updateMeta();
  },
};

/* ------------------------------------------------------------------ 交互 */

el.range.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-hours]");
  if (!button) return;
  el.range.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b === button));
  const hours = Number(button.dataset.hours);
  el.co2Sub.textContent = `最近 ${hours} 小时`;
  co2Chart.setHours(hours);
  tempChart.setHours(hours);
  updateCo2Stats();
  gsap.fromTo(
    [$("co2Chart"), $("tempChart")],
    { opacity: 0.35 },
    { opacity: 1, duration: 0.3, ease: "power2.out" }
  );
});

/* ------------------------------------------------------------------ 放大查看 */

let modalChart = null;
let modalSpark = null;

const DETAILS = {
  co2: {
    title: "CO₂ 浓度",
    unit: "ppm",
    decimals: 0,
    color: COLORS.green,
    value: () => state.co2,
    values: () => co2Chart.points.map((point) => point.v).filter((value) => value !== null),
  },
  temp: {
    title: "温度",
    unit: "℃",
    decimals: 1,
    color: COLORS.amber,
    value: () => state.temp,
    values: () => tempChart.points.map((point) => point.v).filter((value) => value !== null),
  },
  rh: {
    title: "湿度",
    unit: "%",
    decimals: 1,
    color: COLORS.blue,
    value: () => state.rh,
    values: () => rhSpark.values.slice(),
  },
};

function showOverlay() {
  el.overlay.classList.add("open");
  document.querySelector(".app").classList.add("blurred");
  gsap.killTweensOf([el.overlay, el.modal]);
  gsap.set(el.modal, { willChange: "transform, opacity" });
  gsap.fromTo(el.overlay, { opacity: 0 }, { opacity: 1, duration: 0.22, ease: "power2.out" });
  gsap.fromTo(
    el.modal,
    { scale: 0.96, y: 12, opacity: 0 },
    { scale: 1, y: 0, opacity: 1, duration: 0.32, ease: "power3.out" }
  );
}

function closeOverlay() {
  if (!el.overlay.classList.contains("open")) return;
  document.querySelector(".app").classList.remove("blurred");
  gsap.killTweensOf([el.overlay, el.modal]);
  gsap.to(el.modal, { scale: 0.97, y: 8, opacity: 0, duration: 0.16, ease: "power2.in" });
  gsap.to(el.overlay, {
    opacity: 0,
    duration: 0.18,
    onComplete: () => {
      el.overlay.classList.remove("open");
      gsap.set(el.modal, { clearProps: "willChange" });
      el.modalBody.innerHTML = "";
      if (modalChart) {
        modalChart.destroy();
        modalChart = null;
      }
      if (modalSpark) {
        modalSpark.destroy();
        modalSpark = null;
      }
    },
  });
}

function openKpiModal(kind) {
  const info = DETAILS[kind];
  if (!info) return;

  const values = info.values();
  const min = values.length ? Math.min(...values) : null;
  const max = values.length ? Math.max(...values) : null;
  const avg = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  const stat = (value) => (value === null ? "—" : Number(value).toFixed(info.decimals));

  el.modalBody.innerHTML = `
    <div class="modal-head">
      <div>
        <div class="modal-title">${info.title}</div>
        <div class="modal-sub">最近 ${values.length} 条 · 点击空白处关闭</div>
      </div>
    </div>
    <div class="modal-kpi">${format(info.value(), info.decimals)}<span class="modal-kpi-unit">${info.unit}</span></div>
    <canvas class="modal-spark" id="modalSpark"></canvas>
    <dl class="modal-stats">
      <div class="modal-stat"><dt>最低</dt><dd>${stat(min)}</dd></div>
      <div class="modal-stat"><dt>平均</dt><dd>${stat(avg)}</dd></div>
      <div class="modal-stat"><dt>最高</dt><dd>${stat(max)}</dd></div>
    </dl>`;

  el.modal.className = "modal modal--kpi";
  showOverlay();

  gsap.delayedCall(0.12, () => {
    const canvas = $("modalSpark");
    if (!canvas) return;
    modalSpark = new Spark(canvas, info.color);
    values.forEach((value) => modalSpark.push(value, false));
    modalSpark.draw();
  });
}

function openChartModal() {
  el.modalBody.innerHTML = `
    <div class="modal-head">
      <div>
        <div class="modal-title">CO₂ 浓度</div>
        <div class="modal-sub" id="modalSub">最近 2 小时 · 点击空白处关闭</div>
      </div>
      <div class="range modal-range" id="modalRange">
        <button data-hours="2" class="active">2 小时</button>
        <button data-hours="24">24 小时</button>
      </div>
    </div>
    <div class="modal-chart-wrap"><canvas id="modalChart"></canvas></div>`;

  el.modal.className = "modal modal--chart";
  showOverlay();

  gsap.delayedCall(0.24, () => {
    const canvas = $("modalChart");
    if (!canvas) return;
    const chart = new Chart(canvas, {
      color: COLORS.green,
      color2: "#64d2ff",
      fill: COLORS.greenSoft,
      min: 400,
      minTop: 1200,
      thresholds: [1000, 2000],
      decimals: 0,
      hours: 2,
    });
    co2Chart.points.forEach((point) => chart.push(point.t, point.v, false));
    chart.progress = 0;
    chart.draw();
    chart.reveal(0.9, "power3.out");
    modalChart = chart;
  });

  $("modalRange").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-hours]");
    if (!button) return;
    $("modalRange")
      .querySelectorAll("button")
      .forEach((item) => item.classList.toggle("active", item === button));
    const hours = Number(button.dataset.hours);
    $("modalSub").textContent = `最近 ${hours} 小时 · 点击空白处关闭`;
    if (modalChart) modalChart.setHours(hours);
  });
}

function openDetail(kind) {
  if (kind === "chart") openChartModal();
  else openKpiModal(kind);
}

document.querySelectorAll("[data-detail]").forEach((node) => {
  node.addEventListener("click", (event) => {
    if (event.target.closest("button")) return;
    openDetail(node.dataset.detail);
  });
});

el.overlay.addEventListener("click", (event) => {
  if (event.target === el.overlay) closeOverlay();
});
el.modalClose.addEventListener("click", closeOverlay);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeOverlay();
});

setInterval(() => {
  const now = new Date();
  el.clock.textContent = [now.getHours(), now.getMinutes(), now.getSeconds()]
    .map((v) => String(v).padStart(2, "0"))
    .join(":");
  updateFooter();
}, 1000);

/* ------------------------------------------------------------------ 入场 */

// 顺序按重要性，时长按卡片面积：越大越慢，避免大块内容"啪"地出现
const ENTER_ORDER = [
  { selector: '.kpi[data-detail="co2"]', rank: 0 },
  { selector: ".vent-card", rank: 1 },
  { selector: ".chart-card", rank: 2 },
  { selector: ".status-card", rank: 3 },
  { selector: '.kpi[data-detail="rh"]', rank: 4 },
  { selector: ".temp-card", rank: 5 },
];

const intro = gsap.timeline({ defaults: { ease: "power3.out" } });
const touched = [];

intro.from("#topbar", { y: -14, opacity: 0, duration: 0.45 }, 0);
intro.from(".statusbar", { opacity: 0, duration: 0.4 }, 0.12);

ENTER_ORDER.forEach(({ selector, rank }) => {
  const node = document.querySelector(selector);
  if (!node) return;

  const rect = node.getBoundingClientRect();
  const area = Math.max(1, rect.width * rect.height);
  const duration = gsap.utils.clamp(0.48, 0.95, 0.42 + area / 900000);
  const start = 0.05 + rank * 0.055;

  gsap.set(node, { willChange: "transform, opacity" });
  intro.fromTo(
    node,
    { opacity: 0, y: 14 },
    { opacity: 1, y: 0, duration, ease: "power3.out" },
    start
  );

  const inner = node.querySelectorAll(
    ".kpi-label, .kpi-value, .kpi-foot, .kpi-stats, .spark, .vent-action, .vent-note, .vent-scale, .card-title, .card-sub, .temp-inline"
  );
  if (inner.length) {
    intro.fromTo(
      inner,
      { opacity: 0, y: 6 },
      {
        opacity: 1,
        y: 0,
        duration: gsap.utils.clamp(0.3, 0.6, 0.28 + area / 1600000),
        stagger: 0.035,
        ease: "power3.out",
      },
      start + Math.min(0.12, duration * 0.3)
    );
  }

  touched.push(node);
  inner.forEach((item) => touched.push(item));
});

intro.eventCallback("onComplete", () => {
  gsap.set(touched, { clearProps: "transform,opacity,willChange" });
});

/* ------------------------------------------------------------------ 接入 */

async function bootstrap() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    const snapshot = await response.json();
    window.vm.setSource(snapshot.source || { kind: "replay", name: "—", simulated: true });
    window.vm.setStatus(snapshot.status);
    window.vm.pushHistory(snapshot.samples);
    window.vm.setStats(snapshot.stats || {});
    setLink(true);
  } catch (error) {
    setLink(false);
  }

  const stream = new EventSource("/events");
  stream.addEventListener("open", () => setLink(true));
  stream.addEventListener("error", () => setLink(false));
  stream.addEventListener("sample", (event) => {
    const payload = JSON.parse(event.data);
    window.vm.pushSample(payload.sample);
    if (payload.stats) window.vm.setStats(payload.stats);
    setLink(true);
  });
  stream.addEventListener("status", (event) => {
    window.vm.setStatus(JSON.parse(event.data).status);
    setLink(true);
  });
  stream.addEventListener("stats", (event) => {
    const payload = JSON.parse(event.data);
    if (payload.stats) window.vm.setStats(payload.stats);
  });
}

bootstrap();
