// ── Attachments (@/lib/marvin/attachments): 📎, paste or drop files. Each is uploaded as an asset and rides
// every agent run of the conversation until removed or cleared. Uploading takes AUTHOR, so the controls
// appear once the caller's role is known to allow it (read when the panel first opens).

import { getContentAccess } from "../api/workspaces";
import { escapeHtml as esc } from "../html";
import { iconSvg } from "../icons";
import { createSdkClient } from "../sdk";
import { assetName, assetSlug } from "../share";
import {
  ATTACH_ACCEPT,
  ATTACHMENTS_KEY,
  attachmentIcon,
  forgetAttachments,
  loadAttachments,
  MAX_ATTACHMENTS,
  roomFor,
  saveAttachments,
  withAttachment,
  withoutAttachment,
} from "./attachments";
import { getActiveAgent } from "./capabilities";
import { scoped } from "./pending";

export interface AttachmentParts {
  panel: HTMLElement;
  input: HTMLTextAreaElement;
  chips: HTMLElement;
  attachBtn: HTMLButtonElement;
  fileInput: HTMLInputElement;
  /** Puts a line in the conversation (`persist` false: not kept with the transcript). */
  addMsg: (who: "user" | "marvin", html: string, persist?: boolean) => unknown;
}

/** Mount once the storage scope is set: the key the files are kept under is the workspace's. */
export function mountAttachments({ panel, input, chips, attachBtn, fileInput, addMsg }: AttachmentParts) {
  const ATTACH_KEY = scoped(ATTACHMENTS_KEY);
  fileInput.accept = ATTACH_ACCEPT;
  let canAttach = false;
  let uploadAccessRead = false;
  let uploading = 0;
  const attached = () => loadAttachments(sessionStorage, ATTACH_KEY, getActiveAgent());

  function renderAttachments() {
    const list = attached();
    const rows = list.map((a) =>
      `<span class="mv-file" title="${esc(a.name)}">${iconSvg(attachmentIcon(a.mimeType))} <span class="mv-file-name">${esc(a.name)}</span>` +
      `<button type="button" class="mv-file-x" data-remove="${esc(a.id)}" aria-label="Remove ${esc(a.name)}">×</button></span>`);
    if (uploading) rows.push(`<span class="mv-file uploading">Uploading ${uploading === 1 ? 'a file' : `${uploading} files`}…</span>`);
    chips.innerHTML = rows.join('');
    chips.toggleAttribute('hidden', rows.length === 0);
    attachBtn.disabled = !navigator.onLine || roomFor(list) - uploading <= 0;
  }

  async function checkUploadAccess() {
    if (uploadAccessRead) return;
    uploadAccessRead = true;
    canAttach = (await getContentAccess()).canAuthor;
    attachBtn.hidden = !canAttach;
  }

  async function attachFiles(files: File[]) {
    if (!canAttach || !files.length) return;
    if (!navigator.onLine) { addMsg('marvin', esc("You're offline. Attach it when you're back."), false); return; }
    const agent = getActiveAgent();
    const room = roomFor(attached()) - uploading;
    if (files.length > room) addMsg('marvin', esc(`${MAX_ATTACHMENTS} files at most per conversation. Remove one to attach another.`), false);
    const batch = files.slice(0, Math.max(0, room));
    uploading += batch.length;
    renderAttachments();
    await Promise.all(batch.map(async (file) => {
      try {
        const suffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
        const asset: any = await createSdkClient().assets.upload(file, {
          slug: `ask-${assetSlug(file.name, suffix)}`,
          name: assetName(file.name),
          metadata: { attachedVia: 'bubble' },
        });
        const item = { id: String(asset.id), name: file.name || asset.name, mimeType: asset.mimeType || file.type || '' };
        saveAttachments(sessionStorage, ATTACH_KEY, agent, withAttachment(loadAttachments(sessionStorage, ATTACH_KEY, agent), item));
      } catch (err: any) {
        const denied = err?.statusCode === 403 || /\b403\b|forbidden|role or higher/i.test(String(err?.message));
        addMsg('marvin', esc(denied ? "You can't upload files in this workspace. That takes the Author role or higher."
          : `Couldn't attach ${file.name}: ${err?.message || 'the upload failed'}`), false);
      } finally {
        uploading -= 1;
        renderAttachments();
      }
    }));
  }

  chips.addEventListener('click', (e) => {
    const id = (e.target as HTMLElement).closest<HTMLElement>('[data-remove]')?.dataset.remove;
    if (!id) return;
    saveAttachments(sessionStorage, ATTACH_KEY, getActiveAgent(), withoutAttachment(attached(), id));
    renderAttachments();
  });
  attachBtn.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => {
    void attachFiles([...(fileInput.files ?? [])]);
    fileInput.value = '';
  });
  input.addEventListener('paste', (e) => {
    const files = [...(e.clipboardData?.files ?? [])];
    if (!canAttach || !files.length) return; // plain text pastes as usual
    e.preventDefault();
    void attachFiles(files);
  });
  const carriesFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files');
  panel.addEventListener('dragover', (e) => {
    if (!canAttach || !carriesFiles(e)) return;
    e.preventDefault();
    panel.classList.add('dropping');
  });
  panel.addEventListener('dragleave', (e) => {
    if (!panel.contains(e.relatedTarget as Node | null)) panel.classList.remove('dropping');
  });
  panel.addEventListener('drop', (e) => {
    panel.classList.remove('dropping');
    if (!canAttach || !carriesFiles(e)) return;
    e.preventDefault();
    void attachFiles([...(e.dataTransfer?.files ?? [])]);
  });
  renderAttachments();

  /** The user's turn names the files that ride a run for the first time; the chips show what is still attached. */
  function newlyAttachedHtml(): string {
    const list = attached();
    const fresh = list.filter((a) => !a.sent);
    if (!fresh.length) return '';
    saveAttachments(sessionStorage, ATTACH_KEY, getActiveAgent(), list.map((a) => ({ ...a, sent: true })));
    return `<div class="mv-attach">${iconSvg('paperclip')} ${fresh.map((a) => esc(a.name)).join(', ')}</div>`;
  }

  const forgetAttached = () => forgetAttachments(sessionStorage, ATTACH_KEY);

  return { renderAttachments, checkUploadAccess, newlyAttachedHtml, forgetAttached };
}
