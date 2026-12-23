// The Nanoleaf Aurora card: a controller's panels drawn where they sit and lit as its scene moves, and its scenes to start, edit, copy,
// rename and delete. Also a row for the entities card, and the lights' icon. Served by the integration, so there is nothing else to install.

// The lights' icon, nanoleaf-aurora:panels, a triangle of panels. First thing in the file: Home Assistant only finds an icon from a set that
// is already there when it first draws it, and never looks again.
{
  // an outline and a middle panel in one path: Home Assistant draws an icon's second path in a colour of its own, not the light's
  const PANELS = { path: 'M12 2.06 L22.77 20 H1.23 Z M12 5.94 L4.77 18 H19.23 Z M9.47 12.57 H14.53 L12 16.79 Z', viewBox: '0 0 24 24' };
  const getIcon = async (name) => (name === 'panels' ? PANELS : { path: '' });
  window.customIconsets = window.customIconsets || {};
  window.customIconsets['nanoleaf-aurora'] = getIcon;
  // the icon picker lists the icons of a set it is told about this way
  window.customIcons = window.customIcons || {};
  window.customIcons['nanoleaf-aurora'] = { getIcon, getIconList: async () => [{ name: 'panels', keywords: ['nanoleaf', 'aurora'] }] };
}

const DOMAIN = 'nanoleaf_aurora';
// Home Assistant's own Nanoleaf integration, which has the light a card or row is given: this integration adds to its device
const CORE = 'nanoleaf';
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
  const r = t <= 66 ? 255 : 329.7 * (t - 60) ** -0.1332;
  const g = t <= 66 ? 99.47 * Math.log(t) - 161.12 : 288.12 * (t - 60) ** -0.0755;
  const b = t >= 66 ? 255 : t <= 19 ? 0 : 138.52 * Math.log(t - 10) - 305.04;
  return [r, g, b].map((v) => Math.max(0, Math.min(255, v)));
}

const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const css = (c) => `rgb(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])})`;
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const smooth = (v) => { const t = clamp01(v); return t * t * (3 - 2 * t); };
const num = (v, fallback) => (typeof v === 'number' && Number.isFinite(v) ? v : fallback);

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
      // nColorsPerFrame is how many palette colours show at once, so the panels span one step fewer: three colours, two steps
      const span = Math.max(1, Math.min(n, num(o.nColorsPerFrame, 2)) - 1);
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
  if (!layout?.positionData) return null;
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
  edit: 'M4 6 H11 M15 6 H20 M13 4 V8 M4 12 H7 M11 12 H20 M9 10 V14 M4 18 H14 M18 18 H20 M16 16 V20',
  add: 'M12 5 V19 M5 12 H19',
  down: 'M7 10 L12 15 L17 10',
  check: 'M5 12.5 L10 17.5 L19 7',
  close: 'M6 6 L18 18 M18 6 L6 18',
  left: 'M15 6 L9 12 L15 18',
  right: 'M9 6 L15 12 L9 18',
  library: 'M5 4 H8 V20 H5 Z M10 4 H13 V20 H10 Z M15 5.5 L18 4.7 L21.5 19 L18.5 19.8 Z',
  code: 'M9 7 L4 12 L9 17 M15 7 L20 12 L15 17',
  pause: 'M8 5 V19 M16 5 V19',
  play: 'M7 5 L19 12 L7 19 Z',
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
  try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch { return null; }
}

function store(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage is off: the view lasts as long as the page */ }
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

const message = (err) => (err?.message ? err.message : String(err));

// a switch with its words, as Home Assistant's own dialogs have them
function toggleRow(input, text) {
  return h('label', { class: 'toggle' }, text, input, h('span', { class: 'track' }, h('span', { class: 'thumb' })));
}

// ---- the picture ---------------------------------------------------------------------------------------------------------------------

// An empty picture of panels, with a glow behind them. Each picture needs its own id, since two in one card share the filters' names.
function picture(id, label) {
  const blur = s('feGaussianBlur', { stdDeviation: 22 });
  const glow = s('g', { filter: `url(#${id})` });
  const tiles = s('g');
  const svg = s('svg', { class: 'picture', preserveAspectRatio: 'xMidYMid meet', role: 'img', 'aria-label': label }, s('defs', {}, s('filter', { id, x: '-20%', y: '-20%', width: '140%', height: '140%' }, blur)), glow, tiles);
  return { svg, blur, glow, tiles, panels: [] };
}

// puts the panels where place() says, unlit
function setPanels(pic, placed) {
  pic.glow.replaceChildren();
  pic.tiles.replaceChildren();
  pic.panels = [];
  if (!placed) return;

  pic.svg.setAttribute('viewBox', placed.viewBox);
  pic.blur.setAttribute('stdDeviation', placed.blur.toFixed(1));
  for (const p of placed.panels) {
    const halo = s('polygon', { points: p.path, fill: 'none' });
    const tile = s('polygon', { points: p.path, fill: css(OFF), style: 'stroke: var(--nla-stage)', 'stroke-width': (p.side * 0.03).toFixed(1), 'stroke-linejoin': 'round' });
    pic.glow.append(halo);
    pic.tiles.append(tile);
    pic.panels.push({ panel: p, halo, tile });
  }
}

// colours each panel by colourAt, dimmed to level; with no colourAt they are all dark glass
function lightUp(pic, colourAt, level) {
  pic.glow.setAttribute('opacity', colourAt ? '0.7' : '0');
  for (const { panel, halo, tile } of pic.panels) {
    const colour = colourAt ? css(mix(OFF, colourAt(panel), level)) : css(OFF);
    if (tile.getAttribute('fill') === colour) continue;
    tile.setAttribute('fill', colour);
    halo.setAttribute('fill', colourAt ? colour : 'none');
  }
}

