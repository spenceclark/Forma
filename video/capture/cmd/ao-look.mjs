// Where are we in Auto Ontology, and what navigation is there?
export default async ({ page, sleep, shot }) => {
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await sleep(1500);
  await shot("look");
  const links = await page.evaluate(() =>
    [...document.querySelectorAll("a[href], nav button, aside button, header button")].map((a) => ({
      text: (a.innerText || a.getAttribute("aria-label") || a.getAttribute("title") || "").trim().replace(/\s+/g, " ").slice(0, 50),
      href: a.getAttribute("href"),
    })).filter((l) => l.text || l.href),
  );
  return { url: page.url(), title: await page.title(), links };
};
