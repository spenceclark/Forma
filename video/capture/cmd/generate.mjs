// Click Generate, keep the progress card in view, and wait for the preview (or a failure).
export default async ({ page, clickOn, glide, smoothScroll, sleep, mark, dump, shot }) => {
  await clickOn(page.locator('[data-testid="generate"]'), { ms: 700 });
  mark("generate");
  const progress = page.locator('[data-testid="progress"]');
  await progress.waitFor({ timeout: 30_000 });
  await sleep(700);
  const box = await progress.boundingBox();
  const wanted = Math.max(0, Math.round(box.y + box.height - 720 + 40));
  if (wanted > 0) await smoothScroll(wanted, 800);
  await glide(1120, 300, 700);
  const outcome = await Promise.race([
    page.waitForSelector('[data-testid="preview"]', { timeout: 9.5 * 60_000 }).then(() => "preview"),
    page.waitForSelector('[data-testid="failure"]', { timeout: 9.5 * 60_000 }).then(() => "failure"),
    page.waitForSelector('[data-testid="clarify"]', { timeout: 9.5 * 60_000 }).then(() => "clarify"),
  ]);
  mark(outcome);
  if (outcome !== "preview") {
    await sleep(800);
    await shot(`outcome-${outcome}`);
    const text = await page.locator(`[data-testid="${outcome}"]`).innerText();
    return { outcome, text };
  }
  await page.waitForFunction(() => document.querySelector('[data-testid="save"]')?.disabled === false, null, { timeout: 90_000 });
  mark("ready");
  await sleep(1500);
  await shot("preview-as-arrived");
  const steps = await progress.innerText();
  return { outcome, steps, scrollY: await page.evaluate(() => window.scrollY), preview: await page.locator('[data-testid="preview"]').boundingBox() };
};
