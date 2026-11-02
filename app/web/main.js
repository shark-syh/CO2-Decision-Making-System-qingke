/* 主窗：数据渲染 + 图表 + GSAP 入场。数据由 Python 通过 window.vm.* 推入。 */

const COLORS = {
  grid: "#EDF1F5",
  axis: "#98A2B3",
  ok: "#12B76A",
  warn: "#F79009",
  alert: "#F04438",
  temp: "#F79009",
};

const $ = (id) => document.getElementById(id);

const el = {
  clock: $("clock"),
  sourceKind: $("sourceKind"),
  sourceName: $("sourceName"),
  statusDot: $("statusDot"),
  statusLabel: $("statusLabel"),
  statusDetail: $("statusDetail"),
  simBanner: $("simBanner"),
  co2: $("co2"),
  temp: $("temp"),
  rh: $("rh"),
  co2Badge: $("co2Badge"),
  tempMeta: $("tempMeta"),
  lastUpdate: $("lastUpdate"),
  todayCount: $("todayCount"),
  badRows: $("badRows"),
  range: $("range"),
  linkState: $("linkState"),
};

const state = {
  co2: null,
  temp: null,
  rh: null,
  count: 0,
  bad: 0,
  lastAt: 0,
  status: null,
};

/* ------------------------------------------------------------------ 图表 */

class Chart {
  constructor(canvas, options) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.options = Object.assign(
      {
        color: COLORS.ok,
        min: null,
        max: null,
        thresholds: [],
        hours: 2,
        decimals: 0,
        unit: "",
      },
      options
    );
    this.points = [];
    this.progress = 0;
    this.width = 0;
    this.height = 0;

    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    this.width = Math.max(120, rect.width);
    this.height = Math.max(90, rect.height);
    this.canvas.width = Math.round(this.width * dpr);
    this.canvas.height = Math.round(this.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }

  push(t, value) {
    this.points.push({ t, v: value });
    const cap = this.options.hours * 60;
    while (this.points.length > cap) this.points.shift();
    this.draw();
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

  reveal() {
    if (this.progress >= 1) return;
    gsap.to(this, {
      progress: 1,
      duration: 1.0,
      ease: "power2.out",
      onUpdate: () => this.draw(),
    });
  }

  draw() {
    const { ctx, width, height } = this;
    ctx.clearRect(0, 0, width, height);
    if (!width || !height) return;

    const padL = 46;
    const padR = 12;
    const padT = 10;
    const padB = 22;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;
    if (plotW <= 4 || plotH <= 4) return;

    const t1 = this.lastTime();
    const t0 = t1 - this.options.hours * 3600 * 1000;
    const visible = this.points;

    let values = visible.filter((p) => p.v !== null).map((p) => p.v);
    let yMin = this.options.min;
    let yMax = this.options.max;
    if (values.length) {
      const lo = Math.min(...values);
      const hi = Math.max(...values);
      if (yMin === null) yMin = lo - 1;
      if (yMax === null) yMax = hi + 1;
    }
    if (yMin === null) yMin = 0;
    if (yMax === null) yMax = yMin + 1;
    if (yMax <= yMin) yMax = yMin + 1;

    const xOf = (t) => padL + ((t - t0) / (t1 - t0)) * plotW;
    const yOf = (v) => padT + (1 - (v - yMin) / (yMax - yMin)) * plotH;

    // 横向网格 + y 轴刻度
    ctx.font = '11px "Microsoft YaHei UI", "Segoe UI", sans-serif';
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 3; i += 1) {
      const y = padT + (plotH * i) / 3;
      const value = yMax - ((yMax - yMin) * i) / 3;
      ctx.beginPath();
      ctx.strokeStyle = COLORS.grid;
      ctx.lineWidth = 1;
      ctx.moveTo(padL, Math.round(y) + 0.5);
      ctx.lineTo(padL + plotW, Math.round(y) + 0.5);
      ctx.stroke();

      ctx.fillStyle = COLORS.axis;
      ctx.textAlign = "right";
      ctx.fillText(value.toFixed(this.options.decimals), padL - 8, y);
    }

    // 时间刻度
    ctx.textAlign = "center";
    ctx.fillStyle = COLORS.axis;
    for (let i = 0; i <= 2; i += 1) {
      const t = t0 + ((t1 - t0) * i) / 2;
      const x = padL + (plotW * i) / 2;
      const d = new Date(t);
      const label = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      ctx.fillText(label, x, height - 9);
    }

    // 阈值线
    this.options.thresholds.forEach((threshold) => {
      const color = threshold >= 2000 ? COLORS.alert : COLORS.warn;
      const y = yOf(threshold);
      if (y < padT - 2 || y > padT + plotH + 2) return;
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.55;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + plotW, y);
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = color;
      ctx.textAlign = "left";
      ctx.fillText(String(threshold), padL + 4, y - 7);
    });

    // 折线（null 断线）
    const count = Math.max(0, Math.ceil(visible.length * this.progress));
    ctx.strokeStyle = this.options.color;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.beginPath();
    let penDown = false;
    for (let i = 0; i < count; i += 1) {
      const point = visible[i];
      if (point.v === null) {
        penDown = false;
        continue;
      }
      const x = xOf(point.t);
      const y = yOf(point.v);
      if (!penDown) {
        ctx.moveTo(x, y);
        penDown = true;
      } else {
        ctx.lineTo(x, y);
      }
    }
    ctx.stroke();

