// Stills for Part 1 of the article, in the architecture graphic's style (diagram.js):
// the headline numbers, and what was on and off during the runtime test.
// Written by video/export-article-stills.mjs.
const HEAD = "'Bricolage Grotesque Variable','Bricolage Grotesque','Inter Variable',Inter,system-ui,sans-serif";
const BODY = "'Inter Variable',Inter,system-ui,sans-serif";

const THEMES = {
  light: {
    ink: "#15141f", muted: "#5d5a72", fill: "#ffffff", stroke: "#d6d3e6", offInk: "#c9283a", onInk: "#3f7a00",
    hue: { forma: "oklch(0.5 0.2 277)", ao: "#5e9400", openui: "oklch(0.5 0.13 240)", saved: "oklch(0.55 0.19 320)", db: "oklch(0.5 0.12 200)" },
  },
  dark: {
    ink: "#f5f4fb", muted: "#aaa7c0", fill: "rgba(255,255,255,0.055)", stroke: "rgba(255,255,255,0.2)", offInk: "#ff7a86", onInk: "#9bdc3c",
    hue: { forma: "oklch(0.7 0.19 295)", ao: "#76b900", openui: "oklch(0.8 0.1 240)", saved: "oklch(0.76 0.16 320)", db: "oklch(0.78 0.13 200)" },
  },
};

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
const open = (w, h) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" font-family="${BODY}">`;

// The four numbers worth remembering, each with the qualifier it needs.
const STATS = [
  { value: "3–7 min", label: ["per successful build,", "mostly waiting on the ontology"], hue: "forma" },
  { value: "$0.23–0.25", label: ["Claude cost per", "successful build"], hue: "saved" },
  { value: "169 ms", label: ["median click to screen updated,", "within a page"], hue: "openui" },
  { value: "0", label: ["AI calls while using the", "saved apps, in the tested sessions"], hue: "db" },
];

export const STATS_SIZE = { width: 960, height: 444 };

export function statsSVG({ theme = "light" } = {}) {
  const c = THEMES[theme];
  const { width, height } = STATS_SIZE;
  const gap = 24, w = (width - gap) / 2, h = (height - gap) / 2;
  let s = open(width, height);
  STATS.forEach((st, i) => {
    const x = (i % 2) * (w + gap), y = Math.floor(i / 2) * (h + gap);
    s += `<rect x="${x + 1.25}" y="${y + 1.25}" width="${w - 2.5}" height="${h - 2.5}" rx="22" fill="${c.fill}" stroke="${c.stroke}" stroke-width="2.5"/>`;
    s += `<rect x="${x + 36}" y="${y + 34}" width="44" height="7" rx="3.5" fill="${c.hue[st.hue]}"/>`;
    s += `<text x="${x + 36}" y="${y + 114}" font-family="${HEAD}" font-weight="700" font-size="66" letter-spacing="-1.6" fill="${c.ink}">${esc(st.value)}</text>`;
    st.label.forEach((line, j) => {
      s += `<text x="${x + 36}" y="${y + 154 + j * 29}" font-weight="500" font-size="22" fill="${c.muted}">${esc(line)}</text>`;
    });
  });
  return s + "</svg>";
}

// What the runtime test switched off, and what it left running. Labels follow the test:
// the builder was never loaded, not "switched off".
const SERVICES = [
  { name: "Auto Ontology", how: "service stopped", on: false, hue: "ao" },
  { name: "Model APIs", how: "credentials removed, outbound connections blocked", on: false, hue: "forma" },
  { name: "Forma builder", how: "not loaded: the runtime refuses to start if it is", on: false, hue: "forma" },
  { name: "Renderer + query service", how: "the generic runtime, opening saved apps", on: true, hue: "openui" },
  { name: "Live database", how: "PostgreSQL, Wide World Importers", on: true, hue: "db" },
];

export const STATUS_SIZE = { width: 960, height: 5 * 96 + 4 * 14 + 4 };

export function statusSVG({ theme = "light" } = {}) {
  const c = THEMES[theme];
  const { width, height } = STATUS_SIZE;
  const rowH = 96;
  let s = open(width, height);
  SERVICES.forEach((sv, i) => {
    const y = 2 + i * (rowH + 14);
    const dim = !sv.on;
    s += `<rect x="2" y="${y}" width="${width - 4}" height="${rowH}" rx="22" fill="${c.fill}" stroke="${dim ? c.stroke : c.hue[sv.hue]}" stroke-width="${dim ? 2 : 2.5}"${dim ? ' stroke-dasharray="8 9"' : ""}/>`;
    s += `<text x="34" y="${y + 43}" font-family="${HEAD}" font-weight="700" font-size="30" letter-spacing="-0.4" fill="${dim ? c.muted : c.ink}">${esc(sv.name)}</text>`;
    s += `<text x="34" y="${y + 74}" font-weight="500" font-size="21" fill="${c.muted}">${esc(sv.how)}</text>`;
    const tag = sv.on ? "ON" : "OFF", tw = 92, tx = width - 30 - tw, ty = y + rowH / 2 - 19;
    const ink = sv.on ? c.onInk : c.offInk;
    s += `<rect x="${tx}" y="${ty}" width="${tw}" height="38" rx="19" fill="${c.fill}" stroke="${ink}" stroke-width="2.5"/>`;
    s += `<text x="${tx + tw / 2}" y="${ty + 26}" text-anchor="middle" font-weight="800" font-size="18" letter-spacing="1.4" fill="${ink}">${tag}</text>`;
  });
  return s + "</svg>";
}
