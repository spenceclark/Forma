// The architecture graphic, as an SVG string for one moment in time. The video animates it
// (build-in, then the build-time half switching off); video/export-diagram.mjs writes stills
// of the same drawing for the article.
//
//   t     seconds since the build-in started (Infinity: fully drawn)
//   off   0..1: how far the build-time half (request, builder, ontology, UI generation) has gone
//   flow  seconds, for the dots travelling along the live edges
//   theme "dark" | "light"
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const out = (p) => 1 - Math.pow(1 - p, 3);
const lerp = (a, b, p) => a + (b - a) * p;

const HEAD = "'Bricolage Grotesque Variable','Bricolage Grotesque','Inter Variable',Inter,system-ui,sans-serif";
const BODY = "'Inter Variable',Inter,system-ui,sans-serif";

export const NODES = {
  request: { x: 600, y: 52, w: 540, h: 72, title: "Natural-language request", pill: true, at: 0, build: true },
  forma: { x: 600, y: 206, w: 420, h: 112, title: "Forma builder", sub: "Reusable queries, wired to the UI", tag: "LLM", at: 0.4, build: true, hue: "forma" },
  ao: { x: 282, y: 400, w: 410, h: 112, title: "Auto Ontology", sub: "Understand data", tag: "LLM", at: 0.95, build: true, hue: "ao" },
  openui: { x: 918, y: 400, w: 410, h: 112, title: "OpenUI", sub: "Generate UI", at: 1.1, build: true, hue: "openui" },
  saved: { x: 600, y: 596, w: 500, h: 116, title: "Saved application", sub: "Queries + Interface", at: 1.7, hue: "saved" },
  db: { x: 600, y: 786, w: 380, h: 92, title: "Live database", at: 2.15, hue: "db" },
};
const EDGES = [
  { from: [600, 88], to: [600, 148], at: 0.2, build: true },
  { from: [500, 262], to: [330, 342], at: 0.72, build: true },
  { from: [700, 262], to: [870, 342], at: 0.82, build: true },
  { from: [330, 458], to: [488, 536], at: 1.4, build: true },
  { from: [870, 458], to: [712, 536], at: 1.5, build: true },
  { from: [600, 656], to: [600, 738], at: 1.98, both: true },
];
export const BUILD_IN = 2.7;

const THEMES = {
  dark: {
    ink: "#f5f4fb", muted: "#aaa7c0", fill: "rgba(255,255,255,0.055)", stroke: "rgba(255,255,255,0.2)",
    edge: "rgba(255,255,255,0.42)", dot: "#ffffff", tagFill: "#ffbe3d", tagInk: "#231a00", offInk: "#ff7a86",
    hue: { forma: "oklch(0.7 0.19 295)", ao: "#76b900", openui: "oklch(0.8 0.1 240)", saved: "oklch(0.76 0.16 320)", db: "oklch(0.78 0.13 200)" },
  },
  light: {
    ink: "#15141f", muted: "#5d5a72", fill: "#ffffff", stroke: "#d6d3e6",
    edge: "#8d89a6", dot: "#4b3fd6", tagFill: "#ffbe3d", tagInk: "#231a00", offInk: "#c9283a",
    hue: { forma: "oklch(0.5 0.2 277)", ao: "#5e9400", openui: "oklch(0.5 0.13 240)", saved: "oklch(0.55 0.19 320)", db: "oklch(0.5 0.12 200)" },
  },
};

