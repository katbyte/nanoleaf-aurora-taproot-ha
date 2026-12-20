// The Nanoleaf Aurora card: a controller's panels drawn where they sit and lit as its scene moves, and its scenes to start, copy, rename
// and delete. Served by the integration, so there is nothing else to install.

const DOMAIN = 'nanoleaf_aurora';
const CARD = 'nanoleaf-aurora-card';

// The six motions every Light Panels controller has, by the ids the documentation gives them. What each does to a palette is drawn in sampler().
const PLUGINS = {
  '6970681a-20b5-4c5e-8813-bdaebc4ee4fa': 'wheel',
  '027842e4-e1d6-4a4c-a731-be74a1ebd4cf': 'flow',
  '713518c1-d560-47db-8991-de780af71d1e': 'explode',
  'b3fd723a-aae8-4c99-bf2b-087159e0ef53': 'fade',
  'ba632d3e-9c2b-4413-a965-510c839b3f71': 'random',
  '70b7c636-6bf8-491f-89c1-f4103508d642': 'highlight',
};

// shapes that are part of a layout but give no light: the Rhythm module, controllers, connectors
const UNLIT = new Set([1, 12, 16, 19, 20]);
// a shape's side when the controller reports none (firmware from 5.0.0)
const SIDES = { 0: 150, 2: 100, 3: 100, 4: 100, 7: 67, 8: 134, 9: 67, 14: 134, 15: 58, 17: 154, 18: 77, 29: 50, 30: 180, 31: 180, 32: 180 };
// a panel that is off, as glass
const OFF = [42, 42, 42];
const ROW = 48;

// ---- colour --------------------------------------------------------------------------------------------------------------------------

function hsb(h, s, b) {
  const sat = Math.max(0, Math.min(100, s)) / 100;
  const val = Math.max(0, Math.min(100, b)) / 100;
  const hue = (((h % 360) + 360) % 360) / 60;
  const c = val * sat;
  const x = c * (1 - Math.abs((hue % 2) - 1));
  const m = val - c;
  const [r, g, bl] = hue < 1 ? [c, x, 0] : hue < 2 ? [x, c, 0] : hue < 3 ? [0, c, x] : hue < 4 ? [0, x, c] : hue < 5 ? [x, 0, c] : [c, 0, x];
  return [(r + m) * 255, (g + m) * 255, (bl + m) * 255];
}

// a white of that temperature, near enough for a picture
function kelvin(k) {
  const t = Math.max(1000, Math.min(12000, k)) / 100;
  const r = t <= 66 ? 255 : 329.7 * Math.pow(t - 60, -0.1332);
  const g = t <= 66 ? 99.47 * Math.log(t) - 161.12 : 288.12 * Math.pow(t - 60, -0.0755);
  const b = t >= 66 ? 255 : t <= 19 ? 0 : 138.52 * Math.log(t - 10) - 305.04;
  return [r, g, b].map((v) => Math.max(0, Math.min(255, v)));
}

const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const css = (c) => `rgb(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])})`;
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const smooth = (v) => { const t = clamp01(v); return t * t * (3 - 2 * t); };
const num = (v, fallback) => (typeof v === 'number' && isFinite(v) ? v : fallback);

// a number from 0 to 1, always the same for the same two integers: each panel's own steady stream of dice
function rnd(a, b) {
  let x = Math.imul(a ^ 0x9e3779b9, 0x85ebca6b) ^ Math.imul((b | 0) + 0x7f4a7c15, 0xc2b2ae35);
  x ^= x >>> 15; x = Math.imul(x, 0x2c1b3c6d); x ^= x >>> 12; x = Math.imul(x, 0x297a2d39); x ^= x >>> 15;
  return (x >>> 0) / 4294967296;
}

// ---- how a scene moves ---------------------------------------------------------------------------------------------------------------

// What colour a panel is at a time, for a scene: the six built-in motions as the documentation describes them. A likeness, not a recording:
// the controller does not say what colour its panels are.
function sampler(scene) {
  const palette = (scene.palette || []).map((c) => hsb(c.hue, c.saturation, c.brightness));
  if (palette.length === 0) return null;
  const n = palette.length;
  const at = (i) => palette[((i % n) + n) % n];
  const o = scene.options || {};
  const trans = Math.max(0.1, num(o.transTime, 20) / 10);
  const dwell = Math.max(0, num(o.delayTime, 0) / 10);
  const cycle = trans + dwell;
  const direction = o.linDirection || 'right';
  const along = (p) => (direction === 'left' ? 1 - p.u : direction === 'up' ? 1 - p.v : direction === 'down' ? p.v : p.u);

  let kind = PLUGINS[scene.pluginUuid];
  let dim = 1;
  if (scene.kind === 'rhythm') { kind = 'sound'; dim = 0.6; }

  const sweep = (t, place) => {
    const step = Math.floor(t / cycle);
    const f = Math.min(1, (t - step * cycle) / trans);
    return mix(at(step), at(step + 1), smooth(f * 1.6 - place * 0.6));
  };
  const scatter = (t, p, period, pick) => {
    const shifted = t / period + rnd(p.id, 7);
    const step = Math.floor(shifted);
    const f = Math.min(1, ((shifted - step) * period) / Math.min(period, trans));
    return mix(pick(p.id, step), pick(p.id, step + 1), smooth(f));
  };

  switch (kind) {
    case 'wheel': {
      const span = Math.max(1, Math.min(n, num(o.nColorsPerFrame, Math.min(n, 2))));
      return (t, p) => { const x = t / trans - along(p) * span; const i = Math.floor(x); return mix(at(i), at(i + 1), x - i); };
    }
    case 'flow':
      return (t, p) => sweep(t, along(p));
    case 'explode':
      return (t, p) => sweep(t, p.r);
    case 'fade':
      return (t) => sweep(t, 0);
    case 'highlight': {
      const main = num(o.mainColorProb, 80) / 100;
      const pick = (id, step) => (n === 1 || rnd(id, step) < main ? palette[0] : at(1 + Math.floor(rnd(id, step + 9173) * (n - 1))));
      return (t, p) => scatter(t, p, cycle, pick);
    }
    case 'sound': {
      // these move to music, which the card cannot hear: the palette, idling
      const pick = (id, step) => mix([0, 0, 0], at(Math.floor(rnd(id, step) * n)), (0.35 + 0.65 * rnd(id, step + 31)) * dim);
      return (t, p) => scatter(t, p, 1.4, pick);
    }
    default: {
      const pick = (id, step) => mix([0, 0, 0], at(Math.floor(rnd(id, step) * n)), 0.55 + 0.45 * rnd(id, step + 31));
      return (t, p) => scatter(t, p, cycle, pick);
    }
  }
}

