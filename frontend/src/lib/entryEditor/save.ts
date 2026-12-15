// The entry editor's Save, on the server: read the posted form, send it to the API, and say where to go next, or why not.

import { getEntry, updateEntry } from "../api/entries";
import { listEntryTypes } from "../api/entryTypes";
import { resolveTagIds } from "../api/tagChips";
import { ENTRIES_PATH, returnPathOf } from "../entryBack";
import { parseAttachments } from "../entryForm";
import { type SaveError, describeSaveError } from "../saveError";
import { fieldTypeMap, readDataJson, withStoredData } from "../schemaFields";

export async function saveEntryForm(request: Request, id: string, authToken: string, locals: App.Locals, url: URL) {
let saveError: SaveError | null = null;
let submitted: Record<string, any> | null = null;
let submittedMetadataText: string | null = null;
  try {
    const formData = await request.formData();

    // Parse the structured attachments (their metadata boxes are checked below, once the form can re-render).
    const collections = parseAttachments(formData, "collection_attachments", "collection_id");
    const assets = parseAttachments(formData, "asset_attachments", "asset_id", { positioned: true });
    const resources = parseAttachments(formData, "resource_attachments", "resource_id", { positioned: true });

    // Parse dataJson from schema fields (dataJson.fieldKey format). FormData is all strings, so
    // coerce each value to its declared schema type — a `number` field like "order" must be sent
    // as a real number or the content validator rejects it and the value silently never saves.
    const entryTypeId = formData.get("entry_type_id") as string | null;
    let fieldTypes: Record<string, string> = {};
    if (entryTypeId) {
      try {
        const type = (await listEntryTypes(authToken, locals)).find((t) => t.id === entryTypeId);
        fieldTypes = fieldTypeMap(type?.schemaJson);
      } catch (e) {
        console.error("[Entry] Could not load schema for field coercion:", e);
      }
    }
    let dataJson = readDataJson(formData, fieldTypes);
    // No schema fields: the form holds only the content box, so what else the entry stores is read back and kept.
    if (Object.keys(fieldTypes).length === 0) dataJson = withStoredData((await getEntry(id, authToken)).dataJson as Record<string, unknown> | null, dataJson);

    const updateData: Record<string, any> = {
      entry_type_id: formData.get("entry_type_id") as string,
      title: formData.get("title") as string,
      slug: (formData.get("slug") as string) || null,
      summary: (formData.get("summary") as string) || null,
      description: (formData.get("description") as string) || null,
      data_json: Object.keys(dataJson).length > 0 ? dataJson : null,
      status: formData.get("status") as string,
      collection_attachments: collections.rows,
      asset_attachments: assets.rows,
      resource_attachments: resources.rows,
    };
    // Schedule fields come from hidden inputs the page script fills with UTC ISO strings (the
    // datetime-local pickers carry no zone). Sent whenever present, so clearing one clears it.
    // published_at is never sent: the API stamps it on first publish and clears it on unpublish,
    // and sending it — even as null — would override that.
    for (const key of ["publish_at", "expire_at"]) {
      if (formData.has(key)) updateData[key] = (formData.get(key) as string) || null;
    }
    submitted = updateData;

    // Metadata JSON that doesn't parse stops the save (it used to be sent as null, wiping the
    // entry's metadata); the textarea keeps what was typed.
    const metadataJsonStr = formData.get("metadata_json") as string | null;
    let metadataJson = null;
    if (metadataJsonStr?.trim()) {
      try {
        metadataJson = JSON.parse(metadataJsonStr);
      } catch (error) {
        submittedMetadataText = metadataJsonStr;
        throw new Error(`Metadata (JSON) isn't valid JSON: ${error instanceof Error ? error.message : error}`);
      }
    }
    updateData.metadata_json = metadataJson;

    const attachmentError = collections.error ?? assets.error ?? resources.error;
    if (attachmentError) throw new Error(attachmentError);

    // The tag chips' value (components/TagChips.astro). The field is always posted, so no chips clears the entry's tags.
    const tagsPayload = formData.get("tags_payload") as string | null;
    if (tagsPayload !== null) updateData.tag_ids = await resolveTagIds(tagsPayload, authToken);

    await updateEntry(id, updateData, authToken);
    // Back where the editor was opened from (`?return=`, which the form posts to), else where Back points (a hidden field).
    const redirectTo = returnPathOf(url.searchParams.get("return")) ?? returnPathOf(formData.get("_back") as string | null) ?? ENTRIES_PATH;
    return { redirectTo, saveError, submitted, submittedMetadataText };
  } catch (e) {
    console.error("[Entry] Failed to update entry:", e);
    saveError = describeSaveError(e);
  }

  return { redirectTo: null, saveError, submitted, submittedMetadataText };
}