    // 最新点
    const last = visible[visible.length - 1];
    if (this.progress >= 1 && last && last.v !== null) {
      const x = xOf(last.t);
      const y = yOf(last.v);
      ctx.beginPath();
      ctx.fillStyle = this.options.color;
      ctx.arc(x, y, 3.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.fillStyle = "#fff";
      ctx.arc(x, y, 1.3, 0, Math.PI * 2);
      ctx.fill();
    }
  }
}

const co2Chart = new Chart($("co2Chart"), {
  color: COLORS.ok,
  min: 400,
  thresholds: [1000, 2000],
  decimals: 0,
  hours: 2,
});

const tempChart = new Chart($("tempChart"), {
  color: COLORS.temp,
  decimals: 1,
  hours: 2,
});

/* ------------------------------------------------------------------ 渲染 */

const format = (value, decimals = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(decimals);

const levelOf = (co2) => {
  if (co2 === null || co2 === undefined) return null;
  if (co2 >= 2000) return "alert";
  if (co2 >= 1000) return "warn";
  return "ok";
};

const LEVEL_TEXT = { ok: "正常", warn: "提醒", alert: "告警" };

function pulse(node) {
  if (!node) return;
  gsap.fromTo(
    node,
    { scale: 1.05 },
    { scale: 1, duration: 0.18, ease: "power2.out", overwrite: true }
  );
}

function updateBadge() {
  const level = levelOf(state.co2);
  el.co2Badge.textContent = level ? LEVEL_TEXT[level] : "—";
  el.co2Badge.className = `kpi-badge ${level || ""}`;
}

function updateDot() {
  let level = "";
  if (state.status) {
    if (state.status.state === "LIVE") level = levelOf(state.co2) || "";
    else if (state.status.state === "WAITING" || state.status.state === "NO_SOURCE") level = "";
    else if (state.status.state === "STALE") level = "warn";
    else level = "alert";
  }
  el.statusDot.className = `dot ${level}`;
}

function updateFooter() {
  el.todayCount.textContent = `今日 ${state.count} 条`;
  el.badRows.textContent = `坏行 ${state.bad}`;
  if (!state.lastAt) {
    el.lastUpdate.textContent = "最后更新 —";
    return;
  }
  const seconds = Math.max(0, Math.round((performance.now() - state.lastAt) / 1000));
  el.lastUpdate.textContent = `最后更新 ${seconds} 秒前`;
}

setInterval(() => {
  const now = new Date();
  el.clock.textContent = [now.getHours(), now.getMinutes(), now.getSeconds()]
    .map((v) => String(v).padStart(2, "0"))
    .join(":");
  updateFooter();
}, 1000);

/* ------------------------------------------------------------------ 渲染 */

function applySample(sample) {
  state.co2 = sample.co2;
  state.temp = sample.temp;
  state.rh = sample.rh;
  state.count += 1;
  state.lastAt = performance.now();

  const t = Date.parse(sample.ts.replace(" ", "T"));
  co2Chart.push(t, sample.co2);
  tempChart.push(t, sample.temp);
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
  if (sample.temp !== null) el.tempMeta.textContent = `${format(sample.temp)} ℃`;

  updateBadge();
  updateDot();
  updateFooter();
}

function setLink(ok) {
  if (!el.linkState) return;
  el.linkState.textContent = ok ? "实时连接" : "重连中…";
  el.linkState.className = ok ? "link ok" : "link warn";
}

window.vm = {
  setSource(info) {
    el.sourceKind.textContent = info.kind === "serial" ? "串口" : "回放";
    el.sourceKind.className = `source-kind ${info.kind}`;
    el.sourceName.textContent = info.name || "—";

    if (info.simulated) {
      el.simBanner.style.display = "flex";
      gsap.to(el.simBanner, { height: 32, opacity: 1, duration: 0.3, ease: "power2.out" });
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
      tempChart.reveal();
    }
  },

  pushHistory(samples) {
    if (!Array.isArray(samples) || samples.length === 0) return;
    samples.forEach((sample) => applySample(sample));
    renderValues(samples[samples.length - 1], true);
    co2Chart.progress = 1;
    co2Chart.draw();
    tempChart.progress = 1;
    tempChart.draw();
  },

  setStatus(status) {
    state.status = status;
    el.statusLabel.textContent = status.label;
    el.statusDetail.textContent = status.detail || "";
    updateDot();
  },

  setStats(stats) {
    if (typeof stats.bad_rows === "number") state.bad = stats.bad_rows;
    updateFooter();
  },
};

/* ------------------------------------------------------------------ 数据接入 */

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
}

/* ------------------------------------------------------------------ 交互 */

el.range.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-hours]");
  if (!button) return;
  el.range.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b === button));
  const hours = Number(button.dataset.hours);
  co2Chart.setHours(hours);
  tempChart.setHours(hours);
});

/* ------------------------------------------------------------------ 入场 */

gsap.set("#topbar", { opacity: 0 });
gsap.set("[data-enter]", { opacity: 0, y: 16 });

const intro = gsap.timeline({ defaults: { ease: "power3.out" } });
intro
  .to("#topbar", { opacity: 1, duration: 0.3 }, 0)
  .to("[data-enter]", { opacity: 1, y: 0, duration: 0.45, stagger: 0.06 }, 0.05);

/* ------------------------------------------------------------------ 启动 */

bootstrap();