// what colour each panel is, as a function of time and panel; null when they are dark
function lighting(ctl) {
  if (!ctl.reachable || !ctl.on) return null;
  if (ctl.colorMode === 'ct') { const white = kelvin(ctl.ct); return () => white; }
  if (ctl.colorMode === 'hs') { const one = hsb(ctl.hue, ctl.sat, 100); return () => one; }
  const scene = ctl.scenes.find((s) => s.name === ctl.running);
  const lit = scene && sampler(scene);
  if (lit) return lit;
  // painted, or a scene it was shown and not kept: something is showing, and the controller does not say what
  const grey = [150, 150, 145];
  return () => grey;
}

// ---- where the panels are ------------------------------------------------------------------------------------------------------------

// a panel's outline around its centre, in the layout's own terms: y upwards, turned anticlockwise by its orientation
function corners(shape, side, o) {
  const s = side || SIDES[shape] || 100;
  let count = 12, radius = s * 0.4, first = 0;
  if (shape === 0 || shape === 8 || shape === 9) { count = 3; radius = s / Math.sqrt(3); first = 90; }
  else if ([2, 3, 4, 30, 31, 32].includes(shape)) { count = 4; radius = s / Math.sqrt(2); first = 45; }
  else if ([7, 14, 15].includes(shape)) { count = 6; radius = s; first = 0; }
  const out = [];
  for (let i = 0; i < count; i++) {
    const a = ((first + o + (360 / count) * i) * Math.PI) / 180;
    out.push([radius * Math.cos(a), radius * Math.sin(a)]);
  }
  return out;
}

// Where to draw each panel: the layout turned the way the controller says, then the way this browser was asked to, and mirrored if asked.
// Each panel also gets how far across, down and out from the middle it is, which a scene's direction is measured against.
function place(ctl, view) {
  const layout = ctl.layout;
  if (!layout || !layout.positionData) return null;
  const lit = layout.positionData.filter((p) => !UNLIT.has(p.shapeType));
  if (lit.length === 0) return null;

  const turn = ((ctl.orientation + view.turn) * Math.PI) / 180;
  const cos = Math.cos(turn), sin = Math.sin(turn);
  const move = ([x, y]) => { const tx = x * cos - y * sin; const ty = x * sin + y * cos; return [view.flip ? -tx : tx, ty]; };

  const panels = lit.map((p) => {
    const side = layout.sideLength || SIDES[p.shapeType];
    const centre = move([p.x, p.y]);
    // each corner pulled in a little, so neighbours show a seam
    const points = corners(p.shapeType, side, p.o).map(([dx, dy]) => move([p.x + dx * 0.94, p.y + dy * 0.94]));
    return { id: p.panelId, centre, points, side: side || 100 };
  });

  const xs = panels.flatMap((p) => p.points.map((q) => q[0]));
  const ys = panels.flatMap((p) => p.points.map((q) => q[1]));
  const box = { minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys) };
  const cxs = panels.map((p) => p.centre[0]), cys = panels.map((p) => p.centre[1]);
  const cx = cxs.reduce((a, b) => a + b, 0) / panels.length, cy = cys.reduce((a, b) => a + b, 0) / panels.length;
  const minCX = Math.min(...cxs), maxCY = Math.max(...cys);
  const spanX = Math.max(...cxs) - minCX || 1, spanY = maxCY - Math.min(...cys) || 1;
  const far = Math.max(...panels.map((p) => Math.hypot(p.centre[0] - cx, p.centre[1] - cy))) || 1;

  for (const p of panels) {
    p.u = (p.centre[0] - minCX) / spanX;
    p.v = (maxCY - p.centre[1]) / spanY;
    p.r = Math.hypot(p.centre[0] - cx, p.centre[1] - cy) / far;
    // the picture's y runs downwards
    p.path = p.points.map(([x, y]) => `${(x - box.minX).toFixed(1)},${(box.maxY - y).toFixed(1)}`).join(' ');
  }
  const pad = panels[0].side * 0.3;
  return { panels, blur: panels[0].side * 0.15, viewBox: `${-pad} ${-pad} ${box.maxX - box.minX + pad * 2} ${box.maxY - box.minY + pad * 2}` };
}

// ---- small helpers -------------------------------------------------------------------------------------------------------------------

// builds an element; text only ever goes in as text, so names from a controller are never read as markup
function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'text') node.textContent = v;
    else if (k === 'class') node.className = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

const NS = 'http://www.w3.org/2000/svg';
function s(tag, attrs, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

// an icon from a path, in the size it is drawn
function icon(d, size = 20, extra = {}) {
  return s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true', ...extra }, s('path', { d, fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
}

const DOTS = () => s('svg', { width: 20, height: 20, viewBox: '0 0 24 24', 'aria-hidden': 'true' }, ...[5, 12, 19].map((cy) => s('circle', { cx: 12, cy, r: 2, fill: 'currentColor' })));
const ICONS = {
  turn: 'M19 12 A7 7 0 1 1 16.9 7 M17.5 3.5 V7.5 H13.5',
  mirror: 'M12 3 V5 M12 8 V10 M12 13 V15 M12 18 V21 M9 7 L3 17 H9 Z M15 7 L21 17 H15 Z',
  copy: 'M8 8 H20 V20 H8 Z M16 8 V4 H4 V16 H8',
  rename: 'M4 20 H8 L19 9 L15 5 L4 16 Z M13 7 L17 11',
  delete: 'M5 7 H19 M10 7 V4.5 H14 V7 M7 7 L8 20 H16 L17 7',
  flash: 'M13 3 L5 14 H12 L11 21 L19 10 H12 Z',
  backup: 'M12 4 V15 M7.5 10.5 L12 15 L16.5 10.5 M5 19 H19',
  update: 'M12 16 V8 M8.5 11.5 L12 8 L15.5 11.5',
  warn: 'M12 3.5 L22 20.5 H2 Z M12 10 V14 M12 17 V17.2',
  sun: 'M12 8 A4 4 0 1 1 11.99 8 M12 2.5 V5 M12 19 V21.5 M2.5 12 H5 M19 12 H21.5 M5.3 5.3 L7 7 M17 17 L18.7 18.7 M5.3 18.7 L7 17 M17 7 L18.7 5.3',
  panels: 'M12 4 L21 19 H3 Z',
};

function ago(iso) {
  if (!iso) return '';
  const secs = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (secs < 90) return 'a minute ago';
  if (secs < 3600) return `${Math.round(secs / 60)} minutes ago`;
  if (secs < 5400) return 'an hour ago';
  if (secs < 86400) return `${Math.round(secs / 3600)} hours ago`;
  return `${Math.round(secs / 86400)} days ago`;
}

function stored(key) {
  try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { return null; }
}

function store(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage is off: the view lasts as long as the page */ }
}

