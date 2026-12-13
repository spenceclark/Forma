// Save the previewed draft, land on the running app, then go back to the Library.
export default async ({ page, clickOn, smoothScroll, glide, sleep, mark, shot }) => {
  const save = page.locator('[data-testid="save"]');
  const y = await page.evaluate(() => window.scrollY);
  const box = await save.boundingBox();
  if (box.y < 70 || box.y > 660) await smoothScroll(Math.round(box.y - 110), 900);
  await sleep(300);
  await clickOn(save, { ms: 800 });
  mark("save-click");
  await page.waitForURL(/[?&]app=/, { timeout: 30_000 });
  await page.waitForSelector('[data-testid="app-id"]');
  mark("app-open");
  const appId = await page.locator('[data-testid="app-id"]').innerText();
  await sleep(2600);
  await shot("saved-app");
  await clickOn(page.locator("a.forma-eyebrow"), { ms: 800 });
  await page.waitForSelector('[data-testid="app-list"] .forma-card');
  mark("library");
  await glide(900, 520, 700);
  await sleep(2600);
  await shot("library-after");
  return { appId, scrolledFrom: y };
};
