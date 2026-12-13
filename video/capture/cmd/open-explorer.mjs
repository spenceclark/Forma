// Library -> open the customer explorer card.
export default async ({ page, clickOn, glide, sleep, mark }) => {
  await page.waitForSelector('[data-testid="app-list"] .forma-card');
  const hasCreate = await page.locator('[data-testid="new-app"]').count();
  await glide(980, 500, 600);
  await sleep(1500);
  mark("library");
  const card = page.locator(".forma-card", { hasText: /Explorer/ }).first();
  await clickOn(card.getByRole("button", { name: "Open" }), { ms: 800 });
  mark("open-click");
  await page.waitForURL(/[?&]app=/);
  await page.waitForSelector("table");
  mark("app-open");
  await glide(900, 380, 600);
  await sleep(2200);
  return { hasCreate, appId: await page.locator('[data-testid="app-id"]').innerText() };
};
