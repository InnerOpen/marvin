// biome-ignore-all lint/suspicious/useIterableCallbackReturn: moved as written from the page's script, which Biome does not lint.
// biome-ignore-all lint/correctness/noUnusedFunctionParameters: moved as written.
// The sidebar's attachments: order, remove, the pickers and their search, the card a pick becomes, and the picture preview.

import { pickerShows } from "../attachmentPicker";
import { iconSvg } from "../icons";

export function mountAttachments() {
  // Attachment management helpers
  function reindexAttachments(container: HTMLElement, prefix: string) {
    const cards = container.querySelectorAll('.attachment-card');
    cards.forEach((card, idx) => {
      card.querySelectorAll('[name]').forEach(field => {
        const el = field as HTMLInputElement | HTMLSelectElement;
        el.name = el.name.replace(/\[\d+\]/, `[${idx}]`);
      });
    });
  }

  function updateCount(id: string, container: HTMLElement) {
    const countEl = document.getElementById(id);
    if (countEl) countEl.textContent = String(container.querySelectorAll('.attachment-card').length);
  }

  // An attachment whose role belongs to a schema asset / resource field is owned by that field: removing it here
  // also clears it from the field, or the next save would put it straight back.
  function dropFromLinkedField(card: HTMLElement, prefix: string) {
    const role = (card.querySelector<HTMLInputElement>(`[name^="${prefix}["][name$=".role"]`)?.value || '').trim();
    const id = card.dataset.assetId || card.dataset.resourceId || card.querySelector<HTMLInputElement>(`[name$="_id"]`)?.value;
    if (!role || !id) return;
    const noun = prefix.startsWith('asset') ? 'asset' : 'resource';
    document.querySelectorAll<HTMLElement>(`[data-linked-field][data-noun="${noun}"][data-role="${CSS.escape(role)}"]`)
      .forEach((field) => field.dispatchEvent(new CustomEvent('linked-field:drop', { detail: { id } })));
  }

  // The "Add …" picker of each kind of attachment (lib/attachmentPicker.ts).
  const PICKERS: Record<string, { items: string; search: string; idKey: string }> = {
    collection_attachments: { items: '.add-collection-item', search: 'collection-search', idKey: 'collectionId' },
    asset_attachments: { items: '.add-asset-item', search: 'asset-search', idKey: 'assetId' },
    resource_attachments: { items: '.add-resource-item', search: 'resource-search', idKey: 'resourceId' },
  };

  function filterPicker(prefix: string) {
    const { items, search } = PICKERS[prefix];
    const query = (document.getElementById(search) as HTMLInputElement | null)?.value ?? '';
    document.querySelectorAll<HTMLElement>(items).forEach((item) => {
      item.style.display = pickerShows(item.textContent, query, 'added' in item.dataset) ? '' : 'none';
    });
  }

  function markAdded(prefix: string, id: string, isAdded: boolean) {
    const { items, idKey } = PICKERS[prefix];
    document.querySelectorAll<HTMLElement>(items).forEach((item) => {
      if (item.dataset[idKey] !== id) return;
      if (isAdded) item.dataset.added = '';
      else delete item.dataset.added;
    });
    filterPicker(prefix);
  }

  function setupCardButtons(card: HTMLElement, container: HTMLElement, prefix: string, countId: string) {
    card.querySelector('.remove-btn')?.addEventListener('click', () => {
      dropFromLinkedField(card, prefix);
      const id = card.dataset[PICKERS[prefix].idKey];
      card.remove();
      if (id) markAdded(prefix, id, false);
      reindexAttachments(container, prefix);
      updateCount(countId, container);
    });
    card.querySelector('.move-up-btn')?.addEventListener('click', () => {
      const prev = card.previousElementSibling;
      if (prev) container.insertBefore(card, prev);
      reindexAttachments(container, prefix);
    });
    card.querySelector('.move-down-btn')?.addEventListener('click', () => {
      const next = card.nextElementSibling;
      if (next) container.insertBefore(next, card);
      reindexAttachments(container, prefix);
    });
  }

  // Initialize existing collection attachment cards
  const attachedCollectionsContainer = document.getElementById('attached-collections') as HTMLElement;
  if (attachedCollectionsContainer) {
    attachedCollectionsContainer.querySelectorAll('.attachment-card').forEach(card => {
      setupCardButtons(card as HTMLElement, attachedCollectionsContainer, 'collection_attachments', 'collection-count');
    });
  }

  // Initialize existing asset attachment cards
  const attachedAssetsContainer = document.getElementById('attached-assets') as HTMLElement;
  if (attachedAssetsContainer) {
    attachedAssetsContainer.querySelectorAll('.attachment-card').forEach(card => {
      setupCardButtons(card as HTMLElement, attachedAssetsContainer, 'asset_attachments', 'asset-count');
    });
  }

  // Keep the Entry Details image preview in sync with the Assets section. The attachment cards
  // are the source of truth (they're what Save posts), so re-render from them on any attach,
  // remove or reorder instead of tracking assets separately. Mirrors the SSR markup.
  const entryImagePreview = document.getElementById('entry-image-preview') as HTMLElement | null;

  function renderEntryImagePreview() {
    if (!entryImagePreview || !attachedAssetsContainer) return;
    const maxImages = Number(entryImagePreview.dataset.max) || 4;
    const images = Array.from(attachedAssetsContainer.querySelectorAll<HTMLElement>('.attachment-card'))
      .map((card) => ({
        id: card.dataset.assetId || '',
        name: card.querySelector('.attachment-name strong')?.textContent || '',
        img: card.querySelector<HTMLImageElement>('.attachment-preview img'),
      }))
      .filter((a): a is { id: string; name: string; img: HTMLImageElement } => Boolean(a.id && a.img));
    const visible = images.slice(0, maxImages);
    const overflow = images.length > maxImages ? images.length - maxImages + 1 : 0;

    const tiles = visible.map(({ id, name, img }, idx) => {
      const isMoreTile = overflow > 0 && idx === maxImages - 1;
      const link = document.createElement('a');
      link.className = 'entry-image-thumb';
      link.href = isMoreTile ? '#entry-assets-section' : `/workspace/assets/${id}/view`;
      link.title = isMoreTile ? `${overflow} more images` : name;
      const thumb = document.createElement('img');
      thumb.src = img.src;
      thumb.alt = img.alt;
      thumb.loading = 'lazy';
      link.appendChild(thumb);
      if (isMoreTile) {
        const more = document.createElement('span');
        more.className = 'entry-image-more';
        more.textContent = `+${overflow}`;
        link.appendChild(more);
      }
      return link;
    });

    entryImagePreview.replaceChildren(...tiles);
    entryImagePreview.dataset.count = String(visible.length);
    entryImagePreview.hidden = images.length === 0;
  }

  if (entryImagePreview && attachedAssetsContainer) {
    new MutationObserver(renderEntryImagePreview).observe(attachedAssetsContainer, { childList: true });
  }

  // Initialize existing resource attachment cards
  const attachedResourcesContainer = document.getElementById('attached-resources') as HTMLElement;
  if (attachedResourcesContainer) {
    attachedResourcesContainer.querySelectorAll('.attachment-card').forEach(card => {
      setupCardButtons(card as HTMLElement, attachedResourcesContainer, 'resource_attachments', 'resource-count');
    });
  }

  // Build an element: `props` are DOM properties and string children become text nodes. The pickers'
  // names, slugs, icons, alt text and URLs are user-set, so they always land as text, never markup.
  function el<K extends keyof HTMLElementTagNameMap>(
    tag: K,
    props: Partial<HTMLElementTagNameMap[K]> = {},
    ...children: (Node | string)[]
  ): HTMLElementTagNameMap[K] {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }

  // Only http(s) and same-origin URLs may become an <img src>.
  function safeUrl(url: string): string {
    try {
      return ['http:', 'https:'].includes(new URL(url, location.href).protocol) ? url : '';
    } catch {
      return '';
    }
  }

  /**
   * A newly attached card, the same markup the server renders for an existing attachment:
   * header (optional preview, name + meta line, move/remove buttons) and the role + placement metadata fields
   * named `${prefix}[idx].…`.
   */
  function attachmentCard(opts: {
    prefix: string;
    idx: number;
    idField: string;
    id: string;
    preview?: HTMLElement;
    name: string;
    meta: string;
    rolePlaceholder: string;
    metadataPlaceholder: string;
    /** Whether the order of the cards is saved, so they get move buttons. */
    reorderable?: boolean;
  }): HTMLElement {
    const { prefix, idx, idField, id, preview, name, meta, rolePlaceholder, metadataPlaceholder, reorderable = true } = opts;
    const field = <K extends keyof HTMLElementTagNameMap>(tag: K, suffix: string, props: Partial<HTMLElementTagNameMap[K]>) => {
      const node = el(tag, { name: `${prefix}[${idx}].${suffix}`, ...props } as Partial<HTMLElementTagNameMap[K]>);
      node.setAttribute('form', 'entry-form');
      return node;
    };
    const actionBtn = (className: string, title: string, text: string) =>
      el('button', { type: 'button', className: `${className} icon-btn`, title }, text);

    const metadata = field('textarea', 'metadata', { rows: 2, placeholder: metadataPlaceholder, className: 'attachment-metadata' });
    metadata.setAttribute('aria-label', 'Placement metadata (JSON)');
    const disclosure = el(
      'details',
      { className: 'json-disclosure attachment-meta-disclosure' },
      el('summary', {}, 'Placement metadata (JSON) ', el('span', { className: 'json-disclosure-hint' }, 'none set')),
      metadata,
    );

    const header = el('div', { className: 'attachment-header' });
    if (preview) header.append(preview);
    header.append(
      el('div', { className: 'attachment-name' }, el('strong', {}, name), el('span', { className: 'picker-meta' }, meta)),
      el(
        'div',
        { className: 'attachment-actions' },
        ...(reorderable ? [actionBtn('move-up-btn', 'Move up', '↑'), actionBtn('move-down-btn', 'Move down', '↓')] : []),
        actionBtn('remove-btn', 'Remove', '×'),
      ),
    );

    return el(
      'div',
      { className: 'attachment-card' },
      header,
      el(
        'div',
        { className: 'attachment-fields' },
        field('input', idField, { type: 'hidden', defaultValue: id }),
        el(
          'div',
          { className: 'field-row' },
          el('label', {}, 'Role'),
          field('input', 'role', { type: 'text', defaultValue: '', placeholder: rolePlaceholder }),
        ),
        disclosure,
      ),
    );
  }

  // Add collection from picker
  document.querySelectorAll<HTMLElement>('.add-collection-item').forEach(item => {
    const addBtn = item.querySelector('.add-btn');
    if (!addBtn) return;
    addBtn.addEventListener('click', () => {
      const id = item.dataset.collectionId!;
      // style.backgroundColor only takes a color: anything else is dropped, never parsed as more CSS.
      const preview = el('div', { className: 'attachment-preview' });
      preview.style.backgroundColor = item.dataset.collectionColor || '#a94d3f';
      const icon = el('span', { className: 'attachment-icon' }, item.dataset.collectionIcon || '');
      if (!item.dataset.collectionIcon) icon.innerHTML = iconSvg('folder');
      icon.style.fontSize = '18px';
      preview.append(icon);

      const card = attachmentCard({
        prefix: 'collection_attachments',
        idx: attachedCollectionsContainer.querySelectorAll('.attachment-card').length,
        idField: 'collection_id',
        id,
        preview,
        name: item.dataset.collectionName!,
        meta: item.dataset.collectionSlug || '',
        rolePlaceholder: 'e.g. primary, featured',
        metadataPlaceholder: '{"featured": true}',
        reorderable: false,
      });
      card.dataset.collectionId = id;

      attachedCollectionsContainer.appendChild(card);
      setupCardButtons(card, attachedCollectionsContainer, 'collection_attachments', 'collection-count');
      updateCount('collection-count', attachedCollectionsContainer);
      markAdded('collection_attachments', id, true);
    });
  });

  // Add asset from picker
  document.querySelectorAll<HTMLElement>('.add-asset-item').forEach(item => {
    const addBtn = item.querySelector('.add-btn');
    if (!addBtn) return;
    addBtn.addEventListener('click', () => {
      const id = item.dataset.assetId!;
      const name = item.dataset.assetName!;
      const mime = item.dataset.assetMime || '';
      const url = safeUrl(item.dataset.assetUrl || '');
      const alt = item.dataset.assetAlt || '';

      const preview = el('div', { className: 'attachment-preview' });
      preview.append(
        mime.startsWith('image/') && url
          ? el('img', { src: url, alt: alt || name })
          : el('span', { className: 'attachment-icon', innerHTML: iconSvg('file-text') }),
      );

      const card = attachmentCard({
        prefix: 'asset_attachments',
        idx: attachedAssetsContainer.querySelectorAll('.attachment-card').length,
        idField: 'asset_id',
        id,
        preview,
        name,
        meta: mime,
        rolePlaceholder: 'e.g. hero, thumbnail',
        metadataPlaceholder: '{"focal_point": "50% 30%"}',
      });
      card.dataset.assetId = id;

      attachedAssetsContainer.appendChild(card);
      setupCardButtons(card, attachedAssetsContainer, 'asset_attachments', 'asset-count');
      updateCount('asset-count', attachedAssetsContainer);
      markAdded('asset_attachments', id, true);
    });
  });

  // Add resource from picker
  document.querySelectorAll<HTMLElement>('.add-resource-item').forEach(item => {
    const addBtn = item.querySelector('.add-btn');
    if (!addBtn) return;
    addBtn.addEventListener('click', () => {
      const id = item.dataset.resourceId!;
      const type = item.dataset.resourceType || '';
      const url = item.dataset.resourceUrl || '';

      const card = attachmentCard({
        prefix: 'resource_attachments',
        idx: attachedResourcesContainer.querySelectorAll('.attachment-card').length,
        idField: 'resource_id',
        id,
        name: item.dataset.resourceName!,
        meta: `${type}${url ? ` • ${url}` : ''}`,
        rolePlaceholder: 'e.g. primary, accent',
        metadataPlaceholder: '{"quantity": "2.5", "unit": "yards"}',
      });
      card.dataset.resourceId = id;

      attachedResourcesContainer.appendChild(card);
      setupCardButtons(card, attachedResourcesContainer, 'resource_attachments', 'resource-count');
      updateCount('resource-count', attachedResourcesContainer);
      markAdded('resource_attachments', id, true);
    });
  });

  // Search filters for add pickers
  Object.entries(PICKERS).forEach(([prefix, { search }]) => {
    document.getElementById(search)?.addEventListener('input', () => filterPicker(prefix));
  });
}
