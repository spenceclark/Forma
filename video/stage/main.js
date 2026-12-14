// The demo video, scene by scene. window.stage.renderAt(t) draws the frame for time t (seconds);
// video/render.mjs steps through it at 30 fps and screenshots each frame.
//
// Scene times live in timeline.js.
import { at, camAt, clamp, ease, el, enter, Footage, FORMA_MARK, hasTake, lerp, loadTake, makeWin, playhead, prog, rise, settle } from "./core.js";
import { BUILD_IN, diagramSVG } from "./diagram.js";
import { BUILD_RUN, DURATION, SCENES } from "./timeline.js";

const stage = document.getElementById("stage");
const data = await (await fetch("/var/video/data.json")).json();
for (const name of new Set(Object.values(data.takes))) await loadTake(name);
const TAKE = data.takes;
await Promise.all([
  document.fonts.load('700 40px "Bricolage Grotesque Variable"'),
  document.fonts.load('500 20px "Inter Variable"'),
]);

stage.append(el("div", { class: "bg" }));

const scenes = [];
/** Register a scene. `build(root)` returns the function that draws it at scene-local time. */
function scene(name, build) {
  const [a, b] = SCENES[name];
  const root = el("div", { class: "scene", "data-scene": name });
  stage.append(root);
  let render;
  try {
    render = build(root);
  } catch (e) {
    root.append(el("div", { class: "center", style: { font: "600 40px var(--body)", color: "#ff7a86" } }, `scene "${name}" is not ready: ${e.message}`));
    render = () => undefined;
  }
  scenes.push({ name, a, b, root, render });
}

/** A footage scene: a titled window, segments of a take, and an optional moving camera. */
function footageScene(name, title, segments, cam, extra) {
  scene(name, (root) => {
    const win = makeWin(root, title);
    const segs = segments();
    const keys = cam ?? [{ t: 0, cx: 960, cy: 540, z: 1 }];
    const more = extra ? extra(root, win) : null;
    return (t) => {
      const head = playhead(segs, t);
      win.footage.show(head.take, head.t);
      win.setCam(camAt(typeof keys === "function" ? keys(t) : keys, t));
      more?.(t, head);
    };
  });
}

// ------------------------------------------------------------------ cold open
scene("open", (root) => {
  const glimpse = el("div", { class: "abs", style: { inset: "0", overflow: "hidden" } });
  const footage = new Footage(glimpse);
  const shot = footage.img;
  Object.assign(shot.style, { position: "absolute", left: "0", top: "0", width: "1920px", height: "1080px", transformOrigin: "50% 45%" });
  const scrim = el("div", { class: "abs", style: { inset: "0", background: "linear-gradient(180deg, rgba(9,8,17,0.78), rgba(9,8,17,0.88))" } });
  glimpse.append(scrim);
  const grad = (text) => `<span class='grad' style='display:inline'>${text}</span>`;
  const lines = ["What if we stopped", "building business applications", grad("one screen at a time?")].map((html) => el("span", { html }));
  const question = el("div", { class: "center" }, el("div", { class: "question" }, lines));
  // Once the question has been read, the Forma title takes over with the line that says what is
  // different here.
  const mark = el("div", { class: "wordmark", style: { fontSize: "116px", gap: "26px" }, html: `${FORMA_MARK(116, "open")}<span>Forma</span>` });
  const title = el("div", { class: "abs", style: { left: "0", right: "0", top: "356px", display: "flex", justifyContent: "center" } }, mark);
  const hookLines = ["Generate an application.", grad("Then switch off the AI.")].map((html) => el("span", { html }));
  const hook = el("div", { class: "center", style: { transform: "translateY(96px)" } }, el("div", { class: "question" }, hookLines));
  const titleBg = el("div", { class: "bg" });
  root.append(glimpse, question, titleBg, title, hook);
  const take = TAKE[data.open.take];
  const from = at(take, data.open.mark, data.open.plus);
  return (t) => {
    // A finished app, live, behind the question.
    footage.show(take, from + t);
    const back = ease.inOut(prog(t, 0.4, 0.85));
    shot.style.transform = `scale(${lerp(1.0, 1.1, t / 4)})`;
    shot.style.filter = `blur(${back * 9}px)`;
    scrim.style.opacity = String(back);
    lines.forEach((line, i) => rise(line, enter(t, 0.45 + i * 0.2, 0.4), 30));
    const leave = ease.inOut(prog(t, 3.4, 3.72));
    question.style.opacity = String(1 - leave);
    question.style.transform = `translateY(${leave * -24}px)`;
    const swap = ease.inOut(prog(t, 3.68, 4.05));
    titleBg.style.opacity = String(swap);
    title.style.opacity = String(swap);
    title.style.transform = `translateY(${(1 - swap) * -18}px)`;
    hookLines.forEach((line, i) => rise(line, enter(t, 3.9 + i * 0.22, 0.4), 30));
  };
});

