// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/style/useTemplate: moved as written.
// The entry editor's own fields as they are typed: slug and status, dates in the reader's zone, and the raw JSON box.

import { applyDataJson } from "../dataJson";
import { slugIsCustom } from "../entryForm";
import { formatTimestamp, fromDatetimeLocalValue, hasPassed, toDatetimeLocalValue } from "../localDatetime";
import { slugify } from "../slug";

export function mountSlugAndStatus(form: HTMLFormElement) {
  // Auto-generate slug from title for unpublished entries
  const titleInput = document.getElementById('title') as HTMLInputElement;
  const slugInput = document.getElementById('slug') as HTMLInputElement;
  const statusSelect = document.getElementById('status') as HTMLSelectElement;
  const saveButton = document.getElementById('save-button') as HTMLButtonElement;
  const publishButton = document.getElementById('publish-button') as HTMLButtonElement;

  // Status labels for button text
  const statusLabels: Record<string, string> = {
    inbox: 'Inbox',
    draft: 'Draft',
    needs_review: 'Needs Review',
    approved: 'Approved',
    published: 'Published',
    archived: 'Archived',
  };

  function updateSlugField() {
    const isPublished = statusSelect?.value === 'published';
    if (slugInput) {
      slugInput.readOnly = isPublished; // not disabled: a disabled field isn't submitted
      slugInput.style.background = isPublished ? 'var(--panel-2)' : '';
      slugInput.style.color = isPublished ? 'var(--muted)' : '';
    }
  }

  function updateSaveButton() {
    if (saveButton && statusSelect) {
      const status = statusSelect.value;
      const label = statusLabels[status] || 'Save';
      saveButton.textContent = `Save as ${label}`;
    }
  }

  // Auto-generate slug as user types title (only if not published)
  if (titleInput && slugInput && statusSelect) {
    // A slug chosen earlier stays; only one that follows the title keeps following it.
    if (slugIsCustom(slugInput.value, titleInput.value)) slugInput.dataset.manuallyEdited = 'true';

    titleInput.addEventListener('input', () => {
      if (statusSelect.value !== 'published' && !slugInput.dataset.manuallyEdited) {
        const slug = slugify(titleInput.value);
        slugInput.value = slug;
      }
    });

    // Track if user manually edits slug (stop auto-generation)
    slugInput.addEventListener('input', () => {
      slugInput.dataset.manuallyEdited = 'true';
    });

    // Update slug field and save button when status changes
    statusSelect.addEventListener('change', () => {
      updateSlugField();
      updateSaveButton();
    });

    updateSlugField();
    updateSaveButton();
  }

  // Publish button - resets status to published and submits
  if (publishButton && statusSelect) {
    publishButton.addEventListener('click', () => {
      statusSelect.value = 'published';
      updateSlugField();
      updateSaveButton();
      form.requestSubmit(saveButton);
    });
  }
}

export function mountLocalDates() {
  // Dates in the viewer's zone. The server renders UTC; the read-only Published date is
  // reformatted locally, and each schedule picker is filled from (and writes back to) a hidden
  // input holding the UTC ISO value that the form actually posts.
  document.querySelectorAll<HTMLElement>('[data-local-datetime]').forEach((el) => {
    const formatted = formatTimestamp(el.dataset.localDatetime);
    if (formatted) el.textContent = formatted;
  });

  document.querySelectorAll<HTMLInputElement>('input[data-utc-input]').forEach((picker) => {
    const hidden = document.getElementById(picker.dataset.utcInput || '') as HTMLInputElement | null;
    if (!hidden) return;
    const note = document.querySelector<HTMLElement>(`[data-schedule-note="${picker.id}"]`);
    const defaultNote = note?.textContent?.trim() ?? '';
    const renderNote = () => {
      if (!note) return;
      const when = formatTimestamp(hidden.value);
      // An expiration date already past blocks publishing (the API refuses it); say so here first.
      const isPast = Boolean(note.dataset.pastNote) && hasPassed(hidden.value);
      note.textContent = isPast ? (note.dataset.pastNote ?? '') : when ? `${note.dataset.notePrefix} ${when}` : defaultNote;
      note.classList.toggle('warn', isPast);
    };
    picker.value = toDatetimeLocalValue(hidden.value);
    const sync = () => {
      hidden.value = fromDatetimeLocalValue(picker.value);
      renderNote();
    };
    picker.addEventListener('input', sync);
    picker.addEventListener('change', sync);
    renderNote();
  });
}

export function mountDataJson(form: HTMLFormElement) {
  // Data JSON editor - sync between JSON and form fields
  const dataJsonEditor = document.getElementById('data_json_editor') as HTMLTextAreaElement;
  const applyDataJsonBtn = document.getElementById('apply-data-json-btn') as HTMLButtonElement;

  if (dataJsonEditor && applyDataJsonBtn) {
    // Update JSON when form fields change
    function updateDataJsonFromForm() {
      const dataJson: Record<string, any> = {};
      const formData = new FormData(form);

      for (const [key, value] of formData.entries()) {
        if (key.startsWith('dataJson.')) {
          const fieldKey = key.replace('dataJson.', '');
          const field = form.querySelector(`[name="${key}"]`) as HTMLInputElement | null;
          // Coerce to the input's type so the JSON preview matches what gets saved.
          if (field && field.type === 'checkbox') {
            dataJson[fieldKey] = field.checked;
          } else if (value === '') {
            dataJson[fieldKey] = null;
          } else if (field && field.type === 'number') {
            const n = Number(value);
            dataJson[fieldKey] = Number.isNaN(n) ? null : n;
          } else {
            dataJson[fieldKey] = value;
          }
        }
      }

      dataJsonEditor.value = JSON.stringify(dataJson, null, 2);
    }

    // Update form fields when JSON changes
    applyDataJsonBtn.addEventListener('click', () => {
      try {
        const dataJson = JSON.parse(dataJsonEditor.value);

        applyDataJson(form, dataJson);
      } catch (e) {
        alert('Invalid JSON: ' + (e instanceof Error ? e.message : String(e)));
      }
    });

    // Listen for changes to schema fields and update JSON
    const schemaFieldsContainer = document.querySelector('.schema-content-section');
    if (schemaFieldsContainer) {
      schemaFieldsContainer.addEventListener('input', () => {
        updateDataJsonFromForm();
      });
    }

    // Initial sync
    updateDataJsonFromForm();
  }
}
