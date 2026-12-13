// Bring the freshly generated preview into view.
export default async ({ page, smoothScroll, glide, sleep, mark, shot, dump }) => {
  const head = page.locator('[data-testid="preview"] .forma-preview-head');
  const box = await head.boundingBox();
  await glide(640, 420, 500);
  await smoothScroll(Math.round(box.y - 76), 1300);
  mark("preview-in-view");
  await sleep(1800);
  await shot("preview-top");
  return dump('[data-testid="preview"] input, [data-testid="preview"] button, [data-testid="preview"] [role], [data-testid="preview"] th, [data-testid="preview"] tr, [data-testid="preview"] h2, [data-testid="preview"] h3, [data-testid="preview"] label');
};