// ------------------------------------------------------------------ three blocks
scene("blocks", (root) => {
  const nvidia = data.logos?.nvidia ? `<img src="${data.logos.nvidia}" alt="" style="height:84px">` : "";
  const ao = el("div", { class: "block" }, el("div", { class: "logo", html: nvidia }), el("div", { class: "name" }, "Auto Ontology"), el("div", { class: "role" }, "NVIDIA · open source"));
  const openui = el("div", { class: "block" }, el("div", { class: "name", style: { fontSize: "76px" } }, "OpenUI"), el("div", { class: "role" }, "open source"));
  const forma = el("div", { class: "block forma" }, el("div", { class: "logo", html: FORMA_MARK(88, "blk") }), el("div", { class: "name" }, "Forma"), el("div", { class: "role" }, "the experiment"));
  root.append(el("div", { class: "blocks" }, ao, openui, forma));
  return (t) => {
    rise(ao, enter(t, 0.1, 0.5), 40);
    rise(openui, enter(t, 0.4, 0.5), 40);
    const p = enter(t, 2.0, 0.55, ease.outBack);
    forma.style.opacity = String(clamp(prog(t, 2.0, 2.3)));
    forma.style.transform = `translateY(${(1 - p) * 40}px) scale(${lerp(0.94, 1, p)})`;
  };
});

// ------------------------------------------------------------------ Auto Ontology
footageScene(
  "ao",
  "NVIDIA Auto Ontology",
  // Starts just before the graph draws itself in, so the shot does not open on an empty canvas.
  () => [{ a: 0, b: 4, take: TAKE.ao, from: at(TAKE.ao, "graph-canvas", 0.9) }],
  [
    { t: 0, cx: 1010, cy: 580, z: 1.0 },
    { t: 4, cx: 1010, cy: 580, z: 1.09 },
  ],
);

// ------------------------------------------------------------------ OpenUI
scene("openui", (root) => {
  const label = el("div", { class: "label", style: { left: "150px", top: "70px" } }, "OpenUI");
  const sub = el("div", { class: "sublabel", style: { left: "152px", top: "140px" } }, "A model writes the interface. A renderer draws it.");
  const code = el("div", { class: "code", style: { left: "150px", top: "210px", width: "760px", height: "640px" } });
  const lines = data.openui.lines.map((html) => el("span", { class: "ln", html: html || "&nbsp;" }));
  code.append(...lines);
  const tiles = data.openui.tiles.map((tile) => {
    const node = el("div", { class: "tile", style: { left: `${tile.x}px`, top: `${tile.y}px`, width: `${tile.w}px`, height: tile.h ? `${tile.h}px` : "" } }, el("img", { src: tile.src, alt: "" }));
    root.append(node);
    return node;
  });
  root.append(label, sub, code);
  return (t) => {
    rise(label, enter(t, 0.05, 0.4), 20);
    rise(sub, enter(t, 0.2, 0.4), 20);
    rise(code, enter(t, 0.25, 0.5), 30);
    lines.forEach((line, i) => (line.style.opacity = String(prog(t, 0.45 + i * 0.07, 0.6 + i * 0.07))));
    tiles.forEach((tile, i) => {
      const p = enter(t, 1.15 + i * 0.42, 0.55, ease.outBack);
      tile.style.opacity = String(prog(t, 1.15 + i * 0.42, 1.4 + i * 0.42));
      tile.style.transform = `translateY(${(1 - p) * 46}px) scale(${lerp(0.95, 1, p)})`;
    });
  };
});

// ------------------------------------------------------------------ Forma joins the two
scene("diagram", (root) => {
  const box = el("div", { class: "abs", style: { left: "360px", top: "34px", width: "1200px" } });
  root.append(box);
  return (t) => {
    box.innerHTML = diagramSVG({ t: t - 0.1, flow: Math.max(0, t - BUILD_IN), width: 1200 });
  };
});

// ------------------------------------------------------------------ a real database
footageScene("database", "NVIDIA Auto Ontology", () => [
  { a: 0, b: 2.1, take: TAKE.ao, from: at(TAKE.ao, "data-invoices", -1.65) },
  { a: 2.1, b: 4, take: TAKE.ao, from: at(TAKE.ao, "graph-picked", 0.2) },
]);

// ------------------------------------------------------------------ business definitions
footageScene(
  "definitions",
  "NVIDIA Auto Ontology",
  () => [
    { a: 0, b: 1.7, take: TAKE.ao, from: at(TAKE.ao, "term-scrolled", -1.35) },
    { a: 1.7, b: 4, take: TAKE.ao, from: at(TAKE.ao, "attr-open", 0.35) },
  ],
  // The attribute page is framed on its main panel: the side column (x < 510 in the frame) shows
  // the AO account name. It closes in until the panel fills the window, which is as near as it
  // can go with the Certified badge and the whole description still in shot.
  (t) =>
    t < 1.7
      ? [{ t: 0, cx: 960, cy: 540, z: 1 }]
      : [
          { t: 1.7, cx: 1215, cy: 470, z: 1.42 },
          { t: 2.9, cx: 1218, cy: 464, z: 1.48 },
          { t: 4, cx: 1218, cy: 464, z: 1.48 },
        ],
);

