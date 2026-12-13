// Library -> + New app.
export default async ({ page, clickOn, sleep, mark }) => {
  await sleep(1200);
  await clickOn(page.locator('[data-testid="new-app"]'), { ms: 800 });
  await page.waitForSelector('[data-testid="request"]');
  mark("create-open");
  await sleep(900);
  return "create screen open";
};
