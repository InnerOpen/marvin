/**
 * The TagChips component's saved value.
 *
 * The chip UI writes a JSON array of {name, id?} into a hidden input; on save the page passes that text to
 * `resolveTagIds` to turn it into the tag_ids array the entity update expects. A chip with an id is an existing
 * tag; a bare name is create-on-type, resolved via find-or-create (POST /tags). De-duplicates, keeping order.
 */

import { createSdkClient } from "../sdk";

interface TagChip {
  name: string;
  id?: string;
}

/** The hidden input's text as a de-duplicated tag_ids array; empty or unreadable text is no tags. */
export async function resolveTagIds(payload: string | null | undefined, authToken?: string): Promise<string[]> {
  let chips: TagChip[] = [];
  try {
    chips = JSON.parse(payload || "[]");
  } catch {
    chips = [];
  }
  const sdk = createSdkClient(authToken);
  const ids: string[] = [];
  const seen = new Set<string>();
  for (const chip of chips) {
    let id = chip.id;
    if (!id && chip.name?.trim()) {
      const tag = await sdk.tags.create({ name: chip.name.trim() });
      id = tag.id;
    }
    if (id && !seen.has(id)) {
      seen.add(id);
      ids.push(id);
    }
  }
  return ids;
}
