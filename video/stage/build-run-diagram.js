// A still for the article: what happens at build time (with models) and at run time (without),
// drawn in the same style as the architecture graphic (diagram.js). Written by
// video/export-build-run-diagram.mjs.
const HEAD = "'Bricolage Grotesque Variable','Bricolage Grotesque','Inter Variable',Inter,system-ui,sans-serif";
const BODY = "'Inter Variable',Inter,system-ui,sans-serif";

const THEMES = {
  light: {
    ink: "#15141f", muted: "#5d5a72", fill: "#ffffff", panel: "rgba(255,255,255,0.55)", stroke: "#d6d3e6",
    edge: "#8d89a6", dot: "#4b3fd6", tagFill: "#ffbe3d", tagInk: "#231a00", offInk: "#c9283a",
    hue: { forma: "oklch(0.5 0.2 277)", ao: "#5e9400", openui: "oklch(0.5 0.13 240)", saved: "oklch(0.55 0.19 320)", db: "oklch(0.5 0.12 200)" },
  },
  dark: {
    ink: "#f5f4fb", muted: "#aaa7c0", fill: "rgba(255,255,255,0.055)", panel: "rgba(255,255,255,0.025)", stroke: "rgba(255,255,255,0.2)",
    edge: "rgba(255,255,255,0.42)", dot: "#ffffff", tagFill: "#ffbe3d", tagInk: "#231a00", offInk: "#ff7a86",
    hue: { forma: "oklch(0.7 0.19 295)", ao: "#76b900", openui: "oklch(0.8 0.1 240)", saved: "oklch(0.76 0.16 320)", db: "oklch(0.78 0.13 200)" },
  },
};

const STEPS = [
  { title: "Plan the questions", sub: "from the request", who: "Claude", hue: "forma" },
  { title: "Ask the ontology for SQL", sub: "three times each; the majority wins", who: "Auto Ontology", hue: "ao" },
  { title: "Make the queries reusable", sub: "parameterised, then checked by code", who: "Claude + code", hue: "forma" },
  { title: "Write the interface", sub: "an OpenUI program over the queries", who: "Claude · OpenUI", hue: "openui" },
];

export const WIDTH = 960;
export const HEIGHT = 1190;

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");