// what a scene's motion is called on the card
function motion(scene) {
  if (!scene) return '';
  if (scene.kind === 'rhythm') return 'Moves to sound';
  if (scene.type === 'static') return 'Still';
  if (scene.type === 'custom') return 'Custom';
  return scene.plugin || 'Unknown motion';
}

// whether two scenes look the same from what the card is told; the action itself compares them whole
function alike(a, b) {
  return JSON.stringify([a.type, a.pluginUuid, a.palette, a.options]) === JSON.stringify([b.type, b.pluginUuid, b.palette, b.options]);
}

// ---- the look ------------------------------------------------------------------------------------------------------------------------

const STYLE = `
:host { display: block; --nla-stage: #101010; --nla-soft: color-mix(in srgb, var(--primary-color, #03a9f4) 12%, transparent); --nla-hover: color-mix(in srgb, var(--primary-text-color, #212121) 6%, transparent); }
:host([dark]) { --nla-stage: #0b0b0b; }
ha-card { overflow: visible; font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif); color: var(--primary-text-color); }
button { font: inherit; color: inherit; }
button:focus-visible, input:focus-visible + .track, .slider:focus-within { outline: 2px solid var(--primary-color); outline-offset: 2px; }
.head { display: flex; align-items: center; gap: 12px; padding: 12px 8px 12px 16px; }
.badge { flex: none; width: 40px; height: 40px; border-radius: 20px; border: 0; padding: 0; display: flex; align-items: center; justify-content: center; cursor: pointer; background: var(--nla-badge, var(--nla-hover)); color: var(--nla-ink, var(--secondary-text-color)); }
.titles { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.name { font-size: 14px; font-weight: 500; line-height: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.state { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.chip { align-self: flex-start; margin-top: 4px; display: inline-flex; align-items: center; gap: 4px; font-size: 12px; line-height: 16px; font-weight: 500; color: var(--primary-color); background: var(--nla-soft); border-radius: 8px; padding: 3px 8px 3px 6px; border: 0; cursor: pointer; }
.power { flex: none; display: flex; align-items: center; justify-content: center; width: 52px; height: 44px; cursor: pointer; position: relative; }
.power input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; }
.track { width: 36px; height: 20px; border-radius: 10px; background: var(--switch-unchecked-track-color, #bdbdbd); position: relative; display: block; transition: background .15s; }
.thumb { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 8px; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.35); transition: left .15s; }
.power input:checked + .track { background: var(--switch-checked-track-color, var(--primary-color)); }
.power input:checked + .track .thumb { left: 18px; }
.round { flex: none; width: 44px; height: 44px; border: 0; border-radius: 22px; background: none; color: var(--secondary-text-color); display: flex; align-items: center; justify-content: center; cursor: pointer; }
.round:hover, .round[aria-expanded="true"] { background: var(--nla-hover); }
.menu { position: fixed; inset: auto; margin: 0; border: 0; min-width: 232px; max-width: calc(100vw - 16px); box-sizing: border-box; background: var(--card-background-color, #fff); color: var(--primary-text-color); border-radius: 8px; box-shadow: 0 6px 24px rgba(0,0,0,.28); padding: 8px 0; font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif); }
.menu button { width: 100%; min-height: 48px; display: flex; align-items: center; gap: 16px; border: 0; background: none; padding: 0 16px; font-size: 14px; text-align: left; cursor: pointer; }
.menu button:hover:not([disabled]), .menu button:focus-visible { background: var(--nla-hover); outline: none; }
.menu button[disabled] { opacity: .45; cursor: default; }
.menu button svg { color: var(--secondary-text-color); flex: none; }
.menu .danger, .menu .danger svg { color: var(--error-color, #c62828); }
.menu .note { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); padding: 4px 16px 6px; }
.stage { margin: 0 12px; border-radius: 12px; background: var(--nla-stage); position: relative; overflow: hidden; }
.stage svg.picture { display: block; width: 100%; height: 100%; }
.tools { position: absolute; top: 8px; right: 8px; display: flex; gap: 6px; }
.tools button { width: 32px; height: 32px; border-radius: 16px; border: 0; background: rgba(0,0,0,.5); color: #fff; display: flex; align-items: center; justify-content: center; cursor: pointer; }
.tools button[aria-pressed="true"] { background: rgba(255,255,255,.28); }
.caption { position: absolute; left: 10px; bottom: 8px; font-size: 12px; line-height: 16px; color: #fff; background: rgba(0,0,0,.5); border-radius: 8px; padding: 3px 8px; max-width: calc(100% - 36px); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.installing { position: absolute; inset: 0; background: rgba(0,0,0,.62); display: flex; flex-direction: column; justify-content: center; gap: 10px; padding: 0 24px; color: #fff; }
.installing .title { font-size: 14px; font-weight: 500; }
.installing .text { font-size: 12px; line-height: 16px; color: rgba(255,255,255,.8); }
.bar { height: 4px; border-radius: 2px; background: rgba(255,255,255,.2); overflow: hidden; }
.bar div { width: 40%; height: 4px; border-radius: 2px; background: var(--primary-color); animation: slide 1.6s ease-in-out infinite; }
@keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(250%); } }
.slider { margin: 12px 12px 4px; height: 42px; border-radius: 12px; background: var(--nla-track, var(--nla-hover)); position: relative; overflow: hidden; }
.slider .fill { position: absolute; left: 0; top: 0; bottom: 0; background: var(--nla-tint, var(--primary-color)); }
.slider .knob { position: absolute; top: 12px; width: 4px; height: 18px; border-radius: 2px; background: #fff; opacity: .9; margin-left: -10px; }
.slider .sun { position: absolute; left: 12px; top: 11px; color: #fff; pointer-events: none; }
.slider input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; }
.listhead { display: flex; align-items: baseline; gap: 8px; padding: 12px 16px 6px; }
.listhead .title { font-size: 14px; font-weight: 500; }
.listhead .count { font-size: 12px; color: var(--secondary-text-color); }
.listwrap { position: relative; padding: 0 4px 8px; }
.list { overflow-y: auto; overscroll-behavior: contain; }
.fade { position: absolute; left: 0; right: 0; bottom: 8px; height: 28px; pointer-events: none; background: linear-gradient(transparent, var(--ha-card-background, var(--card-background-color, #fff))); }
.row { position: relative; display: flex; align-items: center; gap: 4px; border-radius: 10px; margin: 0 4px; }
.row.running { background: var(--nla-soft); }
.row.open { background: var(--nla-hover); }
.start { flex: 1; min-width: 0; min-height: ${ROW}px; display: flex; align-items: center; gap: 12px; border: 0; background: none; padding: 0 4px 0 12px; text-align: left; cursor: pointer; border-radius: 10px; }
.swatch { flex: none; display: flex; width: 44px; height: 18px; border-radius: 5px; overflow: hidden; box-shadow: inset 0 0 0 1px rgba(0,0,0,.12); background: var(--nla-hover); }
.swatch i { flex: 1; }
.label { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.label .scene { font-size: 14px; line-height: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.row.running .label .scene { font-weight: 500; }
.label .motion { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
.playing { flex: none; font-size: 12px; font-weight: 500; color: var(--primary-color); }
.away { margin: 0 12px 12px; border-radius: 12px; background: color-mix(in srgb, var(--warning-color, #ff9800) 12%, transparent); padding: 14px 16px; display: flex; gap: 12px; align-items: flex-start; }
.away svg { flex: none; color: var(--warning-color, #b26a00); }
.away .title { font-size: 14px; font-weight: 500; }
.away .text { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); margin-top: 4px; }
.problem { padding: 16px; color: var(--error-color); font-size: 14px; }
[hidden] { display: none !important; }
dialog { border: 0; padding: 24px 24px 16px; border-radius: 24px; width: min(440px, calc(100vw - 32px)); box-sizing: border-box; background: var(--card-background-color, #fff); color: var(--primary-text-color); box-shadow: 0 12px 40px rgba(0,0,0,.3); font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif); }
dialog::backdrop { background: rgba(0,0,0,.45); }
dialog form { display: flex; flex-direction: column; gap: 16px; margin: 0; }
dialog .title { font-size: 22px; line-height: 28px; }
dialog .sub { font-size: 14px; line-height: 20px; color: var(--secondary-text-color); margin-top: 4px; overflow-wrap: anywhere; }
dialog .note { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
dialog .error { font-size: 14px; line-height: 20px; color: var(--error-color, #c62828); }
dialog .buttons { display: flex; justify-content: flex-end; gap: 8px; }
dialog .buttons button { min-height: 40px; padding: 0 16px; border: 0; border-radius: 20px; background: none; color: var(--primary-color); font-size: 14px; font-weight: 500; cursor: pointer; }
dialog .buttons button.filled { padding: 0 20px; background: var(--primary-color); color: var(--text-primary-color, #fff); }
dialog .buttons button.filled.danger { background: var(--error-color, #c62828); }
dialog .buttons button[disabled] { opacity: .45; cursor: default; }
.targets { display: flex; flex-direction: column; }
.check { min-height: 56px; display: flex; align-items: center; gap: 16px; cursor: pointer; position: relative; }
.check.off { opacity: .5; cursor: default; }
.check input { width: 18px; height: 18px; margin: 0; accent-color: var(--primary-color); flex: none; }
.check .what { display: flex; flex-direction: column; }
.check .what .n { font-size: 14px; line-height: 20px; }
.check .what .why { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
.check .what .why.warn { color: var(--warning-color, #b26a00); }
.switches { display: flex; flex-direction: column; border-top: 1px solid var(--divider-color, #e0e0e0); padding-top: 8px; }
.toggle { min-height: 48px; display: flex; align-items: center; justify-content: space-between; gap: 16px; font-size: 14px; cursor: pointer; position: relative; }
.toggle input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; }
.toggle input:checked + .track { background: var(--primary-color); }
.toggle input:checked + .track .thumb { left: 18px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field input { font: inherit; font-size: 16px; padding: 12px; border-radius: 8px; border: 1px solid var(--divider-color, #c4c4c4); background: transparent; color: inherit; }
.field input:focus { outline: 2px solid var(--primary-color); border-color: transparent; }
`;

