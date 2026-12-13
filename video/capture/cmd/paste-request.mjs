// Click into the request box and paste the request (read from request.txt in the take folder).
import { readFileSync } from "node:fs";
import { join } from "node:path";
export default async ({ page, clickOn, sleep, mark, dir }) => {
  const request = readFileSync(join(dir, "request.txt"), "utf-8").trim();
  const box = page.locator('[data-testid="request"]');
  await clickOn(box, { ms: 700, dx: 0.3, dy: 0.3 });
  await sleep(500);
  await box.fill(request);
  mark("pasted");
  await sleep(600);
  return `pasted ${request.length} characters`;
};
