// The hero scenes: the customer explorer being described, generated, used, saved, and then used
// again with the AI switched off. Footage times come from the events the capture scripts logged
// (video/capture/cmd/*.mjs); interaction footage always plays at its recorded speed.
import { at, clamp, ease, el, enter, lerp, prog, rise } from "./core.js";
import { diagramSVG } from "./diagram.js";
import { BUILD_RUN, SCENES } from "./timeline.js";

const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function heroScenes({ scene, footageScene, data, TAKE }) {
  const H = TAKE.hero;
  const O = TAKE.offline;
  const h = (label, plus = 0) => at(H, label, plus);
  const o = (label, plus = 0) => at(O, label, plus);

  // ---------------------------------------------------------------- describe the app
  // The request is on screen within half a second and stays to the end of the scene; the camera
  // closes in until the text box fills the window, which is as large as its long lines can go.
  const CLOSE_UP = { cx: 790, cy: 505, z: 1.4 };
  footageScene(
    "describe",
    "Forma",
    // Paste, the pointer leaves the text, hold on the request, then Generate.
    () => [
      { a: 0, b: 0.8, take: H, from: h("pasted", -0.45) },
      { a: 0.8, b: 1.3, take: H, from: h("generate", -1.0) },
      { a: 1.3, b: 5.25, take: H, from: h("generate", -0.5), hold: true },
      { a: 5.25, b: 6, take: H, from: h("generate", -0.5) },
    ],
    [
      { t: 0, cx: 960, cy: 540, z: 1 },
      { t: 0.7, cx: 960, cy: 540, z: 1 },
      { t: 1.6, ...CLOSE_UP },
      { t: 6, ...CLOSE_UP },
    ],
  );

  // ---------------------------------------------------------------- generation, accelerated
  const buildFrom = h("generate");
  const buildTo = h("ready");
  const elapsed = buildTo - buildFrom;
  const RUN = BUILD_RUN;
  const buildLength = SCENES.generate[1] - SCENES.generate[0];
  footageScene(
    "generate",
    "Forma",
    // Picks up where the last scene's real-time click left off, so no frame steps back.
    () => [
      { a: 0, b: RUN, take: H, from: buildFrom + 0.25, to: buildTo },
      { a: RUN, b: buildLength, take: H, from: buildTo + 0.3, hold: true },
    ],
    // Carries on from the close-up the last scene ended on.
    [
      { t: 0, ...CLOSE_UP },
      { t: 1.0, cx: 800, cy: 620, z: 1.14 },
      { t: buildLength, cx: 800, cy: 620, z: 1.14 },
    ],
    (root, win) => {
      const clock = el("b");
      const chip = el("div", { class: "chip", style: { right: "22px", bottom: "20px" } }, el("span", { class: "dot" }), clock, el("small", {}, `elapsed · shown ${Math.round(elapsed / RUN)}× faster`));
      win.view.append(chip);
      return (t) => {
        clock.textContent = mmss(clamp(t / RUN) * elapsed);
        chip.querySelector(".dot").style.background = t >= RUN ? "#35d07f" : "#ffbe3d";
      };
    },
  );

  // ---------------------------------------------------------------- the finished app
  footageScene("finished", "Forma", () => [
    { a: 0, b: 0.3, take: H, from: buildTo + 0.3, hold: true },
    { a: 0.3, b: 2.1, take: H, from: h("preview-in-view", -1.5) },
    { a: 2.1, b: 2.6, take: H, from: h("preview-in-view", 0.4), hold: true },
    { a: 2.6, b: 4, take: H, from: h("cmd:004-peek.mjs", -0.05) },
  ]);

  // ---------------------------------------------------------------- live data, interactive controls
  // Change the date range (the list re-ranks), pick another customer (totals and chart follow),
  // then down to that customer's invoices. The first cut is on the click that opens the date
  // picker; choosing the year and month is skipped, so it is next seen on July 2015.
  footageScene("interact", "Forma", () => [
    { a: 0, b: 0.9, take: H, from: h("date-open", -0.85) },
    { a: 0.9, b: 2.9, take: H, from: h("date-picked", -0.7) },
    { a: 2.9, b: 4.4, take: H, from: h("customer-2", -0.75) },
    { a: 4.4, b: 6, take: H, from: h("invoices-in-view", -1.1) },
  ]);

  // ---------------------------------------------------------------- save, back to the library
  footageScene("save", "Forma", () => [
    { a: 0, b: 1.5, take: H, from: h("save-click", -0.6) },
    { a: 1.5, b: 4, take: H, from: h("library", -0.55) },
  ]);

  // ---------------------------------------------------------------- switch off the AI
  scene("off", (root) => {
    const pre = el("pre");
    const term = el("div", { class: "term", style: { left: "96px", top: "170px", width: "930px", height: "500px" } }, el("div", { class: "bar" }, el("i"), el("i"), el("i")), pre);
    const box = el("div", { class: "abs", style: { left: "1060px", top: "146px", width: "790px" } });
    root.append(term, box);
    // Each line: when it appears, and (for commands) how long it takes to type.
    const lines = data.terminal;
    return (t) => {
      rise(term, enter(t, 0.0, 0.35), 24);
      let html = "";
      for (const line of lines) {
        if (t < line.at) break;
        if (line.cmd) {
          const shown = Math.ceil(line.cmd.length * clamp((t - line.at) / line.type));
          html += `<span class="ps">${line.where} $</span> <span class="cmd">${line.cmd.slice(0, shown)}</span>${shown < line.cmd.length ? "▍" : ""}\n`;
        } else {
          html += `<span class="${line.cls ?? ""}">${line.text}</span>\n`;
        }
      }
      pre.innerHTML = html;
      rise(box, enter(t, 0.1, 0.4), 24);
      box.innerHTML = diagramSVG({ off: ease.inOut(prog(t, 0.9, 2.3)), flow: t, width: 790 });
    };
  });

  // ---------------------------------------------------------------- still working
  footageScene(
    "still",
    "Forma · runtime only",
    // The same clicks as before, against the runtime-only server. This is the proof of the claim,
    // so the date picker gets the most room: it opens, a date is picked, the list re-ranks.
    () => [
      { a: 0, b: 1.6, take: O, from: o("open-click", -0.95) },
      { a: 1.6, b: 2.5, take: O, from: o("date-open", -0.85) },
      { a: 2.5, b: 5.1, take: O, from: o("date-picked", -0.8) },
      { a: 5.1, b: 6.5, take: O, from: o("customer-2", -0.65) },
      { a: 6.5, b: 8, take: O, from: o("invoices-in-view", -1.1) },
    ],
    null,
    (root, win) => {
      const chip = el("div", { class: "chip", style: { right: "20px", top: "9px" } }, el("span", { class: "dot off" }), "AI off", el("small", {}, "Auto Ontology stopped · model access blocked"));
      win.view.append(chip);
      return (t) => {
        chip.style.opacity = String(enter(t, 0.15, 0.3));
        chip.style.transform = `translateY(${lerp(-10, 0, enter(t, 0.15, 0.3))}px)`;
      };
    },
  );
}
