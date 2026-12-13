// Small helpers for drawing the stage at a given time: easing, DOM, recorded footage and the
// framed "window" it plays in.
export const FPS = 30;
export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a, b, p) => a + (b - a) * p;
/** 0 before a, 1 after b, linear between. */
export const prog = (t, a, b) => clamp((t - a) / (b - a));
export const ease = {
  linear: (p) => p,
  out: (p) => 1 - Math.pow(1 - p, 3),
  in: (p) => p * p * p,
  inOut: (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2),
  outBack: (p) => 1 + 2.2 * Math.pow(p - 1, 3) + 1.2 * Math.pow(p - 1, 2),
};
/** An eased 0..1 entrance starting at `at` and lasting `dur`. */
export const enter = (t, at, dur = 0.45, fn = ease.out) => fn(prog(t, at, at + dur));

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "style") Object.assign(node.style, v);
    else if (k === "html") node.innerHTML = v;
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null) node.append(c);
  return node;
}
/** Fade and rise: the standard entrance for text and cards. */
export function rise(node, p, dy = 26) {
  node.style.opacity = String(p);
  node.style.transform = `translateY(${(1 - p) * dy}px)`;
}

// ---------------------------------------------------------------- footage
const takes = {};
const pending = [];

export async function loadTake(name) {
  const res = await fetch(`/var/video/takes/${name}/manifest.json`);
  if (!res.ok) throw new Error(`take ${name}: ${res.status}`);
  takes[name] = await res.json();
  return takes[name];
}
export const hasTake = (name) => name in takes;

/** Wall-clock time of an event in a take: the last one with that label, or the nth. */
export function at(take, label, plus = 0, nth = -1) {
  const found = takes[take].events.filter((e) => e.label === label);
  const e = nth < 0 ? found.at(nth) : found[nth];
  if (!e) throw new Error(`take ${take} has no event ${label}`);
  return e.t + plus;
}

function frameAt(take, t) {
  const frames = takes[take].frames;
  let lo = 0;
  let hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (frames[mid].t <= t) lo = mid;
    else hi = mid - 1;
  }
  return frames[lo];
}

export class Footage {
  constructor(parent) {
    this.img = el("img", { alt: "" });
    this.url = "";
    parent.append(this.img);
  }
  /** Show the frame that was on screen at wall-clock time t of the take. */
  show(take, t) {
    const url = `/var/video/takes/${take}/frames/${frameAt(take, t).file}`;
    if (url === this.url) return;
    this.url = url;
    this.img.src = url;
    pending.push(this.img.decode().catch(() => undefined));
  }
}
export async function settle() {
  while (pending.length) await pending.pop();
}

/**
 * Map scene time onto footage time. Each segment plays [from, to] of the take across [a, b]
 * of the scene; with no `to` it plays in real time, and with `hold` it freezes on `from`.
 */
export function playhead(segments, t) {
  let seg = segments[0];
  for (const s of segments) if (t >= s.a) seg = s;
  const local = clamp(t, seg.a, seg.b) - seg.a;
  if (seg.hold) return { take: seg.take, t: seg.from };
  const span = seg.to === undefined ? seg.b - seg.a : seg.to - seg.from;
  return { take: seg.take, t: seg.from + (local / (seg.b - seg.a)) * span };
}

/** Interpolate camera keyframes [{ t, cx, cy, z }] with ease-in-out between neighbours. */
export function camAt(keys, t) {
  if (t <= keys[0].t) return keys[0];
  for (let i = 1; i < keys.length; i++) {
    if (t <= keys[i].t) {
      const a = keys[i - 1];
      const b = keys[i];
      const p = ease.inOut(prog(t, a.t, b.t));
      return { cx: lerp(a.cx, b.cx, p), cy: lerp(a.cy, b.cy, p), z: lerp(a.z, b.z, p) };
    }
  }
  return keys.at(-1);
}

export const VIEW = { w: 1472, h: 828 };

/** The framed window recorded footage plays in. The camera is a centre and zoom in frame pixels. */
export function makeWin(parent, title) {
  const titleEl = el("span", { class: "title" }, title);
  const view = el("div", { class: "view" });
  const root = el("div", { class: "win" }, el("div", { class: "bar" }, el("i"), el("i"), el("i"), titleEl), view);
  parent.append(root);
  const footage = new Footage(view);
  const setCam = ({ cx = 960, cy = 540, z = 1 } = {}) => {
    const s = (VIEW.w / 1920) * z;
    const tx = clamp(VIEW.w / 2 - cx * s, VIEW.w - 1920 * s, 0);
    const ty = clamp(VIEW.h / 2 - cy * s, VIEW.h - 1080 * s, 0);
    footage.img.style.transform = `translate(${tx}px, ${ty}px) scale(${s})`;
  };
  setCam();
  return { root, view, footage, setCam, setTitle: (s) => (titleEl.textContent = s) };
}

export const FORMA_MARK = (size, id = "m") => `
<svg width="${size}" height="${size}" viewBox="0 0 32 32" aria-hidden="true">
  <defs><linearGradient id="fm-${id}" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="oklch(0.55 0.22 277)"/><stop offset="1" stop-color="oklch(0.68 0.17 320)"/>
  </linearGradient></defs>
  <rect width="32" height="32" rx="9" fill="url(#fm-${id})"/>
  <rect x="8" y="8" width="16" height="4" rx="2" fill="#fff"/>
  <rect x="8" y="14" width="11" height="4" rx="2" fill="#fff" opacity="0.85"/>
  <rect x="8" y="20" width="6" height="4" rx="2" fill="#fff" opacity="0.7"/>
</svg>`;