// ------------------------------------------------------------------ the hero app (see hero.js)
if (hasTake(TAKE.hero)) {
  const { heroScenes } = await import("./hero.js");
  heroScenes({ scene, footageScene, data, TAKE });
}

// ------------------------------------------------------------------ closing card
scene("closing", (root) => {
  const name = el("div", { class: "name" }, "FORMA");
  const title = el("div", { class: "title grad" }, "The Application Nobody Built");
  const tag = el("div", { class: "tag" }, "AI at build time. Conventional software at runtime.");
  const url = el("div", { class: "url" }, "spencerclark.dev");
  const house = el("div", { class: "house" }, "Root & Reason");
  root.append(el("div", { class: "center closing", style: { paddingBottom: "40px" } }, name, title, tag, url), house);
  root.classList.add("closing");
  return (t) => {
    rise(name, enter(t, 0.05, 0.45), 24);
    rise(title, enter(t, 0.22, 0.45), 24);
    rise(tag, enter(t, 0.42, 0.45), 24);
    rise(url, enter(t, 0.66, 0.45), 24);
    house.style.opacity = String(prog(t, 0.9, 1.3));
  };
});

// ------------------------------------------------------------------ captions
const b = (s) => `<b>${s}</b>`;
// One per scene, from just after the cut to the next one. A function is given scene-local time.
const CAPTIONS = [
  { scene: "blocks", lead: 0.2, html: (t) => `Two open-source projects.<span style="opacity:${prog(t, 2.0, 2.3)}"> ${b("One experiment.")}</span>` },
  { scene: "ao", html: `${b("Auto Ontology")} — understanding business data.` },
  { scene: "openui", html: `${b("OpenUI")} — generating interactive applications.` },
  { scene: "diagram", html: `${b("Forma")} — generating reusable queries<br>and connecting them to the UI.` },
  { scene: "database", html: `A real database. ${b("70,000+ invoices.")}` },
  { scene: "definitions", html: `${b("Business definitions")}, not just table names.` },
  { scene: "describe", html: "Describe the application you need." },
  {
    scene: "generate",
    lead: 0.1,
    html: (t) => {
      // Lit in step with the build on screen: its first query is being prepared a quarter of the
      // way in, and the interface is written in the last seventh.
      const parts = ["Discovering data.", "Preparing queries.", "Generating the interface."];
      const now = t < BUILD_RUN * 0.25 ? 0 : t < BUILD_RUN * 0.865 ? 1 : 2;
      return `<span style="font-size:46px">${parts.map((p, i) => `<span class="${i === now ? "" : "dim"}" style="opacity:${i <= now ? 1 : 0.5}">${p}</span>`).join(" ")}</span>`;
    },
  },
  { scene: "finished", html: b("No hand-written application-specific SQL or UI.") },
  { scene: "interact", html: "Live data. Interactive controls." },
  { scene: "save", html: "Save it. Run it whenever you need it." },
  { scene: "off", html: b("Now switch off the AI."), big: true },
  { scene: "still", html: `${b("Still working.")} Zero model calls.` },
].map((c) => ({ ...c, start: SCENES[c.scene][0], a: SCENES[c.scene][0] + (c.lead ?? 0.12), b: SCENES[c.scene][1] }));
const captionText = el("div");
const caption = el("div", { id: "caption" }, captionText);
stage.append(caption);

function drawCaption(t) {
  const c = CAPTIONS.find((x) => t >= x.a && t < x.b);
  if (!c) {
    caption.style.opacity = "0";
    return;
  }
  captionText.innerHTML = typeof c.html === "function" ? c.html(t - c.start) : c.html;
  caption.style.fontSize = c.big ? "72px" : "";
  const p = ease.out(prog(t, c.a, c.a + 0.32)) * (1 - prog(t, c.b - 0.16, c.b - 0.02));
  caption.style.opacity = String(p);
  caption.style.transform = `translateY(${(1 - ease.out(prog(t, c.a, c.a + 0.32))) * 16}px)`;
}

window.stage = {
  duration: DURATION,
  scenes: scenes.map(({ name, a, b: end }) => ({ name, a, b: end })),
  async renderAt(t) {
    for (const s of scenes) {
      const on = t >= s.a && t < s.b;
      s.root.style.display = on ? "block" : "none";
      if (on) s.render(t - s.a);
    }
    drawCaption(t);
    await settle();
  },
};
document.body.dataset.ready = "1";
