/** The table field: what a row's cells become as a saved row, and what adding, removing and moving a row does. */

/** The kinds a column can be (the server's TableColumnSchema). */
export const COLUMN_TYPES = [
  { value: "text", label: "Text" },
  { value: "number", label: "Number" },
  { value: "money", label: "Money" },
  { value: "boolean", label: "Yes / no" },
  { value: "select", label: "Choice" },
  { value: "date", label: "Date" },
  { value: "color", label: "Color" },
  { value: "url", label: "Link" },
] as const;

export type ColumnType = (typeof COLUMN_TYPES)[number]["value"];

export interface Column {
  key: string;
  label: string;
  type: ColumnType;
  required?: boolean;
  /** A choice column's options. */
  options?: string[];
  /** A money column's currency code. */
  currency?: string;
  /** A number or money column's limits. */
  min?: number;
  max?: number;
  step?: number;
}

export type Row = Record<string, unknown>;

export const DEFAULT_MAX_ROWS = 200;

/** What a control holds, as the cell's value: text trimmed and an empty box left out (undefined), a number as a number (a box that does not hold one is
 *  left out; the box's own checks report it), a yes/no box as true or false. */
export function cellFrom(column: Pick<Column, "type">, raw: string | boolean): unknown {
  if (column.type === "boolean") return raw === true || raw === "true";
  const text = String(raw ?? "").trim();
  if (text === "") return undefined;
  if (column.type === "number" || column.type === "money") {
    const number = Number(text);
    return Number.isFinite(number) ? number : undefined;
  }
  return text;
}

/** One row as it is saved: the cells that hold something, keyed by column. A row with nothing in it (a yes/no box left unticked counts as nothing) is
 *  null, and is not saved. */
export function rowFrom(columns: Column[], raws: Record<string, string | boolean>): Row | null {
  const row: Row = {};
  let any = false;
  for (const column of columns) {
    const value = cellFrom(column, raws[column.key] ?? "");
    if (value === undefined) continue;
    if (column.type === "boolean" && value === false) continue;
    row[column.key] = value;
    any = true;
  }
  if (!any) return null;
  // A yes/no cell in a row that has other cells is saved as no, so a row reads the same whoever looks.
  for (const column of columns) if (column.type === "boolean" && !(column.key in row)) row[column.key] = false;
  return row;
}

/** The rows that hold something, in order. */
export function rowsFrom(columns: Column[], all: Array<Record<string, string | boolean>>): Row[] {
  return all.map((raws) => rowFrom(columns, raws)).filter((row): row is Row => row !== null);
}

/** A saved cell as the text a box shows. */
export function cellText(value: unknown): string {
  return value === undefined || value === null ? "" : typeof value === "boolean" ? String(value) : String(value);
}

/** Whether another row may be added. */
export function canAdd(count: number, max: number): boolean {
  return count < max;
}

/** The list with the item at `index` moved one place up (-1) or down (1); at an end, or for an index outside the list, nothing changes. */
export function moveRow<T>(items: T[], index: number, direction: -1 | 1): T[] {
  const to = index + direction;
  if (index < 0 || index >= items.length || to < 0 || to >= items.length) return items;
  const next = [...items];
  [next[index], next[to]] = [next[to], next[index]];
  return next;
}

/** The list without the item at `index`. */
export function removeRow<T>(items: T[], index: number): T[] {
  return index >= 0 && index < items.length ? items.filter((_, i) => i !== index) : items;
}
