// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// The entry editor's buttons that act at once: a suggested file's Approve / Reject, Ask Marvin, and the Trash.

import { deleteForever, moveToTrash, restoreFromTrash } from "../api/trash";
import { getActiveAgent } from "../marvin/capabilities";
import { threadFor } from "../marvin/pending";
import { isForbidden } from "../workspaceRole";

export function mountSuggestedAssets() {
  // AI-suggested asset review (approve / reject a pending generated image on this entry).
  const suggestedAssetsEl = document.getElementById('suggested-assets') as HTMLElement | null;
  if (suggestedAssetsEl) {
    const entryId = suggestedAssetsEl.dataset.entryId
      || document.body.dataset.entityId
      || window.location.pathname.split('/').pop();
    suggestedAssetsEl.querySelectorAll<HTMLElement>('.suggested-asset-card').forEach((card) => {
      const assetId = card.dataset.assetId;
      const approveBtn = card.querySelector('.suggested-approve') as HTMLButtonElement | null;
      const rejectBtn = card.querySelector('.suggested-reject') as HTMLButtonElement | null;
      async function reviewAsset(kind: 'approve' | 'reject') {
        if (!entryId || !assetId) return;
        if (kind === 'reject' && !window.confirm('Reject this suggested asset? If nothing else uses it, it will be deleted.')) return;
        approveBtn?.setAttribute('disabled', 'true');
        rejectBtn?.setAttribute('disabled', 'true');
        try {
          const res = await fetch(`/api/platform/entries/${entryId}/suggested-assets/${assetId}/${kind}`, { method: 'POST' });
          if (!res.ok) throw Object.assign(new Error(String(res.status)), { status: res.status });
          window.location.reload();
        } catch (e) {
          alert(isForbidden(e) ? "You don't have permission to do this." : `Failed to ${kind} suggested asset.`);
          approveBtn?.removeAttribute('disabled');
          rejectBtn?.removeAttribute('disabled');
        }
      }
      approveBtn?.addEventListener('click', () => reviewAsset('approve'));
      rejectBtn?.addEventListener('click', () => reviewAsset('reject'));
    });
  }
}

export function mountAskButton() {
  // ── AI: one button, Ask Marvin ───────────────────────────────────────────────
  function aiReviewAndSuggest(text: string) {
    // Hand off to the bubble; it already sends this page's entity context + history.
    // 'professional' suppresses the workspace persona for this run — a review written in
    // character reads well and is useless to act on.
    document.dispatchEvent(new CustomEvent('marvin:ask', { detail: { text, register: 'professional' } }));
  }

  // The one AI button on the page: everything else (summaries, tags, rewrites) is a workflow's job or a
  // question for the bubble (2026-10-13, Jared: the Generate and Improve buttons duplicated those).
  const aiAskBtn = document.getElementById('ai-ask-btn') as HTMLButtonElement | null;
  aiAskBtn?.addEventListener('click', () => {
    if (aiAskBtn.dataset.bubble) return aiReviewAndSuggest(aiAskBtn.dataset.prompt || 'Review this entry and revise it with your improvements.'); // opens the bubble (out of its edge or back from a scroll-away) and asks
    if (!aiAskBtn.dataset.askHref) return;
    // The bubble is off: the Ask page, same question, same entry — and the same conversation, when this tab has one.
    const thread = threadFor(getActiveAgent());
    location.assign(aiAskBtn.dataset.askHref + (thread ? `&thread=${encodeURIComponent(thread)}` : ''));
  });
}

export function mountTrashButtons(deleteButton: HTMLButtonElement) {
  // Move to Trash: reversible, so no confirmation — the entries list offers Undo.
  if (deleteButton) {
    deleteButton.addEventListener('click', async () => {
      deleteButton.disabled = true;
      deleteButton.textContent = 'Moving…';

      try {
        const entryId = window.location.pathname.split('/').pop()!;
        await moveToTrash(entryId);
        // Back to where it was opened from (a Social rule: its Rules tab, restorable from the Trash); else the list, which offers Undo.
        window.location.href = deleteButton.dataset.back || `/workspace/entries?trashed=${encodeURIComponent(entryId)}`;
      } catch (error: any) {
        const message = isForbidden(error) ? "You don't have permission to do this." : error?.message || error?.detail || 'Failed to move the entry to the Trash';
        alert(message);
        deleteButton.disabled = false;
        deleteButton.textContent = 'Move to Trash';
      }
    });
  }

  // In the Trash: Restore, or delete forever.
  const trashActions = document.querySelector<HTMLElement>('.trash-banner-actions');
  if (trashActions) {
    const trashedId = trashActions.dataset.trashId!;
    const trashCollection = trashActions.dataset.trashCollection;
    const restoreButton = document.getElementById('restore-entry-button') as HTMLButtonElement;
    const foreverButton = document.getElementById('delete-forever-button') as HTMLButtonElement;
    const fail = (error: any, fallback: string) =>
      alert(isForbidden(error) ? "You don't have permission to do this." : error?.message || fallback);
    restoreButton.addEventListener('click', async () => {
      restoreButton.disabled = true;
      try {
        await restoreFromTrash(trashedId);
        window.location.reload();
      } catch (error: any) {
        fail(error, 'Failed to restore the entry');
        restoreButton.disabled = false;
      }
    });
    foreverButton.addEventListener('click', async () => {
      if (!confirm("Delete this entry forever? This can't be undone.")) return;
      foreverButton.disabled = true;
      try {
        await deleteForever(trashedId);
        window.location.href = trashCollection ? `/workspace/collections/${trashCollection}` : '/workspace/entries';
      } catch (error: any) {
        fail(error, 'Failed to delete the entry');
        foreverButton.disabled = false;
      }
    });
  }
}
