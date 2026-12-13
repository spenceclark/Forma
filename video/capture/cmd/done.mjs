export const done = true;
export default async ({ sleep }) => {
  await sleep(500);
  return "take finished";
};
