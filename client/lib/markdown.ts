import { defaultSchema } from "rehype-sanitize";

// What product descriptions may contain once rendered: GitHub's safe subset,
// plus GFM task-list checkboxes (the default schema strips <input>, which
// turns "- [x] item" into just "item"). Shared by the shop page and the admin
// editor's preview, so staff see exactly what customers will.
export const markdownSanitizeSchema = {
  ...defaultSchema,
  tagNames: [...(defaultSchema.tagNames ?? []), "input"],
  attributes: {
    ...defaultSchema.attributes,
    input: ["type", "checked", "disabled"],
  },
};