export function diagramSVG({ t = Infinity, off = 0, flow = 0, theme = "dark", width = 1200 } = {}) {
  const c = THEMES[theme];
  const gone = (n) => (n.build ? off : 0);
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 840" width="${width}" height="${(width * 840) / 1200}" font-family="${BODY}">`;

  for (const e of EDGES) {
    const p = out(clamp((t - e.at) / 0.4));
    if (p <= 0) continue;
    const [x1, y1] = e.from;
    const [x2, y2] = e.to;
    const len = Math.hypot(x2 - x1, y2 - y1);
    const fade = lerp(1, 0.1, gone(e));
    const dash = gone(e) > 0.5 ? 'stroke-dasharray="6 10"' : `stroke-dasharray="${len}" stroke-dashoffset="${len * (1 - p)}"`;
    s += `<g opacity="${fade}"><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c.edge}" stroke-width="3" stroke-linecap="round" ${dash}/>`;
    if (p > 0.92) {
      const a = Math.atan2(y2 - y1, x2 - x1);
      const head = (x, y, ang) =>
        `<path d="M0 0 L-15 -7 L-15 7 Z" transform="translate(${x} ${y}) rotate(${(ang * 180) / Math.PI})" fill="${c.edge}"/>`;
      s += head(x2, y2, a);
      if (e.both) s += head(x1, y1, a + Math.PI);
    }
    // Dots run along edges that are still live.
    if (p >= 1 && gone(e) < 0.2) {
      const dots = e.both ? [0, 0.5] : [0];
      for (const phase of dots) {
        let q = (flow / 1.5 + phase) % 1;
        if (e.both && phase) q = 1 - q;
        const edgeFade = Math.sin(Math.PI * clamp(q)) ** 0.6;
        s += `<circle cx="${lerp(x1, x2, q)}" cy="${lerp(y1, y2, q)}" r="6" fill="${c.dot}" opacity="${edgeFade * (1 - gone(e) * 5)}"/>`;
      }
    }
    s += "</g>";
  }

  for (const [id, n] of Object.entries(NODES)) {
    const p = out(clamp((t - n.at) / 0.45));
    if (p <= 0) continue;
    const g = gone(n);
    const x = n.x - n.w / 2;
    const y = n.y - n.h / 2 + (1 - p) * 18;
    const hue = n.hue ? c.hue[n.hue] : c.stroke;
    const stroke = g > 0.5 ? c.stroke : hue;
    s += `<g opacity="${p * lerp(1, 0.2, g)}">`;
    s += `<rect x="${x}" y="${y}" width="${n.w}" height="${n.h}" rx="${n.pill ? n.h / 2 : 22}" fill="${c.fill}" stroke="${stroke}" stroke-width="${n.hue ? 2.5 : 1.5}"${g > 0.5 ? ' stroke-dasharray="7 9"' : ""}/>`;
    const cy = y + n.h / 2;
    if (n.sub) {
      s += `<text x="${n.x}" y="${cy - 8}" text-anchor="middle" font-family="${HEAD}" font-weight="700" font-size="36" letter-spacing="-0.6" fill="${c.ink}">${n.title}</text>`;
      s += `<text x="${n.x}" y="${cy + 28}" text-anchor="middle" font-weight="500" font-size="22" fill="${c.muted}">${n.sub}</text>`;
    } else {
      s += `<text x="${n.x}" y="${cy + (n.pill ? 10 : 12)}" text-anchor="middle" font-family="${HEAD}" font-weight="${n.pill ? 600 : 700}" font-size="${n.pill ? 30 : 36}" letter-spacing="-0.5" ${n.pill ? 'font-style="italic"' : ""} fill="${c.ink}">${n.pill ? `“${n.title}”` : n.title}</text>`;
    }
    if (id === "forma") {
      // The Forma mark, pinned to the node's corner.
      s += `<g transform="translate(${x - 18} ${y - 18}) scale(1.5)"><rect width="32" height="32" rx="9" fill="${c.hue.forma}"/><rect x="8" y="8" width="16" height="4" rx="2" fill="#fff"/><rect x="8" y="14" width="11" height="4" rx="2" fill="#fff" opacity="0.85"/><rect x="8" y="20" width="6" height="4" rx="2" fill="#fff" opacity="0.7"/></g>`;
    }
    s += "</g>";
    if (n.tag) {
      // The tag says where a model runs; once switched off it reads OFF and stays legible.
      const tx = x + n.w - 46;
      const ty = y - 15;
      const isOff = g > 0.5;
      s += `<g opacity="${p}"><rect x="${tx - 40}" y="${ty}" width="80" height="30" rx="15" fill="${isOff ? "none" : c.tagFill}" stroke="${isOff ? c.offInk : "none"}" stroke-width="2"/>`;
      s += `<text x="${tx}" y="${ty + 21}" text-anchor="middle" font-weight="800" font-size="16" letter-spacing="1.2" fill="${isOff ? c.offInk : c.tagInk}">${isOff ? "OFF" : n.tag}</text></g>`;
    }
    if (id === "saved" && off > 0.6) {
      const q = out(clamp((off - 0.6) / 0.4));
      s += `<text x="${n.x + 34}" y="${n.y + 106}" font-weight="600" font-size="28" fill="${c.muted}" opacity="${q}">no model in the loop</text>`;
    }
  }
  return s + "</svg>";
}
