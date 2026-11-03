const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const source = readFileSync(path.join(__dirname, '../app/web/main.js'), 'utf8');
const start = source.indexOf('function niceStep');
const end = source.indexOf('class Spark');

function chartFixture(reduce = true) {
  const snapshots = [];
  const tweens = [];
  const strokes = [];
  const ctx = new Proxy({}, {
    get(target, key) {
      if (key in target) return target[key];
      if (key === 'createLinearGradient') return () => ({ addColorStop() {} });
      if (key === 'measureText') return () => ({ width: 24 });
      if (key === 'stroke') return () => strokes.push(target.strokeStyle);
      return () => {};
    },
  });
  const canvas = () => ({
    width: 600, height: 300, clientWidth: 600, clientHeight: 300,
    style: {}, getContext: () => ctx,
    getBoundingClientRect: () => ({ width: 600, height: 300 }),
    setAttribute() {}, remove() { this.removed = true; },
    parentElement: { append(node) { snapshots.push(node); } },
  });
  const context = vm.createContext({
    window: { devicePixelRatio: 1 },
    document: { createElement: canvas },
    reducedMotion: { matches: reduce },
    COLORS: { green: 'green', greenSoft: 'transparent', grid: 'grid', axis: 'axis' },
    ResizeObserver: class { observe() {} disconnect() { this.disconnected = true; } },
    gsap: { killTweensOf() {}, fromTo() {}, to(node, options) { tweens.push({ node, options }); } },
  });
  const Chart = vm.runInContext(source.slice(start, end) + '\nChart', context);
  return { chart: new Chart(canvas(), {}), snapshots, tweens, strokes };
}

test('range switching retains the full cache while narrowing visible statistics', () => {
  const { chart } = chartFixture();
  for (let i = 0; i < 1440; i++) chart.push(i * 60000, i === 1400 ? null : i, false);
  chart.setHours(24);
  assert.equal(chart.visiblePoints().length, 1440);
  chart.setHours(2);
  assert.equal(chart.visiblePoints().length, 121);
  assert.ok(chart.visiblePoints().some(point => point.v === null));
  chart.setHours(24);
  assert.equal(chart.points.length, 1440);
  assert.equal(chart.visiblePoints()[0].v, 0);
});

test('incoming samples keep 1440 cached readings even in the two-hour view', () => {
  const { chart } = chartFixture();
  for (let i = 0; i < 1500; i++) chart.push(i * 60000, i, false);
  assert.equal(chart.points.length, 1440);
  assert.equal(chart.points[0].v, 60);
});

test('rapid transitions and destroy remove old canvas snapshots', () => {
  const { chart, snapshots, tweens } = chartFixture(false);
  chart.setHours(24);
  chart.setHours(2);
  assert.equal(snapshots[0].removed, true);
  const active = chart.snapshot;
  tweens[0].options.onComplete();
  assert.equal(chart.snapshot, active);
  chart.destroy();
  assert.equal(active.removed, true);
  assert.equal(chart.snapshot, null);
  assert.equal(chart.observer.disconnected, true);
});

test('24-hour downsampling preserves missing-reading gaps', () => {
  const { chart, strokes } = chartFixture();
  for (let i = 0; i < 1440; i++) chart.push(i * 60000, i === 701 ? null : 800 + i % 100, false);
  chart.setHours(24);
  assert.equal(strokes.filter(color => color === 'green').length, 2);
});