// ---- the card ------------------------------------------------------------------------------------------------------------------------

class NanoleafAuroraCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._controllers = [];
    this._ctl = null;
    this._sig = {};
    this._tiles = [];
    this._light = null;
    this._visible = true;
    this._frame = this._frame.bind(this);
  }

  static getConfigElement() {
    return document.createElement(`${CARD}-editor`);
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass.entities || {}).find((id) => id.startsWith('light.') && hass.entities[id].platform === DOMAIN);
    return { entity: entity || '' };
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error('Pick an Aurora light for the card');
    this._config = { rows: 6, stage_height: 220, ...config };
    this._view = stored(this._viewKey()) || { turn: Number(this._config.turn) || 0, flip: !!this._config.mirror };
    this._sig = {};
    if (this._root) this._update();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.toggleAttribute('dark', !!(hass.themes && hass.themes.darkMode));
    if (first || !this._unsubscribe) this._subscribe();
    if (this._root) this._updateAway();
  }

  getCardSize() {
    return 5 + Math.ceil(((this._config && this._config.rows) || 6) * ROW / 50);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: 'auto' };
  }

  connectedCallback() {
    if (!this._root) this._build();
    if (this._hass && !this._unsubscribe) this._subscribe();
    this._observer = new IntersectionObserver((seen) => { this._visible = seen.some((e) => e.isIntersecting); });
    this._observer.observe(this);
    this._raf = requestAnimationFrame(this._frame);
  }

  disconnectedCallback() {
    if (this._unsubscribe) { this._unsubscribe.then((stop) => stop()).catch(() => {}); this._unsubscribe = null; }
    if (this._observer) this._observer.disconnect();
    this._closeMenus();
    cancelAnimationFrame(this._raf);
  }

  _viewKey() {
    return `${CARD}-view-${this._config ? this._config.entity : ''}`;
  }

  _subscribe() {
    if (!this._hass || !this.isConnected || this._unsubscribe) return;
    this._unsubscribe = this._hass.connection.subscribeMessage((msg) => this._receive(msg.controllers || []), { type: `${DOMAIN}/subscribe` });
    this._unsubscribe.catch((err) => {
      this._problem(`The card cannot reach the integration: ${err && err.message ? err.message : err}`);
    });
  }

  _receive(controllers) {
    this._received = true;
    this._controllers = controllers;
    this._ctl = controllers.find((c) => c.entities && c.entities.light === this._config.entity) || null;
    if (this._root) this._update();
  }

  // ---- building it once ----------------------------------------------------------------------------------------------------------

  _build() {
    const root = this.shadowRoot;
    root.replaceChildren(h('style', { text: STYLE }));

    const badge = icon(ICONS.panels, 22);
    badge.append(s('path', { d: 'M12 19 L7.5 11.5 H16.5 Z', fill: 'currentColor', opacity: '0.45' }));
    this._badge = h('button', { class: 'badge', type: 'button', 'aria-label': 'Open the light', onclick: () => this._moreInfo('light') }, badge);
    this._name = h('div', { class: 'name' });
    this._state = h('div', { class: 'state' });
    this._chip = h('button', { class: 'chip', type: 'button', hidden: true, onclick: () => this._moreInfo('firmware') }, icon(ICONS.update, 14), h('span'));
    this._power = h('input', { type: 'checkbox', role: 'switch', 'aria-label': 'Power', onchange: () => this._setPower(this._power.checked) });
    const power = h('label', { class: 'power' }, this._power, h('span', { class: 'track' }, h('span', { class: 'thumb' })));
    const headItems = [
      { icon: ICONS.flash, text: 'Flash the panels', run: () => this._press('identify') },
      { icon: ICONS.backup, text: 'Back up scenes', run: () => this._backup() },
    ];
    this._more = h('button', { class: 'round', type: 'button', 'aria-label': 'More: flash the panels, back up', 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._popup(this._more, headItems) }, DOTS());
    this._powerWrap = power;
    const head = h('div', { class: 'head' }, this._badge, h('div', { class: 'titles' }, this._name, this._state, this._chip), power, this._more);

    this._glow = s('g');
    this._tilesGroup = s('g');
    this._blur = s('feGaussianBlur', { stdDeviation: 22 });
    this._svg = s('svg', { class: 'picture', preserveAspectRatio: 'xMidYMid meet', role: 'img', 'aria-label': 'The panels, drawn where they sit, lit as the scene moves' }, s('defs', {}, s('filter', { id: 'glow', x: '-20%', y: '-20%', width: '140%', height: '140%' }, this._blur)), this._glow, this._tilesGroup);
    this._glow.setAttribute('filter', 'url(#glow)');
    this._turn = h('button', { type: 'button', 'aria-label': 'Turn the picture', title: 'Turn the picture', onclick: () => this._setView({ turn: (this._view.turn + 30) % 360 }) }, icon(ICONS.turn, 18));
    this._flip = h('button', { type: 'button', 'aria-label': 'Mirror the picture', title: 'Mirror the picture', onclick: () => this._setView({ flip: !this._view.flip }) }, icon(ICONS.mirror, 18));
    this._caption = h('div', { class: 'caption' });
    this._installing = h('div', { class: 'installing', hidden: true }, h('div', { class: 'title' }), h('div', { class: 'text', text: 'The controller goes quiet for about three minutes while it installs, then comes back on its own. Its scenes were backed up first.' }), h('div', { class: 'bar' }, h('div')));
    this._stage = h('div', { class: 'stage' }, this._svg, h('div', { class: 'tools' }, this._turn, this._flip), this._caption, this._installing);

    this._fill = h('div', { class: 'fill' });
    this._knob = h('div', { class: 'knob' });
    this._range = h('input', { type: 'range', min: 1, max: 100, step: 1, 'aria-label': 'Brightness' });
    this._range.addEventListener('input', () => { this._dragging = true; this._showLevel(Number(this._range.value)); });
    this._range.addEventListener('change', () => this._setBrightness(Number(this._range.value)));
    this._slider = h('div', { class: 'slider' }, this._fill, this._knob, h('span', { class: 'sun' }, icon(ICONS.sun, 20)), this._range);

    this._count = h('span', { class: 'count' });
    this._list = h('div', { class: 'list', role: 'list' });
    this._fadeEdge = h('div', { class: 'fade' });
    this._list.addEventListener('scroll', () => this._edge());
    this._body = h('div', {}, this._stage, this._slider, h('div', { class: 'listhead' }, h('span', { class: 'title', text: 'Scenes' }), this._count), h('div', { class: 'listwrap' }, this._list, this._fadeEdge));

    this._awayText = h('div', { class: 'text' });
    this._away = h('div', { class: 'away', hidden: true }, icon(ICONS.warn, 22), h('div', {}, h('div', { class: 'title', text: "The controller isn't answering" }), this._awayText));
    this._problemBox = h('div', { class: 'problem', hidden: true });

    this._dialog = h('dialog');
    this._dialog.addEventListener('close', () => { this._dialog.replaceChildren(); });
    this._root = h('ha-card', {}, head, this._body, this._away, this._problemBox);
    root.append(this._root, this._dialog);
    this._update();
  }

  // ---- bringing it up to date ----------------------------------------------------------------------------------------------------

  _update() {
    const ctl = this._ctl;
    const config = this._config;
    const entity = this._hass && this._hass.states[config.entity];
    this._name.textContent = config.name || (ctl && ctl.name) || (entity && entity.attributes.friendly_name) || config.entity;
    this._problemBox.hidden = true;

    if (!ctl) {
      this._body.hidden = true;
      this._powerWrap.hidden = true;
      this._chip.hidden = true;
      this._light = null;
      if (!this._received) {
        this._state.textContent = 'Loading…';
        this._away.hidden = true;
        return;
      }
      if (this._hass && !entity) return this._problem(`There is no light called ${config.entity}. Pick an Aurora light in the card's settings.`);
      this._state.textContent = 'Unavailable';
      this._away.hidden = false;
      this._updateAway();
      return;
    }

    const reachable = ctl.reachable && !ctl.upgrading;
    this._away.hidden = ctl.reachable || !!ctl.upgrading;
    this._body.hidden = !ctl.reachable && !ctl.upgrading;
    this._powerWrap.hidden = !reachable;
    this._updateAway();

    const update = ctl.firmware_update;
    this._chip.hidden = !update || !!ctl.upgrading;
    this._chip.lastChild.textContent = `Firmware ${update} available`;
    this._installing.hidden = !ctl.upgrading;
    if (ctl.upgrading) this._installing.firstChild.textContent = `Installing firmware ${ctl.upgrading.to}`;

    const scene = ctl.scenes.find((x) => x.name === ctl.running);
    this._state.textContent = this._stateLine(ctl, scene);
    if (!this._powerBusy) this._power.checked = ctl.on;
    if (!this._dragging) this._showLevel(ctl.on ? ctl.brightness : 0, ctl.brightness);

    this._stage.style.height = `${Number(config.stage_height) || 220}px`;
    const panels = (ctl.layout && ctl.layout.positionData || []).filter((p) => !UNLIT.has(p.shapeType)).length;
    this._caption.textContent = ctl.on ? `${this._lightName(ctl, scene)} · ${panels} panels` : `${panels} panels, off`;
    this._flip.setAttribute('aria-pressed', String(!!this._view.flip));

    const layoutSig = JSON.stringify([ctl.layout, ctl.orientation, this._view]);
    if (this._sig.layout !== layoutSig) {
      this._sig.layout = layoutSig;
      this._placeTiles(ctl);
    }
    this._light = reachable ? lighting(ctl) : null;
    this._tint(ctl, scene);

    this._count.textContent = `${ctl.scenes.length} on this controller`;
    const scenesSig = JSON.stringify([ctl.scenes, ctl.running, ctl.on, config.rows, this._controllers.length]);
    if (this._sig.scenes !== scenesSig) {
      this._sig.scenes = scenesSig;
      this._list.replaceChildren(...ctl.scenes.map((x) => this._row(ctl, x)));
      this._list.style.maxHeight = `${(Number(config.rows) || 6) * ROW + ROW / 2}px`;
      const first = !this._filled;
      this._filled = true;
      requestAnimationFrame(() => {
        const playing = first && this._list.querySelector('.row.running');
        if (playing) this._list.scrollTop = Math.max(0, playing.offsetTop - this._list.offsetTop - this._list.clientHeight / 2 + ROW / 2);
        this._edge();
      });
    }
    this._draw(performance.now() / 1000, true);
  }

  _stateLine(ctl, scene) {
    if (ctl.upgrading) return 'Updating firmware';
    if (!ctl.reachable) return 'Unavailable';
    if (!ctl.on) return 'Off';
    return `${this._lightName(ctl, scene, true)} · ${ctl.brightness}%`;
  }

  // what is showing: a scene's motion for the caption, or its name for the state line
  _lightName(ctl, scene, byName) {
    if (ctl.colorMode === 'ct') return 'White';
    if (ctl.colorMode === 'hs') return 'Colour';
    if (scene) return byName ? scene.name : motion(scene);
    if (ctl.running === '*Static*') return 'Painted';
    return 'A scene it was shown';
  }

  _tint(ctl, scene) {
    let colour = null;
    if (ctl.on && ctl.reachable) {
      if (ctl.colorMode === 'ct') colour = kelvin(ctl.ct);
      else if (ctl.colorMode === 'hs') colour = hsb(ctl.hue, ctl.sat, 82);
      else if (scene && scene.palette && scene.palette.length) { const c = scene.palette[Math.min(1, scene.palette.length - 1)]; colour = hsb(c.hue, c.saturation, Math.max(60, Math.min(82, c.brightness))); }
      else colour = [3, 169, 244];
    }
    const style = this._root.style;
    if (colour) {
      style.setProperty('--nla-tint', css(colour));
      style.setProperty('--nla-ink', css(colour));
      style.setProperty('--nla-badge', `rgba(${colour.map(Math.round).join(',')},0.18)`);
      style.setProperty('--nla-track', `rgba(${colour.map(Math.round).join(',')},0.22)`);
    } else {
      for (const p of ['--nla-tint', '--nla-ink', '--nla-badge', '--nla-track']) style.removeProperty(p);
    }
  }

  _updateAway() {
    if (!this._awayText || this._away.hidden) return;
    const heard = this._ctl && this._ctl.last_heard;
    this._awayText.textContent = `${heard ? `Last heard from ${ago(heard)}. ` : ''}Home Assistant keeps asking, and the card fills in again when it answers.`;
  }

  _problem(text) {
    this._problemBox.textContent = text;
    this._problemBox.hidden = false;
    this._away.hidden = true;
    this._body.hidden = true;
  }

  _showLevel(level, real) {
    const pct = Math.max(0, Math.min(100, level));
    this._fill.style.width = `${pct}%`;
    this._knob.style.left = `${pct}%`;
    this._knob.hidden = pct < 4;
    this._range.value = String(Math.max(1, real === undefined ? pct : real || 1));
    this._range.setAttribute('aria-valuetext', `${pct}%`);
  }

  // ---- the picture ---------------------------------------------------------------------------------------------------------------

  _placeTiles(ctl) {
    this._glow.replaceChildren();
    this._tilesGroup.replaceChildren();
    this._tiles = [];
    const placed = place(ctl, this._view);
    if (!placed) return;
    this._svg.setAttribute('viewBox', placed.viewBox);
    this._blur.setAttribute('stdDeviation', placed.blur.toFixed(1));
    for (const p of placed.panels) {
      const halo = s('polygon', { points: p.path, fill: 'none' });
      const tile = s('polygon', { points: p.path, fill: css(OFF), style: 'stroke: var(--nla-stage)', 'stroke-width': (p.side * 0.03).toFixed(1), 'stroke-linejoin': 'round' });
      this._glow.append(halo);
      this._tilesGroup.append(tile);
      this._tiles.push({ panel: p, halo, tile });
    }
  }

  _draw(t, force) {
    const ctl = this._ctl;
    if (!ctl || (!force && !this._light)) return;
    // brightness dims every panel alike; a panel at nothing is still drawn, as glass
    const level = this._light ? 0.12 + 0.88 * (ctl.brightness / 100) : 0;
    this._glow.setAttribute('opacity', this._light ? '0.7' : '0');
    for (const { panel, halo, tile } of this._tiles) {
      const colour = this._light ? css(mix(OFF, this._light(t, panel), level)) : css(OFF);
      if (tile.getAttribute('fill') === colour) continue;
      tile.setAttribute('fill', colour);
      halo.setAttribute('fill', this._light ? colour : 'none');
    }
  }

  _frame(now) {
    this._raf = requestAnimationFrame(this._frame);
    // thirty a second is plenty; nothing moves while the card is out of sight, and a still picture for those who ask for less motion
    if (document.hidden || !this._visible || now - (this._last || 0) < 33) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    this._last = now;
    this._draw(now / 1000, false);
  }

  _setView(change) {
    this._view = { ...this._view, ...change };
    store(this._viewKey(), this._view);
    if (this._ctl) this._update();
  }

  // ---- the scenes ----------------------------------------------------------------------------------------------------------------

  _row(ctl, scene) {
    const running = ctl.on && scene.name === ctl.running;
    const swatch = h('span', { class: 'swatch' });
    for (const c of (scene.palette || []).slice(0, 8)) {
      const chip = h('i');
      chip.style.background = css(hsb(c.hue, c.saturation, c.brightness));
      swatch.append(chip);
    }
    const others = this._controllers.filter((c) => c.entry_id !== ctl.entry_id);
    const items = [
      { icon: ICONS.copy, text: 'Copy to another controller', disabled: others.length === 0, run: () => this._copyDialog(ctl, scene) },
      { icon: ICONS.rename, text: 'Rename', run: () => this._renameDialog(ctl, scene) },
      { icon: ICONS.delete, text: 'Delete…', danger: true, run: () => this._deleteDialog(ctl, scene) },
    ];
    const more = h('button', { class: 'round', type: 'button', 'aria-label': `More for ${scene.name}: copy, rename, delete`, 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._popup(more, items, 'Backed up before anything changes.', row) }, DOTS());
    const start = h('button', { class: 'start', type: 'button', 'aria-label': `Start ${scene.name}`, 'aria-current': running ? 'true' : null, onclick: () => this._start(scene.name) },
      swatch,
      h('span', { class: 'label' }, h('span', { class: 'scene', text: scene.name }), h('span', { class: 'motion', text: motion(scene) })),
      running ? h('span', { class: 'playing', text: 'Playing' }) : null);
    const row = h('div', { class: `row${running ? ' running' : ''}`, role: 'listitem' }, start, more);
    return row;
  }

  // A menu under its button, in the top layer so no scrolling list or card edge cuts it off. A click anywhere else closes it.
  _popup(opener, items, note, row) {
    // the click that closed it, landing on its own button, should not open it again
    if (performance.now() - (opener._closedAt || 0) < 300) return;
    this._closeMenus();
    const menu = h('div', { class: 'menu', role: 'menu', popover: 'auto' });
    for (const item of items) {
      menu.append(h('button', { type: 'button', role: 'menuitem', class: item.danger ? 'danger' : null, disabled: item.disabled, onclick: () => { menu.hidePopover(); item.run(); } }, icon(item.icon), item.text));
    }
    if (note) menu.append(h('div', { class: 'note', text: note }));
    menu.addEventListener('keydown', (e) => {
      const buttons = [...menu.querySelectorAll('button:not([disabled])')];
      const i = buttons.indexOf(this.shadowRoot.activeElement);
      if (e.key === 'ArrowDown') { e.preventDefault(); buttons[(i + 1) % buttons.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); buttons[(i - 1 + buttons.length) % buttons.length].focus(); }
    });
    menu.addEventListener('toggle', (e) => {
      if (e.newState !== 'closed') return;
      opener._closedAt = performance.now();
      opener.setAttribute('aria-expanded', 'false');
      if (row) row.classList.remove('open');
      const hadFocus = menu.contains(this.shadowRoot.activeElement);
      menu.remove();
      if (hadFocus && opener.isConnected) opener.focus();
    });
    this.shadowRoot.append(menu);
    menu.showPopover();

    // right edges lined up under the button, or above it when there is no room below
    const at = opener.getBoundingClientRect();
    const size = menu.getBoundingClientRect();
    let top = at.bottom + 4;
    if (top + size.height > window.innerHeight - 8) top = Math.max(8, at.top - size.height - 4);
    menu.style.top = `${top}px`;
    menu.style.left = `${Math.max(8, Math.min(window.innerWidth - size.width - 8, at.right - size.width))}px`;
    opener.setAttribute('aria-expanded', 'true');
    if (row) row.classList.add('open');
    const first = menu.querySelector('button:not([disabled])');
    if (first) first.focus();
  }

  _closeMenus() {
    if (!this.shadowRoot) return;
    for (const menu of this.shadowRoot.querySelectorAll('.menu')) {
      if (menu.matches(':popover-open')) menu.hidePopover();
    }
  }

  _edge() {
    const l = this._list;
    this._fadeEdge.hidden = l.scrollHeight - l.scrollTop - l.clientHeight < 4;
  }

  // ---- doing things --------------------------------------------------------------------------------------------------------------

  _entity(key) {
    return this._ctl && this._ctl.entities ? this._ctl.entities[key] : key === 'light' ? this._config.entity : undefined;
  }

  _moreInfo(key) {
    const entityId = this._entity(key);
    if (entityId) this.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId }, bubbles: true, composed: true }));
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent('hass-notification', { detail: { message }, bubbles: true, composed: true }));
  }

  async _service(domain, service, data) {
    try {
      await this._hass.callService(domain, service, data);
      return true;
    } catch (err) {
      this._toast(err && err.message ? err.message : String(err));
      return false;
    }
  }

  // one of this integration's actions, with what it did
  _action(service, data) {
    return this._hass.callWS({ type: 'call_service', domain: DOMAIN, service, service_data: data, return_response: true }).then((r) => r.response);
  }

  async _setPower(on) {
    this._powerBusy = true;
    await this._service('light', on ? 'turn_on' : 'turn_off', { entity_id: this._config.entity });
    setTimeout(() => { this._powerBusy = false; if (this._ctl) this._power.checked = this._ctl.on; }, 1500);
  }

  async _setBrightness(level) {
    await this._service('light', 'turn_on', { entity_id: this._config.entity, brightness_pct: level });
    setTimeout(() => { this._dragging = false; if (this._ctl) this._update(); }, 1500);
  }

  _start(name) {
    this._service('light', 'turn_on', { entity_id: this._config.entity, effect: name });
  }

  async _press(key) {
    const entityId = this._entity(key);
    if (entityId) await this._service('button', 'press', { entity_id: entityId });
  }

  async _backup() {
    if (!this._ctl) return;
    try {
      const out = await this._action('backup', { device_id: [this._ctl.device_id] });
      const b = out.backups[0];
      this._toast(`Backed up ${b.scenes} scenes from ${b.controller}`);
    } catch (err) {
      this._toast(err && err.message ? err.message : String(err));
    }
  }

  // ---- dialogs -------------------------------------------------------------------------------------------------------------------

  _open(title, sub, body, buttons) {
    const error = h('div', { class: 'error', hidden: true, role: 'alert' });
    const form = h('form', { method: 'dialog' }, h('div', {}, h('div', { class: 'title', text: title }), sub ? h('div', { class: 'sub', text: sub }) : null), ...body, error, h('div', { class: 'buttons' }, ...buttons));
    form.addEventListener('submit', (e) => e.preventDefault());
    this._dialog.replaceChildren(form);
    this._dialog.setAttribute('aria-label', title);
    this._dialog.showModal();
    return error;
  }

  _busy(button, text, work) {
    return async () => {
      const was = button.textContent;
      button.disabled = true;
      button.textContent = text;
      try {
        await work();
      } finally {
        button.disabled = false;
        button.textContent = was;
      }
    };
  }

  _copyDialog(from, scene) {
    const targets = this._controllers.filter((c) => c.entry_id !== from.entry_id);
    const chosen = new Set();
    const rows = targets.map((c) => {
      const there = c.scenes.find((x) => x.name === scene.name);
      let why = "doesn't have it", warn = false, usable = c.reachable && !c.upgrading, pick = usable;
      if (!usable) { why = 'not answering'; pick = false; }
      else if (there && alike(there, scene)) { why = 'has it already'; pick = false; }
      else if (there) { why = 'has a different scene of this name'; warn = true; pick = false; }
      if (pick) chosen.add(c.device_id);
      const box = h('input', { type: 'checkbox', checked: pick, disabled: !usable, 'aria-label': c.name, onchange: () => { if (box.checked) chosen.add(c.device_id); else chosen.delete(c.device_id); count(); } });
      return h('label', { class: `check${usable ? '' : ' off'}` }, box, h('span', { class: 'what' }, h('span', { class: 'n', text: c.name }), h('span', { class: `why${warn ? ' warn' : ''}`, text: why })));
    });
    const select = h('input', { type: 'checkbox', 'aria-label': 'Start it there once copied' });
    const force = h('input', { type: 'checkbox', 'aria-label': 'Replace a different scene of the same name' });
    const toggle = (input, text) => h('label', { class: 'toggle' }, text, input, h('span', { class: 'track' }, h('span', { class: 'thumb' })));
    const go = h('button', { type: 'button', class: 'filled' });
    const count = () => { go.textContent = `Copy to ${chosen.size}`; go.disabled = chosen.size === 0; };
    count();
    const cancel = h('button', { type: 'button', text: 'Cancel', onclick: () => this._dialog.close() });
    const error = this._open(`Copy ${scene.name}`, `from ${from.name}, exactly as it holds it`, [
      h('div', { class: 'targets' }, rows),
      h('div', { class: 'switches' }, toggle(select, 'Start it there once copied'), toggle(force, 'Replace a different scene of the same name')),
      h('div', { class: 'note', text: 'Each controller is backed up before anything is written to it, and the scene is read back afterwards.' }),
    ], [cancel, go]);
    go.addEventListener('click', this._busy(go, 'Copying…', async () => {
      error.hidden = true;
      try {
        const out = await this._action('copy_scene', { from_device_id: from.device_id, scene: scene.name, to_device_id: [...chosen], select: select.checked, force: force.checked });
        const said = (out.results || []).map((r) => this._said(r));
        const bad = (out.results || []).some((r) => r.error || (r.results || []).some((x) => x.outcome === 'refused' || x.outcome === 'failed'));
        if (bad) { error.textContent = said.join(' '); error.hidden = false; return; }
        this._dialog.close();
        this._toast(said.join(' '));
      } catch (err) {
        error.textContent = err && err.message ? err.message : String(err);
        error.hidden = false;
      }
    }));
    go.disabled = chosen.size === 0;
  }

  // one controller's part of a copy, said plainly
  _said(r) {
    if (r.error) return `${r.controller}: ${r.error}.`;
    const x = (r.results || [])[0] || {};
    const what = { added: 'copied', replaced: 'replaced', unchanged: 'already had it', refused: `not copied: ${x.reason}`, failed: `failed: ${x.reason}` }[x.outcome] || x.outcome;
    return `${r.controller}: ${what}.`;
  }

  _renameDialog(ctl, scene) {
    const input = h('input', { type: 'text', value: scene.name, 'aria-label': 'New name', maxlength: 255, autocomplete: 'off' });
    const go = h('button', { type: 'button', class: 'filled', text: 'Rename' });
    const cancel = h('button', { type: 'button', text: 'Cancel', onclick: () => this._dialog.close() });
    const running = ctl.running === scene.name;
    const note = h('div', { class: 'note', text: running ? 'It is playing: start another scene first, then rename it.' : 'The controller is backed up first.' });
    const error = this._open(`Rename ${scene.name}`, `on ${ctl.name}`, [h('label', { class: 'field' }, input), note], [cancel, go]);
    const check = () => {
      const name = input.value.trim();
      const taken = name !== scene.name && ctl.scenes.some((x) => x.name === name);
      error.textContent = taken ? `There is already a scene called ${name}.` : '';
      error.hidden = !taken;
      go.disabled = running || !name || name === scene.name || taken;
    };
    input.addEventListener('input', check);
    check();
    const run = this._busy(go, 'Renaming…', async () => {
      try {
        const out = await this._action('rename_scene', { device_id: ctl.device_id, scene: scene.name, new_name: input.value.trim() });
        const r = (out.results || [])[0] || {};
        if (r.outcome !== 'renamed') { error.textContent = r.reason || r.outcome; error.hidden = false; return; }
        this._dialog.close();
        this._toast(`Renamed to ${r.to}`);
      } catch (err) {
        error.textContent = err && err.message ? err.message : String(err);
        error.hidden = false;
      }
    });
    go.addEventListener('click', run);
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !go.disabled) { e.preventDefault(); run(); } });
    input.focus();
    input.select();
  }

  _deleteDialog(ctl, scene) {
    const running = ctl.running === scene.name;
    const go = h('button', { type: 'button', class: 'filled danger', text: 'Delete', disabled: running });
    const cancel = h('button', { type: 'button', text: 'Cancel', onclick: () => this._dialog.close() });
    const text = running ? 'It is playing: start another scene first, then delete it.' : 'The controller is backed up first, so the restore action can put it back.';
    const error = this._open(`Delete ${scene.name}?`, `from ${ctl.name}`, [h('div', { class: 'note', text })], [cancel, go]);
    go.addEventListener('click', this._busy(go, 'Deleting…', async () => {
      try {
        const out = await this._action('delete_scene', { device_id: ctl.device_id, scenes: [scene.name], force: true });
        const r = (out.results || [])[0] || {};
        if (r.outcome !== 'deleted') { error.textContent = r.reason || r.outcome; error.hidden = false; return; }
        this._dialog.close();
        this._toast(`Deleted ${scene.name}. Its backup is in ${(out.backup || '').split('/').slice(-2).join('/')}`);
      } catch (err) {
        error.textContent = err && err.message ? err.message : String(err);
        error.hidden = false;
      }
    }));
    cancel.focus();
  }
}

