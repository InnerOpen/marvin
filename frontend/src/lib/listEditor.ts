// The list-with-an-editor an entry type's Picture presets and Templates sections share: the rows, the editor opening
// and closing, the slug that follows the name, and Save and Delete, which send the whole list. Each section says what
// its third line shows and how its own form is filled and read. The markup's ids start with `prefix`.

import { slugify } from "./slug.ts";

export interface ListItem {
  name: string;
  slug: string;
}

/** A line under the list or the editor: an error, or (with `ok`) what was done. Empty text hides it. */
export function showMessage(target: HTMLElement | null, text: string, ok = false): void {
  if (!target) return;
  target.textContent = text;
  target.classList.toggle("is-ok", ok);
  target.hidden = !text;
}

/** A stored value the select doesn't offer (an option since removed, a workspace's own) is shown, not lost. */
export function keepOption(select: HTMLSelectElement, value: string): void {
  if (value && ![...select.options].some((o) => o.value === value)) select.add(new Option(value, value));
}

/** PUT `{ [key]: next }`; the list as the server stored it, or what to tell the person. */
export async function saveList<T>(url: string, key: string, next: T[], plural: string): Promise<{ items: T[] } | { error: string }> {
  try {
    const res = await fetch(url, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ [key]: next }) });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) return { error: body.error || `The ${plural} could not be saved (${res.status}).` };
    return { items: Array.isArray(body[key]) ? body[key] : next };
  } catch {
    return { error: `The ${plural} could not be saved: no answer from the server.` };
  }
}

export interface ListEditorOptions<T extends ListItem> {
  prefix: string;
  items: T[];
  canEdit: boolean;
  url: string;
  /** The name of the list in the request and the answer. */
  key: string;
  noun: string;
  plural: string;
  /** The row's line under the name and slug. */
  details: (item: T) => HTMLElement;
  confirmDelete: (item: T) => string;
  /** Fill the form for `item` (null: a new one). `editingSlug()` already answers for it. */
  fill: (item: T | null) => void;
  /** The item the form holds, or why it can't be saved. */
  read: (stored: T | null) => { item: T } | { error: string };
  put: (items: T[], item: T, editing: string | null) => T[];
  /** After the server has taken a new list. */
  saved?: (items: T[]) => void;
}

export function listEditor<T extends ListItem>(o: ListEditorOptions<T>) {
  const byId = <E extends HTMLElement = HTMLElement>(suffix: string) => document.getElementById(`${o.prefix}${suffix}`) as E;
  const list = byId<HTMLUListElement>("-list");
  const message = byId("-message");
  const editor = byId<HTMLFormElement | null>("-editor");
  const editorMessage = byId("-editor-message");
  const addButton = byId<HTMLButtonElement | null>("-add");
  let items = o.items;
  let editing: string | null = null; // the slug being edited; null for a new one
  let slugTouched = false;

  const stored = () => (editing == null ? null : (items.find((i) => i.slug === editing) ?? null));

  function line(className: string, text: string): HTMLDivElement {
    const div = document.createElement("div");
    div.className = className;
    div.textContent = text;
    return div;
  }

  function button(className: string, text: string, onClick: () => void): HTMLButtonElement {
    const b = document.createElement("button");
    b.type = "button";
    b.className = className;
    b.textContent = text;
    b.addEventListener("click", onClick);
    return b;
  }

  function render(): void {
    list.replaceChildren(
      ...items.map((item) => {
        const li = document.createElement("li");
        li.className = "tpl-row";
        const text = line("tpl-row-text", "");
        text.append(line("tpl-row-name", item.name), line("tpl-row-slug", item.slug), o.details(item));
        li.append(text);
        if (o.canEdit) {
          const actions = line("tpl-row-actions", "");
          actions.append(
            button("button secondary", "Edit", () => open(item)),
            button("button secondary danger", "Delete", () => remove(item)),
          );
          li.append(actions);
        }
        return li;
      }),
    );
    byId("-empty").hidden = items.length > 0;
    const count = byId("-count");
    if (count) count.textContent = String(items.length);
  }

  function open(item: T | null): void {
    if (!editor) return;
    editing = item ? item.slug : null;
    slugTouched = item != null;
    o.fill(item);
    byId("-editor-title").textContent = item ? `Edit ${item.name}` : `New ${o.noun}`;
    showMessage(editorMessage, "");
    showMessage(message, "");
    editor.hidden = false;
    if (addButton) addButton.hidden = true;
    editor.scrollIntoView({ block: "nearest", behavior: "smooth" });
    document.getElementById(`${o.prefix}_name`)?.focus({ preventScroll: true });
  }

  function close(): void {
    if (!editor) return;
    editor.hidden = true;
    editing = null;
    if (addButton) addButton.hidden = false;
  }

  /** Send the whole list; true when the server took it (and the list is then what it stored). */
  async function save(next: T[], target: HTMLElement): Promise<boolean> {
    showMessage(target, "");
    const result = await saveList(o.url, o.key, next, o.plural);
    if ("error" in result) {
      showMessage(target, result.error);
      return false;
    }
    items = result.items;
    render();
    o.saved?.(items);
    return true;
  }

  async function remove(item: T): Promise<void> {
    if (!confirm(o.confirmDelete(item))) return;
    if (await save(items.filter((i) => i.slug !== item.slug), message)) {
      if (editing === item.slug) close();
      showMessage(message, `Deleted "${item.name}".`, true);
    }
  }

  if (editor) {
    const name = byId<HTMLInputElement>("_name");
    const slug = byId<HTMLInputElement>("_slug");
    addButton?.addEventListener("click", () => open(null));
    byId("-cancel")?.addEventListener("click", close);
    name.addEventListener("input", () => {
      if (!slugTouched) slug.value = slugify(name.value);
    });
    slug.addEventListener("input", () => {
      slugTouched = slug.value !== "";
    });
    editor.addEventListener("submit", async (event) => {
      event.preventDefault();
      const read = o.read(stored());
      if ("error" in read) return showMessage(editorMessage, read.error);
      const saveButton = byId<HTMLButtonElement>("-save");
      saveButton.disabled = true;
      const ok = await save(o.put(items, read.item, editing), editorMessage);
      saveButton.disabled = false;
      if (ok) {
        close();
        showMessage(message, `Saved "${read.item.name}".`, true);
      }
    });
  }

  return { render, editingSlug: () => editing, stored };
}
