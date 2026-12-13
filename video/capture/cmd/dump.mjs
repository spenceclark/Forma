// What is on the page right now, for scripting the next step.
export default async ({ dump, shot }) => {
  await shot("dump");
  return dump();
};