export function buildRunSVG({ theme = "light", width = WIDTH } = {}) {
  const c = THEMES[theme];
  let s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${WIDTH} ${HEIGHT}" width="${width}" height="${(width * HEIGHT) / WIDTH}" font-family="${BODY}">`;

  const edge = (x1, y1, x2, y2, { both = false, dot = true } = {}) => {
    const a = Math.atan2(y2 - y1, x2 - x1);
    const head = (x, y, ang) =>
      `<path d="M0 0 L-15 -7 L-15 7 Z" transform="translate(${x} ${y}) rotate(${(ang * 180) / Math.PI})" fill="${c.edge}"/>`;
    let e = `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c.edge}" stroke-width="3" stroke-linecap="round"/>`;
    e += head(x2, y2, a);
    if (both) e += head(x1, y1, a + Math.PI);
    if (dot) e += `<circle cx="${(x1 + x2) / 2}" cy="${(y1 + y2) / 2}" r="6" fill="${c.dot}"/>`;
    return e;
  };
  const tag = (cx, y, text, off = false) => {
    const w = 22 + text.length * 13;
    return `<rect x="${cx - w / 2}" y="${y}" width="${w}" height="30" rx="15" fill="${off ? c.fill : c.tagFill}" stroke="${off ? c.offInk : "none"}" stroke-width="2"/>` +
      `<text x="${cx}" y="${y + 21}" text-anchor="middle" font-weight="800" font-size="16" letter-spacing="1.2" fill="${off ? c.offInk : c.tagInk}">${text}</text>`;
  };
  const panel = (y, h, label, tagText, off) => {
    let p = `<rect x="30" y="${y}" width="${WIDTH - 60}" height="${h}" rx="30" fill="${c.panel}" stroke="${c.stroke}" stroke-width="2" stroke-dasharray="8 9"/>`;
    p += `<text x="72" y="${y + 52}" font-family="${HEAD}" font-weight="700" font-size="28" letter-spacing="1.5" fill="${c.muted}">${label}</text>`;
    const labelW = label.length * 19;
    p += tag(72 + labelW + 24 + (22 + tagText.length * 13) / 2, y + 29, tagText, off);
    return p;
  };
  const box = (cx, cy, w, h, hue, title, sub, size = 36) => {
    let b = `<rect x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" rx="22" fill="${c.fill}" stroke="${c.hue[hue]}" stroke-width="2.5"/>`;
    if (sub) {
      b += `<text x="${cx}" y="${cy - 6}" text-anchor="middle" font-family="${HEAD}" font-weight="700" font-size="${size}" letter-spacing="-0.6" fill="${c.ink}">${esc(title)}</text>`;
      b += `<text x="${cx}" y="${cy + 30}" text-anchor="middle" font-weight="500" font-size="24" fill="${c.muted}">${esc(sub)}</text>`;
    } else {
      b += `<text x="${cx}" y="${cy + 12}" text-anchor="middle" font-family="${HEAD}" font-weight="700" font-size="${size}" letter-spacing="-0.5" fill="${c.ink}">${esc(title)}</text>`;
    }
    return b;
  };

  // The request.
  const cx = WIDTH / 2;
  s += `<rect x="${cx - 330}" y="16" width="660" height="72" rx="36" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.5"/>`;
  s += `<text x="${cx}" y="62" text-anchor="middle" font-family="${HEAD}" font-weight="600" font-size="30" letter-spacing="-0.5" font-style="italic" fill="${c.ink}">“Build me a sales dashboard…”</text>`;
  s += edge(cx, 92, cx, 150, { dot: false });

  // Build time: four steps, each naming who does it.
  const top = 154;
  s += panel(top, 530, "BUILD TIME", "LLM", false);
  const rowW = 840, rowH = 86, x0 = cx - rowW / 2;
  STEPS.forEach((st, i) => {
    const y = top + 92 + i * 108;
    s += `<rect x="${x0}" y="${y}" width="${rowW}" height="${rowH}" rx="20" fill="${c.fill}" stroke="${c.stroke}" stroke-width="1.5"/>`;
    s += `<circle cx="${x0 + 46}" cy="${y + rowH / 2}" r="20" fill="${c.hue[st.hue]}"/>`;
    s += `<text x="${x0 + 46}" y="${y + rowH / 2 + 8}" text-anchor="middle" font-weight="800" font-size="22" fill="#fff">${i + 1}</text>`;
    s += `<text x="${x0 + 86}" y="${y + 38}" font-family="${HEAD}" font-weight="700" font-size="30" letter-spacing="-0.4" fill="${c.ink}">${esc(st.title)}</text>`;
    s += `<text x="${x0 + 86}" y="${y + 69}" font-weight="500" font-size="22" fill="${c.muted}">${esc(st.sub)}</text>`;
    const chipW = 34 + st.who.length * 12.5;
    const chipX = x0 + rowW - 26 - chipW;
    s += `<rect x="${chipX}" y="${y + rowH / 2 - 21}" width="${chipW}" height="42" rx="21" fill="${c.fill}" stroke="${c.hue[st.hue]}" stroke-width="2.5"/>`;
    s += `<text x="${chipX + chipW / 2}" y="${y + rowH / 2 + 8}" text-anchor="middle" font-weight="700" font-size="21" fill="${c.hue[st.hue]}">${esc(st.who)}</text>`;
    if (i < STEPS.length - 1) s += edge(x0 + 46, y + rowH + 2, x0 + 46, y + 106, { dot: false });
  });
  const bottom = top + 530;

  // The saved app.
  s += edge(cx, bottom + 4, cx, bottom + 66);
  const savedY = bottom + 128;
  s += box(cx, savedY, 600, 116, "saved", "Saved application", "~30 lines of interface + 3 query definitions");

  // Run time: no model anywhere.
  s += edge(cx, savedY + 62, cx, savedY + 124);
  const rt = savedY + 128;
  s += panel(rt, 236, "RUN TIME", "NO AI", true);
  const rowY = rt + 150;
  s += box(270, rowY, 400, 104, "forma", "Renderer + query service", null, 30);
  s += box(740, rowY, 290, 104, "db", "Live database", null, 30);
  s += edge(474, rowY, 591, rowY, { both: true });
  return s + "</svg>";
}