// ---- the card's settings, in the dashboard editor ------------------------------------------------------------------------------------

const SCHEMA = [
  { name: 'entity', required: true, selector: { entity: { domain: 'light', integration: DOMAIN } } },
  { name: 'name', selector: { text: {} } },
  { type: 'grid', name: '', schema: [
    { name: 'rows', selector: { number: { min: 2, max: 40, mode: 'box' } } },
    { name: 'stage_height', selector: { number: { min: 120, max: 600, step: 10, mode: 'box', unit_of_measurement: 'px' } } },
  ] },
];
const LABELS = { entity: 'Aurora light', name: 'Name', rows: 'Scenes shown before it scrolls', stage_height: 'Picture height' };

class NanoleafAuroraCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._form) {
      this._form = document.createElement('ha-form');
      this._form.computeLabel = (field) => LABELS[field.name] || field.name;
      this._form.addEventListener('value-changed', (e) => {
        this.dispatchEvent(new CustomEvent('config-changed', { detail: { config: e.detail.value }, bubbles: true, composed: true }));
      });
      this.append(this._form);
    }
    this._form.hass = this._hass;
    this._form.data = { rows: 6, stage_height: 220, ...this._config };
    this._form.schema = SCHEMA;
  }
}

if (!customElements.get(CARD)) {
  customElements.define(CARD, NanoleafAuroraCard);
  customElements.define(`${CARD}-editor`, NanoleafAuroraCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: CARD, name: 'Nanoleaf Aurora', description: 'The panels lit as the scene moves, with the controller\'s scenes to start, copy, rename and delete.', preview: true, documentationURL: 'https://github.com/katbyte/nanoleaf-aurora-taproot-ha' });
}
