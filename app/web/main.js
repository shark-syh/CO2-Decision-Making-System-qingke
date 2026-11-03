/* 主窗：暗色控制台。数据由 Python 通过 HTTP 快照 + SSE 推入。 */

const COLORS = {
  green: "#8dc8ab",
  greenSoft: "rgba(141, 200, 171, 0.045)",
  amber: "#d7bc79",
  amberSoft: "rgba(215, 188, 121, 0.06)",
  red: "#ef9389",
  redSoft: "rgba(239, 147, 137, 0.06)",
  blue: "#9bbdc9",
  blueSoft: "rgba(155, 189, 201, 0.06)",
  grid: "rgba(255, 255, 255, 0.045)",
  axis: "#929c97",
};

const $ = (id) => document.getElementById(id);
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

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
  co2Foot: $("co2Foot"),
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
  ventTickWarn: $("ventTickWarn"),
  ventTickAlert: $("ventTickAlert"),
  settingsOpen: $("settingsOpen"),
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
  source: null,
  runtime: {},
  settings: {
    serial_port: "",
    baud: 115200,
    replay: "",
    warn_ppm: 1000,
    alert_ppm: 2000,
    aux_port: "",
  },
};

/* ------------------------------------------------------------------ 工具 */

const format = (value, decimals = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(decimals);

const METER_MIN = 400;
const METER_MAX = 5000;
const REPLAY_SOURCE = "__replay__";

const meterPct = (value) => ((value - METER_MIN) / (METER_MAX - METER_MIN)) * 100;

const escapeHtml = (value) =>
  String(value).replace(/[&<>"']/g, (character) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[character])
  );

const levelOf = (co2) => {
  if (co2 === null || co2 === undefined) return null;
  if (co2 >= Number(state.settings.alert_ppm)) return "alert";
  if (co2 >= Number(state.settings.warn_ppm)) return "warn";
  return "ok";
};

const LEVEL_TEXT = { ok: "正常", warn: "提醒", alert: "告警" };

const STATE_PILL = {
  LIVE: ["实时", "ok"],
  WAITING: ["等待", "idle"],
  STALE: ["延迟", "warn"],
  OFFLINE: ["离线", "alert"],
  ERROR: ["异常", "alert"],
  NO_SOURCE: ["待机", "idle"],
};

const lastPaintAt = new WeakMap();

/**
 * 换字动效：旧值微升淡出 → 换字 → 新值从下方落定。
 * 只在慢节奏时动（距上次换字 > minGap），高速回放直接换字，避免连续闪烁。
 */
function swapText(node, text, { animate = true, minGap = 900, distance = 4, duration = 0.36 } = {}) {
  if (!node || node.textContent === text) return;
  const now = Date.now();
  const previous = lastPaintAt.get(node) || 0;
  lastPaintAt.set(node, now);

  if (!animate || reducedMotion.matches || now - previous < minGap) {
    // 上一次的换字动画可能还在跑：先收干净，避免旧值在动画中点把新值覆盖回去
    gsap.killTweensOf(node);
    node.textContent = text;
    gsap.set(node, { clearProps: "transform,opacity" });
    return;
  }

  gsap.killTweensOf(node);
  gsap.to(node, {
    opacity: 0.35,
    y: -distance * 0.6,
    duration: duration * 0.3,
    ease: "power2.in",
    onComplete: () => {
      // 只在这一步换字：若上面这段被新的更新 kill 掉，文字不会被旧值覆盖
      node.textContent = text;
      gsap.fromTo(
        node,
        { opacity: 0.35, y: distance },
        {
          opacity: 1,
          y: 0,
          duration: duration * 0.7,
          ease: "power2.out",
          onComplete: () => gsap.set(node, { clearProps: "transform,opacity" }),
        }
      );
    },
  });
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
    this.progress = 1;
    this.pulse = 1;
    this.lastPulseAt = 0;
    this.snapshot = null;
    this.width = 0;
    this.height = 0;

    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(canvas);
    this.resize();
  }

  destroy() {
    this.observer.disconnect();
    gsap.killTweensOf(this);
    gsap.killTweensOf(this.canvas);
    this.clearSnapshot();
  }

  clearSnapshot() {
    if (!this.snapshot) return;
    gsap.killTweensOf(this.snapshot);
    this.snapshot.remove();
    this.snapshot = null;
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    this.width = Math.max(120, this.canvas.clientWidth || rect.width);
    this.height = Math.max(90, this.canvas.clientHeight || rect.height);
    this.canvas.width = Math.round(this.width * dpr);
    this.canvas.height = Math.round(this.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }

  push(t, value, redraw = true) {
    this.points.push({ t, v: value });
    const cap = 1440;
    while (this.points.length > cap) this.points.shift();
    if (redraw) {
      this.maybePulse();
      this.draw();
    }
  }

  /** 最新点的一次轻脉冲：慢节奏下每秒最多一次，快回放时几乎不触发。 */
  maybePulse() {
    if (this.progress < 1 || reducedMotion.matches) return;
    const now = Date.now();
    if (now - this.lastPulseAt < 1800) return;
    this.lastPulseAt = now;
    this.pulse = 0;
    gsap.to(this, {
      pulse: 1,
      duration: 0.9,
      ease: "power2.out",
      onUpdate: () => this.draw(),
    });
  }

  setHours(hours) {
    if (this.options.hours === hours) return;
    this.clearSnapshot();
    gsap.killTweensOf(this.canvas);
    if (!reducedMotion.matches) {
      const snapshot = document.createElement("canvas");
      snapshot.width = this.canvas.width;
      snapshot.height = this.canvas.height;
      snapshot.className = "chart-snapshot";
      snapshot.setAttribute("aria-hidden", "true");
      snapshot.getContext("2d").drawImage(this.canvas, 0, 0);
      this.canvas.parentElement.append(snapshot);
      this.snapshot = snapshot;
      gsap.to(snapshot, { opacity: 0, duration: 0.24, ease: "power2.out", onComplete: () => {
        snapshot.remove();
        if (this.snapshot === snapshot) this.snapshot = null;
      } });
      gsap.fromTo(this.canvas, { opacity: 0.2 }, { opacity: 1, duration: 0.24, ease: "power2.out" });
    } else {
      this.canvas.style.opacity = "1";
    }
    this.options.hours = hours;
    this.draw();
  }

  visiblePoints() {
    const cutoff = this.lastTime() - this.options.hours * 3600 * 1000;
    return this.points.filter((point) => point.t >= cutoff);
  }

  lastTime() {
    return this.points.length ? this.points[this.points.length - 1].t : Date.now();
  }

  reveal(duration = 0.45, ease = "power2.out") {
    if (reducedMotion.matches) {
      this.progress = 1;
      this.draw();
      return;
    }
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
        : visible.filter((point, index) =>
            index % stride === 0 || index === visible.length - 1 || point.v === null ||
            visible[index - 1]?.v === null || visible[index + 1]?.v === null);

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
    ctx.font = '11px "Segoe UI", "Microsoft YaHei UI", sans-serif';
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
    ctx.font = '11px "Segoe UI", "Microsoft YaHei UI", sans-serif';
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
      ctx.font = '11px "Segoe UI", "Microsoft YaHei UI", sans-serif';
      const textWidth = ctx.measureText(text).width;
      const boxW = textWidth + 12;
      const boxX = padL + plotW - boxW - 2;
      const boxY = Math.max(padT + 1, y - 18);

      ctx.globalAlpha = 0.1;
      ctx.fillStyle = color;
      roundRect(ctx, boxX, boxY, boxW, 15, 4);
      ctx.fill();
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
      ctx.strokeStyle = this.options.color;
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.stroke();
    });

    if (revealing) ctx.restore();

    // 最新点
    const last = sampled[sampled.length - 1];
    if (this.progress >= 1 && last && last.v !== null) {
      const x = xOf(last.t);
      const y = yOf(last.v);
      if (this.pulse < 1) {
        ctx.beginPath();
        ctx.fillStyle = this.options.color;
        ctx.globalAlpha = 0.16 * (1 - this.pulse);
        ctx.arc(x, y, 3 + 11 * this.pulse, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      ctx.beginPath();
      ctx.fillStyle = this.options.color;
      ctx.globalAlpha = 0.12;
      ctx.arc(x, y, 6, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.beginPath();
      ctx.fillStyle = this.options.color;
      ctx.arc(x, y, 3, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.fillStyle = "#0b0c0f";
      ctx.arc(x, y, 1.1, 0, Math.PI * 2);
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
  const values = co2Chart.visiblePoints().map((point) => point.v).filter((value) => value !== null);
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
  if ((level || "") !== el.co2Badge.dataset.level) {
    el.co2Badge.dataset.level = level || "";
    if (!reducedMotion.matches) {
      gsap.fromTo(
        el.co2Badge,
        { scale: 0.94, opacity: 0.6 },
        { scale: 1, opacity: 1, duration: 0.32, ease: "power2.out", overwrite: true }
      );
    }
  }
  el.co2Badge.textContent = level ? LEVEL_TEXT[level] : "—";
  el.co2Badge.className = `badge ${level || ""}`;
}

function updateDot() {
  let level = "";
  const status = state.status;
  if (status) {
    if (status.state === "LIVE") level = "ok";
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
    const warn = Number(state.settings.warn_ppm) || 1000;
    const alert = Number(state.settings.alert_ppm) || 2000;
    if (co2 < warn) {
      action = "无需通风";
      note = `低于 ${warn}，保持现状`;
      level = "ok";
    } else if (co2 < alert) {
      action = "建议开窗";
      note = "课间开窗 5 分钟，优先对侧穿堂";
      level = "warn";
    } else {
      action = "立即开窗";
      note = `已超 ${alert}，尽快形成穿堂风`;
      level = "alert";
    }
  }

  swapText(el.ventAction, action, { distance: 5, duration: 0.4 });
  swapText(el.ventNote, note, { distance: 2, duration: 0.3 });
  el.ventAction.className = `vent-action ${level}`;

  const labels = { ok: "良好", warn: "提醒", alert: "告警", idle: "待机" };
  el.ventPill.textContent = labels[level];
  el.ventPill.className = `vent-pill ${level}`;

  const pct =
    !live || co2 === null || co2 === undefined
      ? 0
      : gsap.utils.clamp(0, 100, meterPct(co2));
  el.ventFill.style.transform = `scaleX(${pct / 100})`;
  el.ventFill.style.background =
    level === "alert" ? COLORS.red : level === "warn" ? COLORS.amber : COLORS.green;
  el.ventMark.style.transform = `translateX(${pct}%)`;
}

function applySettings(settings) {
  if (!settings || typeof settings !== "object") return;
  state.settings = { ...state.settings, ...settings };

  const warn = Number(state.settings.warn_ppm);
  const alert = Number(state.settings.alert_ppm);
  if (Number.isFinite(warn) && Number.isFinite(alert)) {
    co2Chart.options.thresholds = [warn, alert];
    co2Chart.draw();
    if (modalChart) {
      modalChart.options.thresholds = [warn, alert];
      modalChart.draw();
    }
    if (el.co2Foot) el.co2Foot.innerHTML = `阈值 <b>${warn}</b> 提醒 · <b>${alert}</b> 告警`;
    if (el.ventTickWarn) el.ventTickWarn.style.left = `${meterPct(warn)}%`;
    if (el.ventTickAlert) el.ventTickAlert.style.left = `${meterPct(alert)}%`;
  }

  updateBadge();
  updateVent();
}

function renderValues(sample, silent) {
  swapText(el.co2, format(sample.co2, 0), { animate: !silent, distance: 5, minGap: 2500 });
  swapText(el.temp, format(sample.temp), { animate: !silent, distance: 3, minGap: 2500 });
  swapText(el.rh, format(sample.rh), { animate: !silent, distance: 3, minGap: 2500 });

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
    state.source = info;
    el.sourceKind.textContent = info.kind === "serial" ? "串口" : "回放";
    el.sourceKind.className = `chip ${info.kind}`;
    el.sourceName.textContent = info.name || "—";
    el.metaSource.textContent = `${info.kind === "serial" ? "串口" : "回放"} · ${info.name || "—"}`;
    el.metaSource.classList.add("accent");
    el.metaAux.textContent = info.aux_port ? `已预留 · ${info.aux_port}` : "未配置";

    if (info.simulated) {
      el.simBanner.style.display = "flex";
      if (reducedMotion.matches) {
        el.simBanner.style.height = "28px";
        el.simBanner.style.opacity = "1";
      } else {
        gsap.fromTo(
          el.simBanner,
          { height: 0, opacity: 0 },
          { height: 28, opacity: 1, duration: 0.42, ease: "power2.out" }
        );
      }
    } else {
      el.simBanner.style.display = "none";
      el.simBanner.style.height = "0";
      el.simBanner.style.opacity = "0";
    }
    document.querySelector(".key.ok").textContent = info.simulated ? "回放" : "实测";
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
    co2Chart.progress = 1;
    co2Chart.draw();
    tempChart.progress = 1;
    tempChart.draw();
    rhSpark.draw();
  },

  setStatus(status) {
    state.status = status;
    swapText(el.statusLabel, status.label, { distance: 3, duration: 0.34, minGap: 700 });
    swapText(el.statusLabel2, status.label, { distance: 3, duration: 0.34, minGap: 700 });

    const pill = STATE_PILL[status.state] || ["IDLE", "idle"];
    if (el.livePill.dataset.state !== status.state) {
      el.livePill.dataset.state = status.state;
      el.livePill.innerHTML = `<i></i>${pill[0]}`;
    }
    el.livePill.className = `live-pill ${pill[1]}`;

    const level =
      status.state === "LIVE"
        ? "ok"
        : status.state === "STALE"
        ? "warn"
        : status.state === "WAITING" || status.state === "NO_SOURCE"
        ? ""
        : "alert";

    if (!reducedMotion.matches && level === "alert" && state.alertLevel !== "alert") {
      gsap.fromTo(
        [el.statusDot2, el.livePill],
        { scale: 1 },
        { scale: 1.08, duration: 0.12, yoyo: true, repeat: 1, ease: "sine.inOut", overwrite: true }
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

  setSettings(settings) {
    applySettings(settings);
  },

  setRuntime(runtime) {
    state.runtime = runtime && typeof runtime === "object" ? runtime : {};
  },
};

/* ------------------------------------------------------------------ 交互 */

function syncRange(range, hours) {
  let indicator = range.querySelector(".range-indicator");
  if (!indicator) {
    indicator = document.createElement("span");
    indicator.className = "range-indicator";
    indicator.setAttribute("aria-hidden", "true");
    range.prepend(indicator);
    range.setAttribute("role", "group");
    range.setAttribute("aria-label", "图表时间范围");
  }
  range.querySelectorAll("button").forEach((button, index) => {
    const active = Number(button.dataset.hours) === hours;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
    if (active) indicator.style.transform = `translateX(${index * 100}%)`;
  });
}

syncRange(el.range, 2);
el.range.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-hours]");
  if (!button) return;
  const hours = Number(button.dataset.hours);
  syncRange(el.range, hours);
  el.co2Sub.textContent = `最近 ${hours} 小时`;
  co2Chart.setHours(hours);
  tempChart.setHours(hours);
  updateCo2Stats();
});

/* ------------------------------------------------------------------ 放大查看 */

let modalChart = null;
let modalSpark = null;
let modalCleanup = null;
let returnFocus = null;

function destroyModalCharts() {
  if (modalChart) modalChart.destroy();
  if (modalSpark) modalSpark.destroy();
  modalChart = null;
  modalSpark = null;
}

const DETAILS = {
  co2: {
    title: "CO₂ 浓度",
    unit: "ppm",
    decimals: 0,
    color: COLORS.green,
    value: () => state.co2,
    values: () => co2Chart.visiblePoints().map((point) => point.v).filter((value) => value !== null),
  },
  temp: {
    title: "温度",
    unit: "℃",
    decimals: 1,
    color: COLORS.amber,
    value: () => state.temp,
    values: () => tempChart.visiblePoints().map((point) => point.v).filter((value) => value !== null),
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
  if (modalCleanup) modalCleanup.kill();
  returnFocus = document.activeElement;
  el.overlay.classList.add("open");
  el.overlay.setAttribute("aria-hidden", "false");
  document.querySelector(".app").inert = true;
  el.modalClose.focus({ preventScroll: true });
}

function closeOverlay() {
  if (!el.overlay.classList.contains("open")) return;
  el.overlay.classList.remove("open");
  el.overlay.setAttribute("aria-hidden", "true");
  document.querySelector(".app").inert = false;
  if (returnFocus && returnFocus.isConnected) returnFocus.focus({ preventScroll: true });
  modalCleanup = gsap.delayedCall(0.22, () => {
    destroyModalCharts();
    el.modalBody.innerHTML = "";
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
        <div class="modal-title" id="modalTitle">${info.title}</div>
        <div class="modal-sub">最近 ${values.length} 条</div>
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

  {
    const canvas = $("modalSpark");
    if (!canvas) return;
    modalSpark = new Spark(canvas, info.color);
    values.forEach((value) => modalSpark.push(value, false));
    modalSpark.draw();
  }
}

function openChartModal() {
  const hours = co2Chart.options.hours;
  el.modalBody.innerHTML = `
    <div class="modal-head">
      <div>
        <div class="modal-title" id="modalTitle">CO₂ 浓度</div>
        <div class="modal-sub" id="modalSub">最近 ${hours} 小时</div>
      </div>
      <div class="range modal-range" id="modalRange">
        <button data-hours="2" class="active">2 小时</button>
        <button data-hours="24">24 小时</button>
      </div>
    </div>
    <div class="modal-chart-wrap"><canvas id="modalChart"></canvas></div>`;

  el.modal.className = "modal modal--chart";
  showOverlay();

  {
    const canvas = $("modalChart");
    if (!canvas) return;
    const chart = new Chart(canvas, {
      color: COLORS.green,
      color2: "#64d2ff",
      fill: COLORS.greenSoft,
      min: 400,
      minTop: 1200,
      thresholds: [
        Number(state.settings.warn_ppm) || 1000,
        Number(state.settings.alert_ppm) || 2000,
      ],
      decimals: 0,
      hours,
    });
    co2Chart.points.forEach((point) => chart.push(point.t, point.v, false));
    chart.progress = 1;
    chart.draw();
    modalChart = chart;
  }

  syncRange($("modalRange"), hours);

  $("modalRange").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-hours]");
    if (!button) return;
    const hours = Number(button.dataset.hours);
    syncRange($("modalRange"), hours);
    $("modalSub").textContent = `最近 ${hours} 小时`;
    if (modalChart) modalChart.setHours(hours);
  });
}

function openDetail(kind) {
  destroyModalCharts();
  if (kind === "chart") openChartModal();
  else openKpiModal(kind);
}

/* ------------------------------------------------------------------ 设置 */

async function loadPorts(select, current) {
  try {
    const response = await fetch("/api/ports", { cache: "no-store" });
    const payload = await response.json();
    const ports = Array.isArray(payload.ports) ? payload.ports : [];
    const known = new Set([...select.options].map((option) => option.value));
    ports.forEach((item) => {
      if (!item || !item.device || known.has(item.device)) return;
      const description = String(item.description || "").trim();
      const option = document.createElement("option");
      option.value = item.device;
      option.dataset.port = "1";
      option.textContent =
        description && description.toLowerCase() !== "n/a"
          ? `${item.device} · ${description}`
          : item.device;
      select.append(option);
      known.add(item.device);
    });
    if (current && known.has(current)) select.value = current;
  } catch (error) {
    // 枚举失败不阻断：下拉里仍有“回放”和已保存的串口
  }
}

function openSettings() {
  destroyModalCharts();
  const current = state.settings || {};
  const runtime = state.runtime || {};
  const warn = Number(current.warn_ppm) || 1000;
  const alert = Number(current.alert_ppm) || 2000;
  const serial = current.serial_port || "";
  const replay = current.replay || (runtime.kind === "replay" ? runtime.replay : "") || "";

  const running =
    runtime.kind === "serial"
      ? `串口 ${runtime.serial_port || "—"}`
      : `回放 ${(runtime.replay || "").split(/[\\/]/).pop() || "样例文件"}`;

  const serialOption = serial
    ? `<option value="${escapeHtml(serial)}" selected>${escapeHtml(serial)}（已保存）</option>`
    : "";

  el.modalBody.innerHTML = `
    <div class="modal-head">
      <div>
        <div class="modal-title" id="modalTitle">设置</div>
        <div class="modal-sub">保存在程序同目录 config.ini · 当前运行：${escapeHtml(running)}</div>
      </div>
    </div>
    <div class="settings-form">
      <label class="field">
        <span class="field-label">下次启动的数据源</span>
        <select id="settingsSource">
          <option value="${REPLAY_SOURCE}">回放 CSV（非实测）</option>
          ${serialOption}
        </select>
      </label>
      <label class="field">
        <span class="field-label">回放文件</span>
        <input id="settingsReplay" type="text" spellcheck="false" value="${escapeHtml(replay)}" placeholder="留空则用自带样例">
      </label>
      <div class="field-row">
        <label class="field">
          <span class="field-label">提醒阈值（ppm）</span>
          <input id="settingsWarn" type="number" min="400" max="5000" step="50" value="${warn}">
        </label>
        <label class="field">
          <span class="field-label">告警阈值（ppm）</span>
          <input id="settingsAlert" type="number" min="400" max="5000" step="50" value="${alert}">
        </label>
      </div>
      <p class="settings-note" id="settingsNote">阈值保存后立即生效；串口 / 回放文件在下次启动时生效。</p>
      <p class="settings-error" id="settingsError" hidden></p>
      <div class="settings-actions">
        <button class="btn ghost" id="settingsCancel" type="button">取消</button>
        <button class="btn primary" id="settingsSave" type="button">保存</button>
      </div>
    </div>`;

  el.modal.className = "modal modal--settings";
  showOverlay();

  const sourceSelect = $("settingsSource");
  const replayInput = $("settingsReplay");
  const syncReplayState = () => {
    const replayMode = sourceSelect.value === REPLAY_SOURCE;
    replayInput.disabled = !replayMode;
    replayInput.classList.toggle("is-disabled", !replayMode);
  };
  sourceSelect.addEventListener("change", syncReplayState);
  syncReplayState();

  $("settingsCancel").addEventListener("click", closeOverlay);
  $("settingsSave").addEventListener("click", () =>
    saveSettings(sourceSelect, replayInput, $("settingsWarn"), $("settingsAlert"))
  );

  loadPorts(sourceSelect, serial);
  sourceSelect.focus({ preventScroll: true });
}

async function saveSettings(sourceSelect, replayInput, warnInput, alertInput) {
  const errorNode = $("settingsError");
  const noteNode = $("settingsNote");
  const fail = (message) => {
    errorNode.textContent = message;
    errorNode.hidden = false;
  };
  errorNode.hidden = true;

  const warn = Number(warnInput.value);
  const alert = Number(alertInput.value);
  if (!Number.isInteger(warn) || !Number.isInteger(alert) || warn < 400 || alert > 5000 || warn >= alert) {
    fail("阈值需为 400–5000 的整数，且提醒必须小于告警");
    return;
  }

  const source = sourceSelect.value;
  const payload = {
    serial_port: source === REPLAY_SOURCE ? "" : source,
    replay: replayInput.value.trim(),
    warn_ppm: warn,
    alert_ppm: alert,
  };

  try {
    const response = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const fallback =
        response.status === 404 || response.status === 501
          ? "本地服务没有设置接口（版本过旧），请重启程序后再试"
          : `保存失败（HTTP ${response.status}）`;
      fail(data.error || fallback);
      return;
    }
    applySettings(data.settings || payload);
    noteNode.textContent = "已保存。数据源改动重启程序后生效。";
    errorNode.hidden = true;
    setTimeout(closeOverlay, 500);
  } catch (error) {
    fail("无法连接本地服务，设置未保存");
  }
}

function attachPress(node) {
  if (reducedMotion.matches) return;
  const press = () => gsap.to(node, { scale: 0.997, duration: 0.12, ease: "power2.out", overwrite: true });
  const release = () => gsap.to(node, { scale: 1, duration: 0.2, ease: "power2.out", overwrite: true });
  node.addEventListener("pointerdown", press);
  ["pointerup", "pointerleave", "pointercancel"].forEach((name) => node.addEventListener(name, release));
}

document.querySelectorAll("[data-detail]").forEach((node) => {
  node.tabIndex = 0;
  node.setAttribute("role", "button");
  node.setAttribute("aria-haspopup", "dialog");
  if (!node.hasAttribute("aria-label")) {
    node.setAttribute("aria-label", `查看${node.querySelector(".kpi-label, .card-title").textContent}详情`);
  }
  attachPress(node);
  node.addEventListener("keydown", (event) => {
    if (event.target !== node || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    openDetail(node.dataset.detail);
  });
  node.addEventListener("click", (event) => {
    if (event.target.closest("button")) return;
    openDetail(node.dataset.detail);
  });
});

el.settingsOpen.addEventListener("click", openSettings);
el.overlay.addEventListener("click", (event) => {
  if (event.target === el.overlay) closeOverlay();
});
el.modalClose.addEventListener("click", closeOverlay);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeOverlay();
  if (event.key === "Tab" && el.overlay.classList.contains("open")) {
    const focusable = [
      el.modalClose,
      ...el.modalBody.querySelectorAll("button, input, select, textarea, a[href]"),
    ].filter((node) => !node.disabled);
    if (!focusable.length) return;
    const index = focusable.indexOf(document.activeElement);
    const next = (index + (event.shiftKey ? -1 : 1) + focusable.length) % focusable.length;
    event.preventDefault();
    focusable[next].focus();
  }
});

setInterval(() => {
  const now = new Date();
  el.clock.textContent = [now.getHours(), now.getMinutes(), now.getSeconds()]
    .map((v) => String(v).padStart(2, "0"))
    .join(":");
  updateFooter();
}, 1000);

/* 首屏：队列很短，0.5 s 内全部落定；刷新不重播，避免把"实时监测"做成片头。 */
function playEntrance() {
  if (reducedMotion.matches) return;
  const cards = gsap.utils.toArray("[data-enter]");
  if (!cards.length) return;
  gsap.set([".topbar", ".statusbar"], { opacity: 0 });
  gsap
    .timeline({ defaults: { ease: "power2.out" } })
    .to([".topbar", ".statusbar"], { opacity: 1, duration: 0.34 }, 0)
    .from(cards, { y: 10, opacity: 0, duration: 0.42, stagger: 0.04, clearProps: "transform,opacity" }, 0.06);
}

playEntrance();

/* ------------------------------------------------------------------ 接入 */

async function bootstrap() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    const snapshot = await response.json();
    window.vm.setSource(snapshot.source || { kind: "replay", name: "—", simulated: true });
    window.vm.setRuntime(snapshot.runtime || {});
    window.vm.setSettings(snapshot.settings || {});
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
  stream.addEventListener("settings", (event) => {
    const payload = JSON.parse(event.data);
    if (payload.settings) window.vm.setSettings(payload.settings);
  });
}

bootstrap();
