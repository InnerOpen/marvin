import { entryTypeListRoute } from "@/lib/api/entryTypeList";

/** An entry type's picture presets. The server checks each step, and that every preset a template names is still there. */
export const PUT = entryTypeListRoute("presets", "picturePresetsJson", "picture presets");