const litCount = (ctl) => ((ctl?.layout?.positionData) || []).filter((p) => !UNLIT.has(p.shapeType)).length;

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
.menu { max-height: calc(100vh - 16px); overflow-y: auto; }
.menu .blank { width: 20px; flex: none; }
.menu .heading { font-size: 12px; line-height: 16px; font-weight: 500; color: var(--secondary-text-color); padding: 12px 16px 4px; }
dialog.editor { --nla-rail: var(--divider-color, #cfd8dc); padding: 0; width: min(1060px, calc(100vw - 32px)); height: min(720px, calc(100vh - 32px)); max-width: none; max-height: none; overflow: hidden; }
dialog.editor[open] { display: flex; flex-direction: column; }
dialog.editor button[disabled] { opacity: .45; cursor: default; }
.ed-top { flex: none; min-height: 68px; display: flex; align-items: center; gap: 12px; padding: 0 12px 0 8px; border-bottom: 1px solid var(--divider-color, #e0e0e0); }
.ed-top .ed-close { color: var(--primary-text-color); }
.ed-name { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.ed-name input { font: inherit; font-size: 20px; line-height: 28px; color: inherit; border: 0; border-bottom: 1px solid var(--divider-color, #bdbdbd); padding: 0 0 1px; background: none; width: 100%; max-width: 320px; border-radius: 0; }
.ed-name input:focus { outline: none; border-bottom: 2px solid var(--primary-color); padding-bottom: 0; }
.ed-small { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
.ed-big { font-size: 16px; line-height: 22px; }
.ed-status { flex: none; max-width: 240px; font-size: 12px; line-height: 16px; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ed-status.bad { color: var(--error-color, #c62828); }
.ed-split { flex: none; display: inline-flex; align-items: center; border: 1px solid var(--divider-color, #bdbdbd); border-radius: 20px; overflow: hidden; }
.ed-split button { min-height: 40px; border: 0; background: none; font-size: 14px; cursor: pointer; }
.ed-show { padding: 0 12px 0 16px; color: var(--primary-color) !important; font-weight: 500; }
.ed-pick { padding: 0 10px; border-left: 1px solid var(--divider-color, #bdbdbd) !important; display: flex; align-items: center; gap: 4px; max-width: 200px; }
.ed-pick span, .ed-target span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ed-save { flex: none; min-height: 40px; padding: 0 20px; border: 0; border-radius: 20px; background: var(--primary-color); color: var(--text-primary-color, #fff) !important; font-size: 14px; font-weight: 500; cursor: pointer; }
.ed-outline { flex: 1; min-height: 40px; padding: 0 16px; border: 1px solid var(--divider-color, #bdbdbd); border-radius: 20px; background: none; color: var(--primary-color) !important; font-size: 14px; font-weight: 500; cursor: pointer; }
.ed-text { min-height: 40px; padding: 0 16px; border: 0; border-radius: 20px; background: none; color: var(--primary-color) !important; font-size: 14px; font-weight: 500; cursor: pointer; }
.ed-split button:hover:not([disabled]), .ed-text:hover, .ed-outline:hover:not([disabled]), .ed-target:hover, .ed-icon:hover:not([disabled]), .ed-motion:hover { background: var(--nla-hover); }
.ed-confirm { flex: none; display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; padding: 6px 12px 6px 20px; font-size: 14px; background: color-mix(in srgb, var(--warning-color, #ff9800) 14%, transparent); }
.ed-confirm button { min-height: 40px; padding: 0 12px; border: 0; border-radius: 20px; background: none; color: var(--primary-color); font-size: 14px; font-weight: 500; cursor: pointer; }
.ed-confirm button.danger { color: var(--error-color, #c62828); }
.ed-grow { flex: 1; }
.ed-body { flex: 1; min-height: 0; display: grid; grid-template-columns: 400px minmax(0, 1fr); }
.ed-form { min-height: 0; overflow-y: auto; padding: 16px 20px; border-right: 1px solid var(--divider-color, #e0e0e0); display: flex; flex-direction: column; }
.ed-fields { display: flex; flex-direction: column; gap: 18px; }
.ed-section { display: flex; flex-direction: column; gap: 10px; }
.ed-section.ed-tight { gap: 6px; }
.ed-col { display: flex; flex-direction: column; }
.ed-motion { width: 100%; min-height: 56px; display: flex; align-items: center; justify-content: space-between; gap: 8px; border: 1px solid var(--divider-color, #bdbdbd); border-radius: 8px; background: none; padding: 0 12px 0 16px; text-align: left; cursor: pointer; }
.ed-motion svg { color: var(--secondary-text-color); flex: none; }
.ed-note { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
.ed-head { display: flex; align-items: baseline; gap: 8px; }
.ed-head .t { font-size: 14px; font-weight: 500; }
.ed-chips { display: flex; gap: 8px; flex-wrap: wrap; }
.ed-chip { width: 36px; height: 36px; border-radius: 8px; border: 0; padding: 0; cursor: pointer; box-shadow: inset 0 0 0 1px rgba(0,0,0,.12); }
.ed-chip[aria-pressed="true"] { box-shadow: 0 0 0 2px var(--card-background-color, #fff), 0 0 0 4px var(--primary-color); }
.ed-add { box-shadow: none; border: 1px dashed var(--secondary-text-color, #9e9e9e); background: none; color: var(--secondary-text-color); display: flex; align-items: center; justify-content: center; }
.ed-colour { border-radius: 12px; background: var(--secondary-background-color, #f5f5f5); padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; }
.ed-hsb { display: grid; grid-template-columns: 80px minmax(0, 1fr) 40px; align-items: center; gap: 10px; min-height: 32px; font-size: 12px; }
.ed-val { text-align: right; font-variant-numeric: tabular-nums; }
.ed-range { -webkit-appearance: none; appearance: none; width: 100%; height: 8px; margin: 0; border-radius: 4px; background: var(--track, var(--nla-rail)); cursor: pointer; }
.ed-range::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 20px; height: 20px; border-radius: 10px; border: 0; background: var(--thumb, #fff); box-shadow: 0 1px 3px rgba(0,0,0,.4); }
.ed-range::-moz-range-thumb { width: 20px; height: 20px; border-radius: 10px; border: 0; background: var(--thumb, #fff); box-shadow: 0 1px 3px rgba(0,0,0,.4); }
.ed-range.ed-thin { height: 4px; border-radius: 2px; --thumb: var(--primary-color); }
.ed-range:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 6px; }
.ed-tools { display: flex; align-items: center; gap: 2px; margin-top: 4px; }
.ed-hexlabel { display: flex; align-items: center; gap: 6px; font-size: 12px; }
.ed-hex { width: 84px; font-family: 'Roboto Mono', ui-monospace, monospace; font-size: 13px; color: inherit; border: 1px solid var(--divider-color, #bdbdbd); border-radius: 6px; padding: 5px 6px; background: var(--card-background-color, #fff); }
.ed-icon { flex: none; width: 36px; height: 36px; border: 0; border-radius: 18px; background: none; display: flex; align-items: center; justify-content: center; cursor: pointer; }
.ed-icon.danger { color: var(--error-color, #c62828); }
.ed-opts { display: flex; flex-direction: column; gap: 2px; }
.ed-opt { display: grid; grid-template-columns: 110px minmax(0, 1fr) 48px; align-items: center; gap: 10px; min-height: 40px; font-size: 14px; }
.ed-opt.ed-wide { grid-template-columns: 110px minmax(0, 1fr); min-height: 44px; }
.ed-seg { display: flex; border: 1px solid var(--divider-color, #bdbdbd); border-radius: 20px; overflow: hidden; }
.ed-seg button { flex: 1; min-width: 0; min-height: 36px; border: 0; background: none; font-size: 13px; cursor: pointer; padding: 0 4px; }
.ed-seg button + button { border-left: 1px solid var(--divider-color, #bdbdbd); }
.ed-seg button[aria-pressed="true"] { background: var(--nla-soft); color: var(--primary-color); font-weight: 500; }
.ed-json { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; }
.ed-json textarea { flex: 1; min-height: 260px; resize: none; font-family: 'Roboto Mono', ui-monospace, monospace; font-size: 12px; line-height: 18px; color: inherit; background: var(--secondary-background-color, #f5f5f5); border: 1px solid var(--divider-color, #e0e0e0); border-radius: 8px; padding: 10px 12px; }
.ed-json textarea:focus { outline: 2px solid var(--primary-color); border-color: transparent; }
.ed-error { font-size: 14px; line-height: 20px; color: var(--error-color, #c62828); }
.ed-row { display: flex; align-items: center; gap: 8px; }
.ed-preview { min-width: 0; min-height: 0; display: flex; flex-direction: column; gap: 10px; padding: 12px 16px 16px; }
.ed-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; }
.ed-target { min-width: 0; max-width: 100%; display: flex; align-items: center; gap: 4px; border: 0; background: none; padding: 8px 10px; border-radius: 8px; font-size: 14px; cursor: pointer; }
.ed-speed { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--secondary-text-color); }
.ed-speed .ed-range { width: 96px; }
.ed-speed .ed-val { width: 36px; }
.ed-stage { flex: 1; min-height: 180px; position: relative; border-radius: 12px; overflow: hidden; background: var(--nla-stage); }
.ed-stage svg.picture { position: absolute; inset: 0; width: 100%; height: 100%; }
.ed-cap, .ed-foot { display: none; }
@media (max-width: 760px) {
  dialog.editor { width: 100vw; height: 100vh; height: 100dvh; max-height: 100dvh; margin: 0; border-radius: 0; }
  .ed-top { min-height: 60px; gap: 4px; padding: 0 4px; }
  .ed-top .ed-status, .ed-top .ed-split, .ed-top .ed-save, .ed-name .ed-small, .ed-bar .ed-target, .ed-footnote { display: none; }
  .ed-name input { max-width: none; font-size: 18px; }
  .ed-body { display: flex; flex-direction: column; overflow-y: auto; }
  .ed-form { flex: none; overflow: visible; border-right: 0; padding: 8px 16px 16px; }
  .ed-preview { flex: none; order: -1; padding: 12px 16px 4px; gap: 6px; }
  .ed-stage { flex: none; height: 220px; }
  .ed-cap { display: block; }
  .ed-bar { justify-content: flex-end; }
  .ed-foot { flex: none; display: flex; flex-direction: column; gap: 8px; padding: 10px 16px 12px; border-top: 1px solid var(--divider-color, #e0e0e0); }
  .ed-foot .ed-status { max-width: none; }
  .ed-foot .ed-save { flex: 1; }
  .ed-opt { grid-template-columns: 96px minmax(0, 1fr) 48px; }
  .ed-opt.ed-wide { grid-template-columns: 96px minmax(0, 1fr); }
}
`;

// ---- the card ------------------------------------------------------------------------------------------------------------------------

class NanoleafAuroraCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._controllers = [];
    this._ctl = null;
    this._sig = {};
    this._light = null;
    this._editor = null;
    this._visible = true;
    this._frame = this._frame.bind(this);
  }

  static getConfigElement() {
    return document.createElement(`${CARD}-editor`);
  }

  static getStubConfig(hass) {
    return { entity: auroraLights(hass)[0] || '' };
  }

  setConfig(config) {
    if (!config?.entity) throw new Error('Pick an Aurora light for the card');
    this._config = { rows: 6, stage_height: 220, ...config };
    this._view = stored(this._viewKey()) || { turn: Number(this._config.turn) || 0, flip: !!this._config.mirror };
    this._sig = {};
    if (this._root) this._update();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.toggleAttribute('dark', !!(hass.themes?.darkMode));
    if (first || !this._unsubscribe) this._subscribe();
    if (this._root) this._updateAway();
  }

  getCardSize() {
    return 5 + Math.ceil(((this._config?.rows) || 6) * ROW / 50);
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
    // the editor goes with the card; what was not saved is lost, as when a page is left
    if (this._editor) this._editor.dialog.close();
    cancelAnimationFrame(this._raf);
  }

  _viewKey() {
    return `${CARD}-view-${this._config ? this._config.entity : ''}`;
  }

  _subscribe() {
    if (!this._hass || !this.isConnected || this._unsubscribe) return;
    this._unsubscribe = this._hass.connection.subscribeMessage((msg) => this._receive(msg.controllers || []), { type: `${DOMAIN}/subscribe` });
    this._unsubscribe.catch((err) => {
      this._problem(`The card cannot reach the integration: ${err?.message ? err.message : err}`);
    });
  }

  _receive(controllers) {
    this._received = true;
    this._controllers = controllers;
    this._ctl = controllerOf(controllers, this._config.entity);
    if (this._root) this._update();
    if (this._editor) this._editor.refresh();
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
      { icon: ICONS.add, text: 'New scene', run: () => this._edit(this._ctl, null) },
      { icon: ICONS.flash, text: 'Flash the panels', run: () => this._press('identify') },
      { icon: ICONS.backup, text: 'Back up scenes', run: () => this._backup() },
    ];
    this._more = h('button', { class: 'round', type: 'button', 'aria-label': 'More: new scene, flash the panels, back up', 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._popup(this._more, headItems) }, DOTS());
    this._powerWrap = power;
    const head = h('div', { class: 'head' }, this._badge, h('div', { class: 'titles' }, this._name, this._state, this._chip), power, this._more);

    this._pic = picture('glow', 'The panels, drawn where they sit, lit as the scene moves');
    this._turn = h('button', { type: 'button', 'aria-label': 'Turn the picture', title: 'Turn the picture', onclick: () => this._setView({ turn: (this._view.turn + 30) % 360 }) }, icon(ICONS.turn, 18));
    this._flip = h('button', { type: 'button', 'aria-label': 'Mirror the picture', title: 'Mirror the picture', onclick: () => this._setView({ flip: !this._view.flip }) }, icon(ICONS.mirror, 18));
    this._caption = h('div', { class: 'caption' });
    this._installing = h('div', { class: 'installing', hidden: true }, h('div', { class: 'title' }), h('div', { class: 'text', text: 'The controller goes quiet for about three minutes while it installs, then comes back on its own. Its scenes were backed up first.' }), h('div', { class: 'bar' }, h('div')));
    this._stage = h('div', { class: 'stage' }, this._pic.svg, h('div', { class: 'tools' }, this._turn, this._flip), this._caption, this._installing);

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
    const entity = this._hass?.states[config.entity];
    this._name.textContent = config.name || (ctl?.name) || (entity?.attributes.friendly_name) || config.entity;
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
    const panels = (ctl.layout?.positionData || []).filter((p) => !UNLIT.has(p.shapeType)).length;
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
      else if (scene?.palette?.length) { const c = scene.palette[Math.min(1, scene.palette.length - 1)]; colour = hsb(c.hue, c.saturation, Math.max(60, Math.min(82, c.brightness))); }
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
    const heard = this._ctl?.last_heard;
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
    setPanels(this._pic, place(ctl, this._view));
  }

  _draw(t, force) {
    const ctl = this._ctl;
    const lit = this._light;
    if (!ctl || (!force && !lit)) return;
    // brightness dims every panel alike; a panel at nothing is still drawn, as glass
    lightUp(this._pic, lit ? (p) => lit(t, p) : null, lit ? 0.12 + 0.88 * (ctl.brightness / 100) : 0);
  }

  _frame(now) {
    this._raf = requestAnimationFrame(this._frame);
    // thirty a second is plenty; nothing moves while the card is out of sight, and a still picture for those who ask for less motion
    if (document.hidden || now - (this._last || 0) < 33) return;
    this._last = now;
    const still = !!(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
    if (this._editor) this._editor.frame(now, still);
    if (!this._visible || still) return;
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
      { icon: ICONS.edit, text: 'Edit', run: () => this._edit(ctl, scene) },
      { icon: ICONS.copy, text: 'Copy to another controller', disabled: others.length === 0, run: () => this._copyDialog(ctl, scene) },
      { icon: ICONS.rename, text: 'Rename', run: () => this._renameDialog(ctl, scene) },
      { icon: ICONS.delete, text: 'Delete…', danger: true, run: () => this._deleteDialog(ctl, scene) },
    ];
    const more = h('button', { class: 'round', type: 'button', 'aria-label': `More for ${scene.name}: edit, copy, rename, delete`, 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._popup(more, items, 'Backed up before anything changes.', row) }, DOTS());
    const start = h('button', { class: 'start', type: 'button', 'aria-label': `Start ${scene.name}`, 'aria-current': running ? 'true' : null, onclick: () => this._start(scene.name) },
      swatch,
      h('span', { class: 'label' }, h('span', { class: 'scene', text: scene.name }), h('span', { class: 'motion', text: motion(scene) })),
      running ? h('span', { class: 'playing', text: 'Playing' }) : null);
    const row = h('div', { class: `row${running ? ' running' : ''}`, role: 'listitem' }, start, more);
    return row;
  }

  // A menu under its button, in the top layer so no scrolling list or card edge cuts it off. A click anywhere else closes it. An item
  // with checked is one of a set of choices, ticked when it is the current one. Inside the editor it goes in the editor, or it could not
  // be clicked.
  _popup(opener, items, note, row, host) {
    // the click that closed it, landing on its own button, should not open it again
    if (performance.now() - (opener._closedAt || 0) < 300) return;
    this._closeMenus();
    const menu = h('div', { class: 'menu', role: 'menu', popover: 'auto' });
    for (const item of items) {
      if (item.heading) { menu.append(h('div', { class: 'heading', role: 'presentation', text: item.heading })); continue; }
      const choice = item.checked !== undefined;
      const mark = choice ? (item.checked ? icon(ICONS.check) : h('span', { class: 'blank' })) : icon(item.icon);
      menu.append(h('button', { type: 'button', role: choice ? 'menuitemradio' : 'menuitem', 'aria-checked': choice ? String(item.checked) : null, class: item.danger ? 'danger' : null, disabled: item.disabled, onclick: () => { menu.hidePopover(); item.run(); } }, mark, item.text));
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
    (host || this.shadowRoot).append(menu);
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
    return key === 'light' ? this._config.entity : this._ctl?.entities?.[key];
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
      this._toast(message(err));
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

  // through this integration's scene list where it is there: it leaves a scene that is playing to play, where the light would start it over
  _start(name) {
    const scenes = this._entity('scene');
    if (scenes) this._service('select', 'select_option', { entity_id: scenes, option: name });
    else this._service('light', 'turn_on', { entity_id: this._config.entity, effect: name });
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
      this._toast(message(err));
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
    const go = h('button', { type: 'button', class: 'filled' });
    const count = () => { go.textContent = `Copy to ${chosen.size}`; go.disabled = chosen.size === 0; };
    count();
    const cancel = h('button', { type: 'button', text: 'Cancel', onclick: () => this._dialog.close() });
    const error = this._open(`Copy ${scene.name}`, `from ${from.name}, exactly as it holds it`, [
      h('div', { class: 'targets' }, rows),
      h('div', { class: 'switches' }, toggleRow(select, 'Start it there once copied'), toggleRow(force, 'Replace a different scene of the same name')),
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
        error.textContent = message(err);
        error.hidden = false;
      }
    }));
    go.disabled = chosen.size === 0;
  }

  // one controller's part of a copy or a save, said plainly
  _said(r, words = COPIED) {
    if (r.error) return `${r.controller}: ${r.error}.`;
    const x = (r.results || [])[0] || {};
    const why = (x.outcome === 'refused' || x.outcome === 'failed') && x.reason ? `: ${x.reason}` : '';
    return `${r.controller}: ${words[x.outcome] || x.outcome}${why}.`;
  }

  // opens the editor on a copy of one of a controller's scenes, read whole, or on a new one
  async _edit(ctl, scene) {
    if (!ctl || this._editor) return;
    try {
      const plugins = (await this._hass.callWS({ type: `${DOMAIN}/plugins`, entry_id: ctl.entry_id })).plugins || [];
      const whole = scene ? (await this._hass.callWS({ type: `${DOMAIN}/scene`, entry_id: ctl.entry_id, scene: scene.name })).scene : null;
      this._editor = new SceneEditor(this, ctl, plugins, whole || newScene(plugins, ctl), whole ? { entry_id: ctl.entry_id, name: scene.name } : null);
    } catch (err) {
      this._toast(message(err));
    }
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
        error.textContent = message(err);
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
        error.textContent = message(err);
        error.hidden = false;
      }
    }));
    cancel.focus();
  }
}

// ---- the scene editor ----------------------------------------------------------------------------------------------------------------

// how the dialogs say what happened to a scene on each controller
const COPIED = { added: 'copied', replaced: 'replaced', unchanged: 'already had it', refused: 'not copied', failed: 'failed' };
const SAVED = { added: 'saved', replaced: 'saved over the old one', unchanged: 'already had it', refused: 'not saved', failed: 'failed' };

// the motion a new scene starts with
const FLOW = '027842e4-e1d6-4a4c-a731-be74a1ebd4cf';

// what the editor calls the options a motion takes, and how it shows their values; one it does not know goes by its own name
const SECONDS = (v) => `${(v / 10).toFixed(1).replace(/\.0$/, '')} s`;
const OPTIONS = {
  transTime: { label: 'Transition', show: SECONDS },
  delayTime: { label: 'Pause', show: SECONDS },
  linDirection: { label: 'Direction' },
  loop: { label: 'Loop' },
  nColorsPerFrame: { label: 'Colours at once' },
  mainColorProb: { label: 'First colour', show: (v) => `${Math.round(v)}%` },
};

function rgbToHsb([r, g, b]) {
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let hue = 0;
  if (d) hue = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return { hue: Math.round((hue * 60 + 360) % 360) % 360, saturation: Math.round(max ? (d / max) * 100 : 0), brightness: Math.round((max / 255) * 100) };
}

const hexOf = (c) => `#${c.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('').toUpperCase()}`;

// whether a value is one an option of a motion takes
function fits(option, value) {
  if (value === undefined || value === null) return false;
  if (option.type === 'bool') return typeof value === 'boolean';
  if (option.type === 'string') return typeof value === 'string' && (!Array.isArray(option.strings) || option.strings.includes(value));
  return typeof value === 'number' && !(value < option.minValue) && !(value > option.maxValue);
}

// a motion's options for a scene: the value the scene had where the motion takes it, the motion's own default where not
function optionsFor(plugin, old) {
  const had = new Map((Array.isArray(old) ? old : []).filter((o) => o && typeof o.name === 'string').map((o) => [o.name, o.value]));
  return ((plugin?.pluginConfig) || []).map((c) => ({ name: c.name, value: fits(c, had.get(c.name)) ? had.get(c.name) : c.defaultValue }));
}

// a scene to start from, shaped like the ones the controller writes: Flow, in blues, under a name the controller does not have yet
function newScene(plugins, ctl) {
  const flow = plugins.find((p) => p.uuid === FLOW) || plugins.find((p) => p.type === 'color');
  let name = 'New scene';
  for (let i = 2; ctl.scenes.some((x) => x.name === name); i++) name = `New scene ${i}`;
  const palette = [[218, 92, 57], [207, 87, 90], [187, 100, 83], [187, 43, 92]].map(([hue, saturation, brightness]) => ({ hue, saturation, brightness, probability: 0 }));
  return { version: '2.0', animName: name, animType: 'plugin', colorType: 'HSB', palette, pluginType: flow ? flow.type : 'color', pluginUuid: flow ? flow.uuid : FLOW, pluginOptions: optionsFor(flow, []), hasOverlay: false };
}

// fills a thin slider's track up to its thumb
function paintRange(input) {
  const min = Number(input.min), max = Number(input.max);
  const pct = max > min ? ((Number(input.value) - min) / (max - min)) * 100 : 0;
  input.style.setProperty('--track', `linear-gradient(to right, var(--primary-color) ${pct}%, var(--nla-rail) ${pct}%)`);
}

// The scene editor: a scene's motion, palette and options, with a preview on a controller's layout. It works on a copy; nothing reaches
// a controller until it is shown or saved, and saving goes through the same checks and backups as a copy. Fields the form does not show
// are kept as they were read.
class SceneEditor {
  constructor(card, home, plugins, scene, origin) {
    this.card = card;
    this.home = home;
    this.plugins = plugins;
    this.scene = scene;
    // the controller and name it was read from or last saved as; null for a scene not saved anywhere yet
    this.origin = origin;
    this.saved = JSON.stringify(scene);
    this.chosen = 0;
    this.target = home.entry_id;
    this.view = { ...card._view };
    this.speed = 1;
    this.paused = false;
    this.t = 0;
    this.note = null;

    this._build();
    this._render();
    this.dialog.showModal();
    if (scene.animType !== 'plugin') this._json();
  }

  // ---- building it once ----------------------------------------------------------------------------------------------------------

  _build() {
    const card = this.card;
    const round = (label, mark, run, extra = {}) => h('button', { type: 'button', class: 'round', 'aria-label': label, title: label, onclick: run, ...extra }, typeof mark === 'string' ? icon(mark) : mark);
    const tool = (label, d, run, cls) => h('button', { type: 'button', class: `ed-icon${cls ? ` ${cls}` : ''}`, 'aria-label': label, title: label, onclick: run }, icon(d, 18));

    // the bar along the top
    this.nameInput = h('input', { type: 'text', maxlength: 255, autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Scene name' });
    this.nameInput.value = this.scene.animName || '';
    this.nameInput.addEventListener('input', () => { this.scene.animName = this.nameInput.value.trim(); this._changed(); });
    this.status = [h('span', { class: 'ed-status', role: 'status' }), h('span', { class: 'ed-status' })];
    this.showBtn = h('button', { type: 'button', class: 'ed-show', text: 'Show on', onclick: () => this._show(this.showBtn) });
    this.showPick = h('button', { type: 'button', class: 'ed-pick', 'aria-label': 'Which controller to show it on', 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._pickTarget(this.showPick) }, h('span'), icon(ICONS.down, 16));
    this.saveBtn = h('button', { type: 'button', class: 'ed-save', text: 'Save to controller…', onclick: () => this._saveDialog() });
    const moreItems = () => [
      { icon: ICONS.library, text: 'Save to library', run: () => this._toLibrary() },
      this.jsonPane.hidden ? { icon: ICONS.code, text: 'Edit as JSON', run: () => this._json() } : { icon: ICONS.edit, text: 'Back to the form', disabled: this.scene.animType !== 'plugin', run: () => this._form() },
    ];
    this.more = round('More: save to library, edit as JSON', DOTS(), () => card._popup(this.more, moreItems(), null, null, this.dialog), { 'aria-haspopup': 'menu', 'aria-expanded': 'false' });
    const top = h('div', { class: 'ed-top' },
      round('Close the editor', ICONS.close, () => this._close(), { class: 'round ed-close' }),
      h('label', { class: 'ed-name' }, h('span', { class: 'ed-small', text: 'Scene name' }), this.nameInput),
      this.status[0],
      h('span', { class: 'ed-split' }, this.showBtn, this.showPick),
      this.saveBtn,
      this.more);

    this.confirm = h('div', { class: 'ed-confirm', hidden: true, role: 'alert' },
      h('span', { text: 'Close without saving your changes?' }),
      h('span', { class: 'ed-grow' }),
      h('button', { type: 'button', text: 'Keep editing', onclick: () => { this.confirm.hidden = true; } }),
      h('button', { type: 'button', class: 'danger', text: 'Close without saving', onclick: () => this.dialog.close() }));

    // the motion
    this.motionName = h('span', { class: 'ed-big' });
    this.motionBtn = h('button', { type: 'button', class: 'ed-motion', 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._pickMotion() }, h('span', { class: 'ed-col' }, h('span', { class: 'ed-small', text: 'Motion' }), this.motionName), icon(ICONS.down, 20));
    this.motionNote = h('div', { class: 'ed-note' });
    this.motionBox = h('div', { class: 'ed-section ed-tight' }, this.motionBtn, this.motionNote);

    // the palette, and the colour picked in it
    this.paletteCount = h('span', { class: 'ed-small' });
    this.chips = h('div', { class: 'ed-chips' });
    const slider = (label, max, part) => {
      const input = h('input', { type: 'range', class: 'ed-range', min: 0, max, step: 1, 'aria-label': label });
      const out = h('span', { class: 'ed-val' });
      input.addEventListener('input', () => this._setColour({ [part]: Number(input.value) }));
      return { input, out, row: h('label', { class: 'ed-hsb' }, h('span', { text: label }), input, out) };
    };
    this.hsb = { hue: slider('Hue', 359, 'hue'), saturation: slider('Saturation', 100, 'saturation'), brightness: slider('Brightness', 100, 'brightness') };
    this.hsb.hue.input.style.setProperty('--track', 'linear-gradient(to right, #f00, #ff0, #0f0, #0ff, #00f, #f0f, #f00)');
    this.hex = h('input', { type: 'text', class: 'ed-hex', maxlength: 7, autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Hex colour' });
    this.hex.addEventListener('change', () => this._fromHex());
    this.hex.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); this._fromHex(); } });
    this.earlier = tool('Move it earlier', ICONS.left, () => this._move(-1));
    this.later = tool('Move it later', ICONS.right, () => this._move(1));
    this.another = tool('Another of this colour', ICONS.copy, () => this._duplicate());
    this.remove = tool('Take it out of the palette', ICONS.delete, () => this._remove(), 'danger');
    this.colourBox = h('div', { class: 'ed-colour' }, this.hsb.hue.row, this.hsb.saturation.row, this.hsb.brightness.row,
      h('div', { class: 'ed-tools' }, h('label', { class: 'ed-hexlabel' }, 'Hex', this.hex), h('span', { class: 'ed-grow' }), this.earlier, this.later, this.another, this.remove));
    this.paletteBox = h('div', { class: 'ed-section' }, h('div', { class: 'ed-head' }, h('span', { class: 't', text: 'Palette' }), this.paletteCount), this.chips, this.colourBox);

    // the motion's options
    this.options = h('div', { class: 'ed-opts' });
    this.optionsBox = h('div', { class: 'ed-section ed-tight' }, h('div', { class: 'ed-head' }, h('span', { class: 't', text: 'Options' })), this.options);
    this.form = h('div', { class: 'ed-fields' }, this.motionBox, this.paletteBox, this.optionsBox);

    // the whole scene as text, for fields the form does not show and scenes it cannot
    this.jsonArea = h('textarea', { spellcheck: 'false', autocomplete: 'off', 'aria-label': 'The scene as JSON' });
    this.jsonError = h('div', { class: 'ed-error', hidden: true, role: 'alert' });
    this.jsonNote = h('div', { class: 'ed-note' });
    this.jsonPane = h('div', { class: 'ed-json', hidden: true }, this.jsonNote, this.jsonArea, this.jsonError,
      h('div', { class: 'ed-row' }, h('span', { class: 'ed-grow' }), h('button', { type: 'button', class: 'ed-text', text: 'Cancel', onclick: () => this._form() }), h('button', { type: 'button', class: 'ed-save', text: 'Apply', onclick: () => this._applyJson() })));

    // the preview
    this.pic = picture('edglow', "The scene on the controller's layout, as it would move");
    this.previewPick = h('button', { type: 'button', class: 'ed-target', 'aria-haspopup': 'menu', 'aria-expanded': 'false', onclick: () => this._pickTarget(this.previewPick) }, h('span'), icon(ICONS.down, 16));
    this.speedInput = h('input', { type: 'range', class: 'ed-range ed-thin', min: -2, max: 2, step: 1, 'aria-label': 'Preview speed' });
    this.speedInput.value = '0';
    this.speedOut = h('span', { class: 'ed-val', text: '1×' });
    this.speedInput.addEventListener('input', () => {
      this.speed = 2 ** Number(this.speedInput.value);
      this.speedOut.textContent = `${this.speed}×`;
      this.speedInput.setAttribute('aria-valuetext', `${this.speed} times`);
      paintRange(this.speedInput);
    });
    paintRange(this.speedInput);
    this.pauseBtn = h('button', { type: 'button', class: 'ed-icon', onclick: () => { this.paused = !this.paused; this._renderPause(); } });
    this.flipBtn = h('button', { type: 'button', 'aria-label': 'Mirror the picture', title: 'Mirror the picture', onclick: () => this._setView({ flip: !this.view.flip }) }, icon(ICONS.mirror, 18));
    const turn = h('button', { type: 'button', 'aria-label': 'Turn the picture', title: 'Turn the picture', onclick: () => this._setView({ turn: (this.view.turn + 30) % 360 }) }, icon(ICONS.turn, 18));
    this.caption = h('div', { class: 'caption ed-cap' });
    const preview = h('div', { class: 'ed-preview' },
      h('div', { class: 'ed-bar' }, this.previewPick, h('span', { class: 'ed-grow' }), h('label', { class: 'ed-speed' }, 'Speed', this.speedInput, this.speedOut), this.pauseBtn),
      h('div', { class: 'ed-stage' }, this.pic.svg, h('div', { class: 'tools' }, turn, this.flipBtn), this.caption),
      h('div', { class: 'ed-note ed-footnote', text: 'A likeness worked out from the scene. Show on puts it on the real panels without saving; the controller goes back to its own scene when another one starts.' }));

    // on a phone the two buttons sit along the bottom
    this.footShow = h('button', { type: 'button', class: 'ed-outline', text: 'Show on panels', onclick: () => this._show(this.footShow) });
    this.footSave = h('button', { type: 'button', class: 'ed-save', text: 'Save to controller…', onclick: () => this._saveDialog() });
    const foot = h('div', { class: 'ed-foot' }, this.status[1], h('div', { class: 'ed-row' }, this.footShow, this.footSave));

    this.dialog = h('dialog', { class: 'editor', 'aria-label': 'Scene editor' }, top, this.confirm, h('div', { class: 'ed-body' }, h('div', { class: 'ed-form' }, this.form, this.jsonPane), preview), foot);
    this.dialog.addEventListener('cancel', (e) => { e.preventDefault(); this._close(); });
    this.dialog.addEventListener('close', () => this._gone());
    card.shadowRoot.append(this.dialog);
  }

  // ---- showing the scene ---------------------------------------------------------------------------------------------------------

  // the whole form again, from the scene
  _render() {
    const plugin = this._plugin();
    const form = this.scene.animType === 'plugin';
    this.motionBox.hidden = this.paletteBox.hidden = this.optionsBox.hidden = !form;
    this.motionName.textContent = plugin ? plugin.name : 'A motion this controller does not have';
    this.motionNote.textContent = !plugin ? 'Pick one of the controller\'s own.' : plugin.type === 'rhythm' ? `${plugin.description || ''} It needs the Rhythm module.` : plugin.description || '';
    this._renderChips();
    this._renderColour();
    this._renderOptions(plugin);
    this.refresh();
  }

  _renderChips() {
    const palette = Array.isArray(this.scene.palette) ? this.scene.palette : [];
    this.chosen = Math.max(0, Math.min(this.chosen, palette.length - 1));
    this.paletteCount.textContent = palette.length === 1 ? '1 colour' : `${palette.length} colours, in the order they appear`;
    const focused = this.chips.contains(this.card.shadowRoot.activeElement);
    const chips = palette.map((c, i) => {
      const chip = h('button', { type: 'button', class: 'ed-chip', 'aria-label': `Colour ${i + 1}`, 'aria-pressed': String(i === this.chosen), onclick: () => { this.chosen = i; this._renderChips(); this._renderColour(); } });
      chip.style.background = css(hsb(c.hue, c.saturation, c.brightness));
      return chip;
    });
    const add = h('button', { type: 'button', class: 'ed-chip ed-add', 'aria-label': 'Add a colour', title: 'Add a colour', onclick: () => this._add() }, icon(ICONS.add, 18));
    this.chips.replaceChildren(...chips, add);
    if (focused && chips[this.chosen]) chips[this.chosen].focus();
  }

  _renderColour() {
    const palette = Array.isArray(this.scene.palette) ? this.scene.palette : [];
    const c = palette[this.chosen];
    this.colourBox.hidden = !c;
    if (!c) return;

    const v = { hue: num(c.hue, 0), saturation: num(c.saturation, 0), brightness: num(c.brightness, 0) };
    for (const part of Object.keys(this.hsb)) {
      this.hsb[part].input.value = String(Math.round(v[part]));
      this.hsb[part].out.textContent = String(Math.round(v[part]));
    }
    this.hsb.saturation.input.style.setProperty('--track', `linear-gradient(to right, ${css(hsb(v.hue, 0, Math.max(30, v.brightness)))}, ${css(hsb(v.hue, 100, Math.max(30, v.brightness)))})`);
    this.hsb.brightness.input.style.setProperty('--track', `linear-gradient(to right, #000, ${css(hsb(v.hue, v.saturation, 100))})`);
    if (this.card.shadowRoot.activeElement !== this.hex) this.hex.value = hexOf(hsb(v.hue, v.saturation, v.brightness));
    this.earlier.disabled = this.chosen === 0;
    this.later.disabled = this.chosen === palette.length - 1;
    this.remove.disabled = palette.length <= 1;
  }

  _renderOptions(plugin) {
    const config = (plugin?.pluginConfig) || [];
    if (!config.length) {
      this.options.replaceChildren(h('div', { class: 'ed-note', text: plugin && plugin.type === 'rhythm' ? 'It takes no options: it follows the music.' : 'This motion takes no options.' }));
      return;
    }
    this.options.replaceChildren(...config.map((c) => this._option(c)));
  }

  // one option's row, built from what the controller says the option takes
  _option(c) {
    const look = OPTIONS[c.name] || { label: c.name };
    const had = this._value(c.name);
    const now = fits(c, had) ? had : c.defaultValue;

    if (c.type === 'bool') {
      const input = h('input', { type: 'checkbox', 'aria-label': look.label });
      input.checked = !!now;
      input.addEventListener('change', () => this._set(c.name, input.checked));
      return toggleRow(input, look.label);
    }
    if (c.type === 'string' && Array.isArray(c.strings)) {
      const group = h('span', { class: 'ed-seg', role: 'group', 'aria-label': look.label });
      for (const value of c.strings) {
        group.append(h('button', { type: 'button', text: value.charAt(0).toUpperCase() + value.slice(1), 'aria-pressed': String(value === now), onclick: (e) => {
          for (const b of group.children) b.setAttribute('aria-pressed', String(b === e.currentTarget));
          this._set(c.name, value);
        } }));
      }
      return h('div', { class: 'ed-opt ed-wide' }, h('span', { text: look.label }), group);
    }
    if (c.type === 'int' || c.type === 'double') {
      const min = num(c.minValue, 0), max = num(c.maxValue, 100);
      // a long range is spread so the short end, where most scenes sit, gets most of the slider
      const wide = max - min > 100;
      const toPos = (v) => (wide ? Math.round(Math.sqrt((v - min) / (max - min)) * 1000) : v);
      const fromPos = (p) => Math.max(min, Math.min(max, wide ? Math.round(min + (max - min) * (p / 1000) ** 2) : p));
      const input = h('input', { type: 'range', class: 'ed-range ed-thin', min: wide ? 0 : min, max: wide ? 1000 : max, step: 1, 'aria-label': look.label });
      const out = h('span', { class: 'ed-val' });
      const show = (v) => {
        out.textContent = look.show ? look.show(v) : String(v);
        input.setAttribute('aria-valuetext', out.textContent);
        paintRange(input);
      };
      input.value = String(toPos(num(now, min)));
      show(num(now, min));
      input.addEventListener('input', () => { const v = fromPos(Number(input.value)); show(v); this._set(c.name, v); });
      return h('label', { class: 'ed-opt' }, h('span', { text: look.label }), input, out);
    }
    return h('div', { class: 'ed-opt' }, h('span', { text: look.label }), h('span', { class: 'ed-note', text: JSON.stringify(now) }));
  }

  _renderPause() {
    const label = this.paused ? 'Play the preview' : 'Pause the preview';
    this.pauseBtn.setAttribute('aria-label', label);
    this.pauseBtn.title = label;
    this.pauseBtn.replaceChildren(icon(this.paused ? ICONS.play : ICONS.pause, 20));
  }

  // what depends on the scene or the controllers but is not the form: the status, the buttons, the preview
  refresh() {
    const ctl = this._targetCtl();
    const name = ctl ? ctl.name : 'no controller';
    const usable = !!ctl && ctl.reachable && !ctl.upgrading;
    const problem = this._problem();

    this.showPick.firstChild.textContent = name;
    this.previewPick.firstChild.textContent = `Preview on ${name}, ${litCount(ctl)} panels`;
    this.caption.textContent = `on ${name}'s layout`;
    for (const b of [this.showBtn, this.footShow]) b.disabled = !!problem || !usable;
    for (const b of [this.saveBtn, this.footSave]) b.disabled = !!problem;
    this.flipBtn.setAttribute('aria-pressed', String(!!this.view.flip));
    this._renderPause();

    let text = '', bad = false;
    if (problem) { text = problem; bad = true; }
    else if (this.note) { text = this.note.text; bad = this.note.bad; }
    else if (this._dirty()) text = this.origin ? 'Changed, not saved' : 'Not saved yet';
    else text = this.origin ? `As saved on ${this._name(this.origin.entry_id)}` : 'Not saved yet';
    for (const el of this.status) {
      el.textContent = text;
      el.title = text;
      el.classList.toggle('bad', bad);
    }

    const sig = JSON.stringify([ctl?.layout, ctl?.orientation, this.view]);
    if (sig !== this.layoutSig) {
      this.layoutSig = sig;
      setPanels(this.pic, ctl ? place(ctl, this.view) : null);
    }
    const scene = this.scene;
    this.lit = scene.animType === 'plugin' ? sampler({ palette: scene.palette, options: this._options(), pluginUuid: scene.pluginUuid, kind: scene.pluginType }) : null;
  }

  // drawn by the card, thirty times a second
  frame(now, still) {
    const dt = this.at ? Math.min(0.1, (now - this.at) / 1000) : 0;
    this.at = now;
    if (!this.paused && !still) this.t += dt * this.speed;
    const lit = this.lit;
    lightUp(this.pic, lit ? (p) => lit(this.t, p) : null, 1);
  }

  // ---- reading the scene ---------------------------------------------------------------------------------------------------------

  _plugin() {
    return this.plugins.find((p) => p.uuid === this.scene.pluginUuid) || null;
  }

  _value(name) {
    const o = (Array.isArray(this.scene.pluginOptions) ? this.scene.pluginOptions : []).find((x) => x && x.name === name);
    return o ? o.value : undefined;
  }

  _options() {
    const out = {};
    for (const o of Array.isArray(this.scene.pluginOptions) ? this.scene.pluginOptions : []) if (o && typeof o.name === 'string') out[o.name] = o.value;
    return out;
  }

  // the scene as the card's rows describe one, to tell whether a controller has it already
  _described() {
    return { type: this.scene.animType, pluginUuid: this.scene.pluginUuid, palette: this.scene.palette, options: this._options() };
  }

  _targetCtl() {
    const all = this.card._controllers;
    return all.find((c) => c.entry_id === this.target) || all.find((c) => c.entry_id === this.home.entry_id) || null;
  }

  _name(entryId) {
    const c = this.card._controllers.find((x) => x.entry_id === entryId);
    return c ? c.name : 'a controller';
  }

  _dirty() {
    return JSON.stringify(this.scene) !== this.saved;
  }

  // what stops it being shown or saved, if anything
  _problem() {
    const name = typeof this.scene.animName === 'string' ? this.scene.animName.trim() : '';
    if (!name) return 'Give it a name';
    if (/^\*.*\*$/.test(name)) return 'Names between stars are the controller\'s own';
    if (this.scene.animType === 'plugin' && !(Array.isArray(this.scene.palette) && this.scene.palette.length)) return 'Add a colour';
    return '';
  }

  // ---- changing the scene --------------------------------------------------------------------------------------------------------

  _changed() {
    this.note = null;
    this.confirm.hidden = true;
    this.refresh();
  }

  _say(text, bad = false) {
    this.note = { text, bad };
    this.refresh();
  }

  _set(name, value) {
    if (!Array.isArray(this.scene.pluginOptions)) this.scene.pluginOptions = [];
    const o = this.scene.pluginOptions.find((x) => x && x.name === name);
    if (o) o.value = value;
    else this.scene.pluginOptions.push({ name, value });
    this._changed();
  }

  _setMotion(plugin) {
    if (plugin.uuid === this.scene.pluginUuid) return;
    this.scene.pluginUuid = plugin.uuid;
    this.scene.pluginType = plugin.type;
    // the old motion's options go; the new one's keep a value the old had where it fits, and a scene that moves to sound has none
    const options = optionsFor(plugin, this.scene.pluginOptions);
    if (options.length) this.scene.pluginOptions = options;
    else delete this.scene.pluginOptions;
    this._render();
    this._changed();
  }

  _setColour(change) {
    const palette = this.scene.palette;
    if (!Array.isArray(palette) || !palette[this.chosen]) return;
    const c = { ...palette[this.chosen], ...change };
    palette[this.chosen] = c;
    const chip = this.chips.children[this.chosen];
    if (chip) chip.style.background = css(hsb(c.hue, c.saturation, c.brightness));
    this._renderColour();
    this._changed();
  }

  _fromHex() {
    const m = /^#?([0-9a-f]{6}|[0-9a-f]{3})$/i.exec(this.hex.value.trim());
    const c = (this.scene.palette || [])[this.chosen];
    if (!m) {
      if (c) this.hex.value = hexOf(hsb(c.hue, c.saturation, c.brightness));
      return;
    }
    const v = m[1].length === 3 ? [...m[1]].map((x) => x + x).join('') : m[1];
    this._setColour(rgbToHsb([0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16))));
  }

  _palette(work) {
    if (!Array.isArray(this.scene.palette)) this.scene.palette = [];
    work(this.scene.palette);
    this._renderChips();
    this._renderColour();
    this._changed();
  }

  // a new colour after the picked one, turned a little round the wheel from it
  _add() {
    this._palette((palette) => {
      const from = palette[this.chosen];
      const next = from ? { ...from, hue: Math.round(num(from.hue, 0) + 40) % 360 } : { hue: 200, saturation: 100, brightness: 100, probability: 0 };
      const at = from ? this.chosen + 1 : palette.length;
      palette.splice(at, 0, next);
      this.chosen = at;
    });
  }

  _duplicate() {
    this._palette((palette) => {
      palette.splice(this.chosen + 1, 0, { ...palette[this.chosen] });
      this.chosen += 1;
    });
  }

  _move(by) {
    this._palette((palette) => {
      const to = this.chosen + by;
      if (to < 0 || to >= palette.length) return;
      [palette[this.chosen], palette[to]] = [palette[to], palette[this.chosen]];
      this.chosen = to;
    });
  }

  _remove() {
    this._palette((palette) => {
      if (palette.length > 1) palette.splice(this.chosen, 1);
    });
  }

  _setView(change) {
    this.view = { ...this.view, ...change };
    this.refresh();
  }

  // ---- menus ---------------------------------------------------------------------------------------------------------------------

  _pickMotion() {
    const item = (p) => ({ checked: p.uuid === this.scene.pluginUuid, text: p.name, run: () => this._setMotion(p) });
    const colour = this.plugins.filter((p) => p.type !== 'rhythm');
    const sound = this.plugins.filter((p) => p.type === 'rhythm');
    const items = [...colour.map(item), ...(sound.length ? [{ heading: 'Moves to sound' }, ...sound.map(item)] : [])];
    this.card._popup(this.motionBtn, items, null, null, this.dialog);
  }

  _pickTarget(opener) {
    const items = this.card._controllers.map((c) => ({ checked: c.entry_id === this.target, text: c.name, disabled: !c.reachable || !!c.upgrading, run: () => { this.target = c.entry_id; this.refresh(); } }));
    this.card._popup(opener, items, null, null, this.dialog);
  }

  // ---- doing things --------------------------------------------------------------------------------------------------------------

  async _busy(button, text, work) {
    const was = button.textContent;
    button.disabled = true;
    button.textContent = text;
    try {
      await work();
    } finally {
      button.textContent = was;
      this.refresh();
    }
  }

  _show(button) {
    const ctl = this._targetCtl();
    if (!ctl || this._problem()) return;
    this._busy(button, 'Showing…', async () => {
      try {
        await this.card._action('show_scene', { device_id: [ctl.device_id], scene_data: this.scene });
        this._say(`Showing on ${ctl.name}, not saved`);
      } catch (err) {
        this._say(message(err), true);
      }
    });
  }

  async _toLibrary() {
    if (this._problem()) return;
    try {
      const out = await this.card._action('save_to_library', { scene_data: this.scene });
      this._say(`Kept in the library as ${out.file}`);
    } catch (err) {
      this._say(message(err), true);
    }
  }

  // Which controllers to save it to, on top of the editor. Saving it back over the scene it was opened from is what most saves are, so
  // that replaces without asking; any other scene of the name is only replaced when the switch says so.
  _saveDialog() {
    if (this._problem()) return;
    const card = this.card;
    const scene = this.scene;
    const name = scene.animName;
    const back = this.origin && this.origin.name === name ? this.origin.entry_id : null;
    const chosen = new Set();
    const go = h('button', { type: 'button', class: 'filled' });
    const count = () => { go.textContent = `Save to ${chosen.size}`; go.disabled = chosen.size === 0; };

    const rows = card._controllers.map((c) => {
      const there = c.scenes.find((x) => x.name === name);
      const usable = c.reachable && !c.upgrading;
      let why = "doesn't have it", warn = false;
      if (!usable) why = 'not answering';
      else if (there && alike(there, this._described())) why = 'has it already';
      else if (there && c.entry_id === back) why = 'has the one you opened, which this replaces';
      else if (there) { why = 'has a different scene of this name'; warn = true; }
      const pick = usable && c.entry_id === this.target;
      if (pick) chosen.add(c.device_id);
      const box = h('input', { type: 'checkbox', checked: pick, disabled: !usable, 'aria-label': c.name, onchange: () => { if (box.checked) chosen.add(c.device_id); else chosen.delete(c.device_id); count(); } });
      return h('label', { class: `check${usable ? '' : ' off'}` }, box, h('span', { class: 'what' }, h('span', { class: 'n', text: c.name }), h('span', { class: `why${warn ? ' warn' : ''}`, text: why })));
    });
    const select = h('input', { type: 'checkbox', checked: true, 'aria-label': 'Start it there once saved' });
    const force = h('input', { type: 'checkbox', checked: !!back, 'aria-label': 'Replace a different scene of the same name' });
    count();

    const cancel = h('button', { type: 'button', text: 'Cancel', onclick: () => card._dialog.close() });
    const error = card._open(`Save ${name}`, 'to the controllers you pick', [
      h('div', { class: 'targets' }, rows),
      h('div', { class: 'switches' }, toggleRow(select, 'Start it there once saved'), toggleRow(force, 'Replace a different scene of the same name')),
      h('div', { class: 'note', text: 'Each controller is backed up before anything is written to it, and the scene is read back afterwards.' }),
    ], [cancel, go]);

    go.addEventListener('click', card._busy(go, 'Saving…', async () => {
      error.hidden = true;
      const ids = [...chosen];
      const sent = JSON.stringify(scene);
      try {
        const out = await card._action('push_scene', { device_id: ids, scene_data: scene, select: select.checked, force: force.checked });
        const results = out.results || [];
        const said = results.map((r) => card._said(r, SAVED));
        const landed = results.findIndex((r) => !r.error && (r.results || []).some((x) => ['added', 'replaced', 'unchanged'].includes(x.outcome)));
        if (landed >= 0) {
          const c = card._controllers.find((x) => x.device_id === ids[landed]);
          this.saved = sent;
          this.origin = { entry_id: c ? c.entry_id : this.target, name };
        }
        const bad = results.some((r) => r.error || (r.results || []).some((x) => x.outcome === 'refused' || x.outcome === 'failed'));
        if (bad) {
          error.textContent = said.join(' ');
          error.hidden = false;
          this.refresh();
          return;
        }
        card._dialog.close();
        this._say(said.join(' '));
      } catch (err) {
        error.textContent = message(err);
        error.hidden = false;
      }
    }));
    go.disabled = chosen.size === 0;
  }

  _json() {
    this.jsonArea.value = JSON.stringify(this.scene, null, 2);
    this.jsonError.hidden = true;
    const form = this.scene.animType === 'plugin';
    this.jsonNote.textContent = form ? 'The whole scene, as a controller will get it. Apply puts it back in the form.' : 'This scene is not a motion and a palette, so the form cannot show it. Here it is whole, as a controller will get it.';
    this.form.hidden = true;
    this.jsonPane.hidden = false;
    this.jsonArea.focus();
  }

  // back to the form; a scene the form cannot show stays here, with what was typed put back as it was
  _form() {
    if (this.scene.animType !== 'plugin') {
      this.jsonArea.value = JSON.stringify(this.scene, null, 2);
      this.jsonError.hidden = true;
      return;
    }
    this.jsonPane.hidden = true;
    this.form.hidden = false;
  }

  _applyJson() {
    const fail = (text) => { this.jsonError.textContent = text; this.jsonError.hidden = false; };
    let value;
    try {
      value = JSON.parse(this.jsonArea.value);
    } catch (err) {
      return fail(`That is not JSON: ${err.message}`);
    }
    if (!value || typeof value !== 'object' || Array.isArray(value)) return fail('A scene is one object, between { and }.');
    if (typeof value.animName !== 'string') return fail('A scene needs an animName.');

    this.scene = value;
    this.chosen = 0;
    this.nameInput.value = value.animName;
    this.scene.animName = value.animName.trim();
    this._render();
    this._changed();
    if (value.animType === 'plugin') this._form();
    else this.jsonError.hidden = true;
  }

  // ---- closing -------------------------------------------------------------------------------------------------------------------

  // with changes not saved it asks first, in the editor; asked again, it closes
  _close() {
    if (this._dirty() && this.confirm.hidden) {
      this.confirm.hidden = false;
      this.confirm.querySelector('button').focus();
      return;
    }
    this.dialog.close();
  }

  _gone() {
    this.card._closeMenus();
    this.dialog.remove();
    if (this.card._editor === this) this.card._editor = null;
  }
}

// ---- the card's settings, in the dashboard editor ------------------------------------------------------------------------------------

// the same settings, whatever order they were written in
function same(a, b) {
  const plain = (v) => (Array.isArray(v) ? v.map(plain) : v && typeof v === 'object' ? Object.keys(v).sort().map((k) => [k, plain(v[k])]) : v);
  return JSON.stringify(plain(a)) === JSON.stringify(plain(b));
}

// What an editor's form sends back, as the card or row keeps it: an emptied field is left out so its default applies, a default the config
// never set stays unset, and null when nothing changed, so that opening an editor does not offer to save.
function edited(before, value, defaults) {
  const after = { ...before };
  for (const [key, v] of Object.entries(value)) {
    if (v === undefined || v === null || v === '') { delete after[key]; continue; }
    if (!(key in before) && key in defaults && same(defaults[key], v)) continue;
    after[key] = v;
  }
  return same(after, before) ? null : after;
}

const SCHEMA = [
  { name: 'name', selector: { text: {} } },
  { type: 'grid', name: '', schema: [
    { name: 'rows', selector: { number: { min: 2, max: 40, mode: 'box' } } },
    { name: 'stage_height', selector: { number: { min: 120, max: 600, step: 10, mode: 'box', unit_of_measurement: 'px' } } },
  ] },
];
const LABELS = { entity: 'Aurora light', name: 'Name', rows: 'Scenes shown before it scrolls', stage_height: 'Picture height' };
const CARD_DEFAULTS = { rows: 6, stage_height: 220 };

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
        const config = edited(this._config, e.detail.value || {}, CARD_DEFAULTS);
        if (config) this.dispatchEvent(new CustomEvent('config-changed', { detail: { config }, bubbles: true, composed: true }));
      });
      this.append(this._form);
    }
    this._form.hass = this._hass;
    this._form.data = { ...CARD_DEFAULTS, ...this._config };
    const light = lightField(this._hass);
    if (this._lightField !== light) {
      this._lightField = light;
      this._form.schema = [light, ...SCHEMA];
    }
  }
}

// ---- the row -------------------------------------------------------------------------------------------------------------------------

// A row for the entities card: the light's own panels, small and lit as the scene moves, or its icon going through the scene's colours; what
// is playing; and Home Assistant's own switch.
const ROW_TAG = 'nanoleaf-aurora-row';
const SECONDARY = ['scene', 'last-changed', 'last-updated', 'brightness', 'entity-id', 'none'];
// what is drawn at the start of the row: the panels, the icon going through the scene's colours, or Home Assistant's icon in one colour
const PICTURES = { panels: 'panels', colours: 'colours', icon: 'icon', true: 'panels', false: 'icon' };
// where on the panels the icon takes its colour: the middle, as one panel there would show it
const MIDDLE = { id: 0, u: 0.5, v: 0.5, r: 0 };

// one subscription for every row on the page, however many there are
const feed = { listeners: new Set(), controllers: [], received: false, unsubscribe: null };

// The controller a light is: the light is the Nanoleaf integration's, and the controller is this integration's, added to the same device.
function controllerOf(controllers, entity) {
  return controllers.find((c) => c.entities?.light === entity) || null;
}

// The lights a card or row can be given: the Nanoleaf integration's, on a device this integration is added to. One switched off has no
// state and is left out.
function auroraLights(hass, deviceId) {
  const all = Object.values(hass?.entities || {}).filter((e) => !deviceId || e.device_id === deviceId);
  const ours = new Set(all.filter((e) => e.platform === DOMAIN).map((e) => e.device_id));
  return all.filter((e) => e.platform === CORE && e.entity_id.startsWith('light.') && hass.states[e.entity_id] && ours.has(e.device_id)).map((e) => e.entity_id);
}

// The one colour a playing scene is shown as: its second, as the first is often a backdrop.
function sceneColour(ctl) {
  if (!ctl?.on || ctl.colorMode !== 'effect') return null;
  const palette = ctl.scenes.find((x) => x.name === ctl.running)?.palette;
  const c = palette?.length ? palette[Math.min(1, palette.length - 1)] : null;
  return c ? hsb(c.hue || 0, c.saturation || 0, 100) : null;
}

// the light picker of a card's or row's form, made again only when the lights to pick from change, so the form is not redrawn under a hand
function lightField(hass) {
  const lights = auroraLights(hass);
  const key = lights.join(' ');
  if (lightField.key !== key) {
    lightField.key = key;
    lightField.field = { name: 'entity', required: true, selector: { entity: { include_entities: lights } } };
  }
  return lightField.field;
}

function follow(hass, listener) {
  feed.listeners.add(listener);
  if (feed.received) listener(feed.controllers);
  if (!feed.unsubscribe) {
    const tell = (msg) => {
      feed.received = true;
      feed.controllers = msg.controllers || [];
      for (const l of feed.listeners) l(feed.controllers);
    };
    const sub = hass.connection.subscribeMessage(tell, { type: `${DOMAIN}/subscribe` });
    feed.unsubscribe = sub;
    sub.catch(() => { if (feed.unsubscribe === sub) feed.unsubscribe = null; });
  }

  return () => {
    feed.listeners.delete(listener);
    if (feed.listeners.size > 0 || !feed.unsubscribe) return;
    feed.unsubscribe.then((stop) => stop()).catch(() => {});
    feed.unsubscribe = null;
    feed.received = false;
  };
}

// Home Assistant's own row parts (the switch, the icon, the time) load with its first entity row; asked for here, as these may be the only rows
let partsAsked = false;
function askForParts(entity) {
  if (partsAsked || customElements.get('ha-entity-toggle')) return;
  partsAsked = true;
  window.loadCardHelpers?.().then((helpers) => helpers.createRowElement({ entity })).catch(() => {});
}

const ROW_STYLE = `
:host { display: block; --nla-row-off: color-mix(in srgb, var(--primary-text-color, #212121) 16%, transparent); }
.row { display: flex; align-items: center; min-height: 40px; }
button { font: inherit; color: inherit; background: none; border: 0; padding: 0; margin: 0; cursor: pointer; text-align: start; }
button:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; border-radius: 8px; }
.pic { flex: 0 0 40px; width: 40px; height: 40px; display: flex; align-items: center; justify-content: center; }
.pic svg { width: 40px; height: 40px; }
.pic polygon { fill: var(--nla-row-off); stroke: var(--card-background-color, var(--ha-card-background, #fff)); stroke-linejoin: round; }
.glyph { color: var(--state-icon-color); }
.info { flex: 1 1 30%; min-width: 0; padding-inline: 16px 8px; }
.info, .info > * { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.secondary { color: var(--secondary-text-color); }
ha-entity-toggle { flex: none; margin-inline-start: 8px; }
[hidden] { display: none !important; }
`;

class NanoleafAuroraRow extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._ctl = null;
    this._visible = true;
    this._frame = this._frame.bind(this);
    this._receive = this._receive.bind(this);
  }

  static getConfigElement() {
    return document.createElement(`${ROW_TAG}-editor`);
  }

  setConfig(config) {
    if (!config?.entity) throw new Error('Pick an Aurora light for the row');
    const secondary = config.secondary_info ?? 'scene';
    if (!SECONDARY.includes(secondary)) throw new Error(`secondary_info is one of ${SECONDARY.join(', ')}`);
    const picture = PICTURES[String(config.picture ?? 'panels')];
    if (!picture) throw new Error('picture is one of panels, colours, icon');

    this._config = { animate: true, ...config, picture, secondary_info: secondary };
    this._sig = {};
    this._follow();
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._root) this._build();
    this._follow();
    this._update();
  }

  connectedCallback() {
    if (!this._root) this._build();
    this._follow();
    this._observer = new IntersectionObserver((seen) => { this._visible = seen.some((e) => e.isIntersecting); });
    this._observer.observe(this);
    this._raf = requestAnimationFrame(this._frame);
  }

  disconnectedCallback() {
    if (this._stop) { this._stop(); this._stop = null; }
    if (this._observer) this._observer.disconnect();
    cancelAnimationFrame(this._raf);
  }

  // every look needs the scenes, which come from the integration: the light itself does not say what colour a playing scene is
  _follow() {
    if (!this._hass || !this.isConnected || this._stop || !this._config) return;
    this._stop = follow(this._hass, this._receive);
  }

  _receive(controllers) {
    this._ctl = controllerOf(controllers, this._config.entity);
    this._update();
  }

  _build() {
    askForParts(this._config?.entity);
    const root = this.shadowRoot;
    root.replaceChildren(h('style', { text: ROW_STYLE }));

    this._badge = document.createElement('state-badge');
    this._svg = s('svg', { 'aria-hidden': 'true', preserveAspectRatio: 'xMidYMid meet' });
    this._glyph = h('ha-icon', { class: 'glyph' });
    this._pic = h('button', { class: 'pic', type: 'button', onclick: () => this._tap() }, this._badge, this._svg, this._glyph);
    this._nameEl = h('span', { class: 'name' });
    this._text = h('span');
    this._time = document.createElement('ha-relative-time');
    this._second = h('span', { class: 'secondary' }, this._text, this._time);
    this._info = h('button', { class: 'info', type: 'button', onclick: () => this._tap() }, this._nameEl, this._second);
    this._toggle = document.createElement('ha-entity-toggle');
    this._root = h('div', { class: 'row' }, this._pic, this._info, this._toggle);
    root.append(this._root);
  }

  // a tap does what the row's tap_action says, the light's details by default, as on Home Assistant's own rows
  _tap() {
    const config = { entity: this._config.entity, tap_action: this._config.tap_action || { action: 'more-info' } };
    this.dispatchEvent(new CustomEvent('hass-action', { detail: { config, action: 'tap' }, bubbles: true, composed: true }));
  }

  _update() {
    if (!this._root || !this._config || !this._hass) return;
    const config = this._config;
    const stateObj = this._hass.states[config.entity];
    const name = config.name || stateObj?.attributes.friendly_name || config.entity;
    this._nameEl.textContent = name;
    this._pic.setAttribute('aria-label', `Open ${name}`);
    this._toggle.hidden = !stateObj;
    if (stateObj) { this._toggle.hass = this._hass; this._toggle.stateObj = stateObj; }
    this._secondary(stateObj);

    const ctl = this._ctl;
    const drawn = config.picture === 'panels' && !!ctl?.layout;
    // the icon in one colour takes the playing scene's, where the light only says the last single colour it was set to
    this._one = config.picture === 'icon' && stateObj?.state === 'on' ? sceneColour(ctl) : null;
    const coloured = (config.picture === 'colours' || !!this._one) && !!ctl && !!stateObj;
    this._badge.hidden = drawn || coloured;
    this._svg.toggleAttribute('hidden', !drawn);
    this._glyph.hidden = !coloured;
    if (!drawn && !coloured) {
      this._light = null;
      this._badge.hass = this._hass;
      this._badge.stateObj = stateObj;
      this._badge.stateColor = true;
      this._badge.overrideIcon = config.icon;
      return;
    }

    this._light = ctl.reachable && !ctl.upgrading ? lighting(ctl) : null;
    if (coloured) {
      this._glyph.icon = config.icon || stateObj.attributes.icon || 'nanoleaf-aurora:panels';
      // dimmed with brightness as Home Assistant dims a light's icon, never so far that it reads as off
      this._level = (ctl.brightness * 2.55 + 245) / 500;
      this._draw(performance.now() / 1000, true);
      return;
    }

    // turned and mirrored as the card shows this light in this browser
    const view = stored(`${CARD}-view-${config.entity}`) || { turn: Number(config.turn) || 0, flip: !!config.mirror };
    const sig = JSON.stringify([ctl.layout, ctl.orientation, view]);
    if (this._sig.layout !== sig) {
      this._sig.layout = sig;
      this._place(place(ctl, view));
    }
    // brighter than the card's picture, as a small one dimmed as far reads as off
    this._level = 0.35 + 0.65 * (ctl.brightness / 100);
    this._draw(performance.now() / 1000, true);
  }

  // under the name: what is playing and how bright by default, or what Home Assistant's own rows offer
  _secondary(stateObj) {
    const mode = this._config.secondary_info;
    this._second.hidden = mode === 'none';
    let text = '';
    let since = null;
    if (!stateObj || stateObj.state === 'unavailable') text = 'Unavailable';
    else if (mode === 'entity-id') text = stateObj.entity_id;
    else if (mode === 'last-changed') since = stateObj.last_changed;
    else if (mode === 'last-updated') since = stateObj.last_updated;
    else if (stateObj.state !== 'on') {
      text = 'Off';
      if (mode === 'scene') { text = 'Off · '; since = stateObj.last_changed; }
    } else {
      const pct = `${Math.round(((stateObj.attributes.brightness || 0) * 100) / 255)}%`;
      const effect = stateObj.attributes.effect;
      const what = effect && effect !== 'off' ? effect : stateObj.attributes.color_mode === 'color_temp' ? 'White' : 'Colour';
      text = mode === 'brightness' ? pct : `${what} · ${pct}`;
    }

    this._text.textContent = text;
    this._time.hidden = !since;
    if (since) {
      this._time.hass = this._hass;
      this._time.datetime = since;
      this._time.capitalize = !text;
    }
  }

  _place(placed) {
    this._svg.replaceChildren();
    this._tiles = [];
    if (!placed) return;

    this._svg.setAttribute('viewBox', placed.viewBox);
    for (const p of placed.panels) {
      // a wide seam in the card's own colour, so the panels still read as panels this small
      const tile = s('polygon', { points: p.path, 'stroke-width': (p.side * 0.08).toFixed(1) });
      this._svg.append(tile);
      this._tiles.push({ panel: p, tile, fill: '' });
    }
  }

  _draw(t, force) {
    const lit = this._light;
    if (!force && !lit) return;
    if (this._config.picture !== 'panels') {
      // off, the icon takes the theme's colour for a light that is off
      const colour = lit ? css((this._one || lit(t, MIDDLE)).map((v) => v * this._level)) : '';
      if (this._glyphColour !== colour) {
        this._glyphColour = colour;
        this._glyph.style.color = colour;
      }
      return;
    }

    if (!this._tiles) return;
    for (const one of this._tiles) {
      // unlit panels take their colour from the theme
      const fill = lit ? css(mix(OFF, lit(t, one.panel), this._level)) : '';
      if (one.fill === fill) continue;
      one.fill = fill;
      one.tile.style.fill = fill;
    }
  }

  _frame(now) {
    this._raf = requestAnimationFrame(this._frame);
    // as the card: thirty a second at most, nothing out of sight, and a still picture for those who ask for less motion or set animate: false
    if (document.hidden || now - (this._last || 0) < 33) return;
    this._last = now;
    if (!this._visible || !this._light || this._one || this._config.animate === false) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    this._draw(now / 1000, false);
  }
}

// ---- the row's settings, in the dashboard editor -------------------------------------------------------------------------------------

const ROW_LABELS = { entity: 'Aurora light', picture: 'Look', name: 'Name', icon: 'Icon', secondary_info: 'Under the name', animate: 'Moves with the scene', tap_action: 'Tap action' };
const ROW_HELP = { picture: "Panels: the light's panels, lit as the scene plays. Colours: its icon, going through the scene's colours. Icon: its icon in one colour.", animate: 'Off keeps it still.' };
const LOOKS = [{ value: 'panels', label: 'Panels' }, { value: 'colours', label: 'Colours' }, { value: 'icon', label: 'Icon' }];
const ROW_DEFAULTS = { picture: 'panels', secondary_info: 'scene', animate: true, tap_action: { action: 'more-info' } };
const UNDER = [
  { value: 'scene', label: 'Scene and brightness' },
  { value: 'brightness', label: 'Brightness' },
  { value: 'last-changed', label: 'Last changed' },
  { value: 'last-updated', label: 'Last updated' },
  { value: 'entity-id', label: 'Entity ID' },
  { value: 'none', label: 'Nothing' },
];

// what the form asks depends on the look: the panels show no icon, and a plain icon does not move
function rowSchema(look, light) {
  const named = [{ name: 'name', selector: { text: {} } }];
  if (look !== 'panels') named.push({ name: 'icon', selector: { icon: {} }, context: { icon_entity: 'entity' } });

  return [
    light,
    { name: 'picture', selector: { select: { mode: 'dropdown', options: LOOKS } } },
    { type: 'grid', name: '', schema: named },
    { name: 'secondary_info', selector: { select: { mode: 'dropdown', options: UNDER } } },
    ...(look === 'icon' ? [] : [{ name: 'animate', selector: { boolean: {} } }]),
    { name: 'tap_action', selector: { ui_action: { default_action: 'more-info' } } },
  ];
}

class NanoleafAuroraRowEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._config) return;
    if (!this._form) {
      this._form = document.createElement('ha-form');
      this._form.computeLabel = (field) => ROW_LABELS[field.name] || field.name;
      this._form.computeHelper = (field) => ROW_HELP[field.name];
      this._form.addEventListener('value-changed', (e) => {
        const value = { ...e.detail.value };
        // a look written as true or false stays so while it is still the look picked
        if ('picture' in this._config && PICTURES[String(this._config.picture)] === value.picture) value.picture = this._config.picture;
        const config = edited(this._config, value, ROW_DEFAULTS);
        if (config) this.dispatchEvent(new CustomEvent('config-changed', { detail: { config }, bubbles: true, composed: true }));
      });
      this.append(this._form);
    }

    // a row written before there were three looks says true or false
    const look = PICTURES[String(this._config.picture ?? 'panels')] || 'panels';
    this._form.hass = this._hass;
    this._form.data = { ...ROW_DEFAULTS, ...this._config, picture: look };
    const light = lightField(this._hass);
    if (this._look !== look || this._lightField !== light) {
      this._look = look;
      this._lightField = light;
      this._form.schema = rowSchema(look, light);
    }
  }
}

// ---- the page ------------------------------------------------------------------------------------------------------------------------

// A page of its own with every controller's card, so the panels and the scene editor are there with no dashboard to set up.
const PAGE_TAG = 'nanoleaf-aurora-panel';
const PAGE_STYLE = `
:host { display: block; min-height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color); }
header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 4px; box-sizing: border-box; height: var(--header-height, 56px); padding: 0 12px; background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); border-bottom: var(--app-header-border-bottom, none); }
header button { flex: none; width: 44px; height: 44px; border: 0; border-radius: 22px; background: none; color: inherit; display: flex; align-items: center; justify-content: center; cursor: pointer; }
header button[hidden] { display: none; }
header h1 { margin: 0 8px; font-size: 20px; font-weight: 400; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
main { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 480px)); justify-content: center; align-items: start; gap: 16px; padding: 16px; }
main > * { scroll-margin-top: calc(var(--header-height, 56px) + 16px); }
p { grid-column: 1 / -1; margin: 32px 0; text-align: center; color: var(--secondary-text-color); }
`;

class NanoleafAuroraPage extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._cards = new Map();
    this._narrow = false;
  }

  set hass(hass) {
    this._hass = hass;
    for (const card of this._cards.values()) card.hass = hass;
    this._subscribe();
    this._showMenu();
  }

  set narrow(narrow) {
    this._narrow = !!narrow;
    this._showMenu();
  }

  set route(route) {
    this._route = route;
  }

  // the panel's settings from Home Assistant: nothing in them is used
  set panel(_panel) {}

  connectedCallback() {
    if (!this._main) this._build();
    this._subscribe();
  }

  disconnectedCallback() {
    if (this._unsubscribe) { this._unsubscribe.then((stop) => stop()).catch(() => {}); this._unsubscribe = null; }
  }

  _build() {
    this._menu = h('button', { type: 'button', 'aria-label': 'Open the sidebar', onclick: () => this.dispatchEvent(new CustomEvent('hass-toggle-menu', { bubbles: true, composed: true })) }, icon('M4 6 H20 M4 12 H20 M4 18 H20', 24));
    this._main = h('main', {});
    this.shadowRoot.append(h('style', { text: PAGE_STYLE }), h('header', {}, this._menu, h('h1', { text: 'Nanoleaf Aurora' })), this._main);
    this._showMenu();
  }

  // as Home Assistant's own pages: the button is only there when the sidebar is not
  _showMenu() {
    if (this._menu) this._menu.hidden = !(this._narrow || this._hass?.dockedSidebar === 'always_hidden');
  }

  _subscribe() {
    if (!this._hass || !this.isConnected || this._unsubscribe) return;
    this._unsubscribe = this._hass.connection.subscribeMessage((msg) => this._receive(msg.controllers || []), { type: `${DOMAIN}/subscribe` });
    this._unsubscribe.catch((err) => this._say(`The page cannot reach the integration: ${err?.message ? err.message : err}`));
  }

  _say(text) {
    this._cards.clear();
    this._main.replaceChildren(h('p', { text }));
  }

  _receive(controllers) {
    const lights = controllers.filter((c) => c.entities?.light);
    if (!lights.length) {
      this._say('No controller is set up. Add one under Settings, Devices & services.');
      return;
    }

    // a card is kept while its controller is there, so a scene being edited is not lost when another controller changes
    const same = lights.length === this._cards.size && lights.every((c) => this._cards.get(c.entry_id)?._config.entity === c.entities.light);
    if (same) return;

    const cards = new Map();
    for (const c of lights) {
      let card = this._cards.get(c.entry_id);
      if (card?._config.entity !== c.entities.light) {
        card = document.createElement(CARD);
        card.setConfig({ entity: c.entities.light, rows: 8 });
        card.hass = this._hass;
      }
      cards.set(c.entry_id, card);
    }
    const first = !this._cards.size;
    this._cards = cards;
    this._main.replaceChildren(...cards.values());

    // a link to the page can name a controller after the page's own address
    const wanted = first && cards.get((this._route?.path || '').replace(/^\//, ''));
    if (wanted) requestAnimationFrame(() => wanted.scrollIntoView({ block: 'start' }));
  }
}

// ---- the controller's device page -----------------------------------------------------------------------------------------------------

// Home Assistant's page for a device has no place for an integration's card, so the card puts itself there for a controller of ours: at the
// top of the page's last column. It reaches into a page that is not ours, so anything it does not expect leaves the page as it was.
const DEVICE_PAGE = 'ha-config-device-page';

function placeOnDevicePage(page) {
  const hass = page.hass;
  const light = hass && page.deviceId && auroraLights(hass, page.deviceId)[0];
  let card = page._nanoleafAuroraCard;

  if (!light) {
    if (card) card.remove();
    page._nanoleafAuroraCard = null;
    return;
  }

  // the page is kept and shown again for another device
  if (card && card._config.entity !== light) {
    card.remove();
    card = null;
  }

  if (!card) {
    card = document.createElement(CARD);
    card.setConfig({ entity: light, rows: 4 });
    card.style.display = 'block';
    page._nanoleafAuroraCard = card;
  }
  card.hass = hass;

  // the columns are drawn again when the window changes width, which takes the card with them
  const columns = page.shadowRoot.querySelectorAll('.container > .column');
  const column = columns[columns.length - 1];
  if (column && card.parentNode !== column) column.prepend(card);
}

function followDevicePage() {
  const proto = customElements.get(DEVICE_PAGE).prototype;
  if (proto._nanoleafAurora) return;
  proto._nanoleafAurora = true;

  const updated = proto.updated;
  proto.updated = function (changed) {
    if (updated) updated.call(this, changed);
    try {
      placeOnDevicePage(this);
    } catch {
      // not the page this was written for: it is left as Home Assistant drew it
    }
  };
}

if (!customElements.get(CARD)) {
  customElements.whenDefined(DEVICE_PAGE).then(followDevicePage);
  customElements.define(CARD, NanoleafAuroraCard);
  customElements.define(PAGE_TAG, NanoleafAuroraPage);
  customElements.define(`${CARD}-editor`, NanoleafAuroraCardEditor);
  customElements.define(ROW_TAG, NanoleafAuroraRow);
  customElements.define(`${ROW_TAG}-editor`, NanoleafAuroraRowEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: CARD, name: 'Nanoleaf Aurora', description: 'The panels lit as the scene moves, with the controller\'s scenes to start, edit, copy, rename and delete.', preview: true, documentationURL: 'https://github.com/katbyte/nanoleaf-aurora-taproot-ha' });
}
