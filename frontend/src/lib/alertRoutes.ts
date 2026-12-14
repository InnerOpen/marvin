// The route editor of the two alert pages (Admin → Platform alerts, Automation → Notifications): a route's row,
// a channel's status line, the test buttons and the required-input check. Each page keeps its own form around them.

import { deliveryBadge, missingInputs, targetKey } from "./alerts.ts";
import type { AlertDelivery, AlertTarget } from "./api/alerts";

/** A route as either page edits it: saved ones have an id, new ones don't yet. */
type Route = { id?: string; integrationId: string; action: string; args: Record<string, unknown>; enabled: boolean };
type SavedRoute = { id?: string; label?: string; problem?: string | null; lastDelivery?: AlertDelivery | null };

export function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function setStatus(pill: HTMLElement, detail: HTMLElement, delivery: AlertDelivery | null | undefined): void {
  const badge = deliveryBadge(delivery);
  pill.className = `pill ${badge.tone}`;
  pill.textContent = badge.label;
  detail.textContent = badge.detail;
}

export function routeRow(options: {
  route: Route;
  saved: SavedRoute | undefined;
  target: AlertTarget | undefined;
  /** What a route with nothing to set says. */
  noSettings: string;
  /** What the page adds under the inputs (which kinds a workspace route takes). */
  extra?: Node;
  onRemove: () => void;
}): HTMLLIElement {
  const { route, saved, target } = options;
  const li = el("li", "route");
  li.dataset.testid = "route";

  const head = el("div", "route-head");
  const title = el("strong", "", saved?.label ?? (target ? `${target.integrationName} → ${target.actionLabel}` : route.action));
  const toggle = el("label", "switch");
  const on = el("input");
  on.type = "checkbox";
  on.checked = route.enabled;
  on.addEventListener("change", () => (route.enabled = on.checked));
  toggle.append(on, " On");
  const remove = el("button", "button secondary small-btn", "Remove");
  remove.type = "button";
  remove.addEventListener("click", options.onRemove);
  head.append(title, toggle, remove);
  li.append(head);

  if (saved?.problem) {
    const note = el("p", "notice warn small", saved.problem);
    note.dataset.statusIcon = "warn";
    li.append(note);
  }

  for (const input of target?.inputs ?? []) {
    const field = el("label", "field");
    field.append(el("span", "small", input.label + (input.required ? " (required)" : "")));
    const text = el("input");
    text.type = "text";
    text.value = String(route.args[input.key] ?? "");
    text.required = input.required;
    text.placeholder = input.description || "";
    text.dataset.input = input.key;
    text.addEventListener("input", () => (route.args[input.key] = text.value));
    field.append(text);
    li.append(field);
  }
  if (target && target.inputs.length === 0) li.append(el("p", "muted small", options.noSettings));
  if (options.extra) li.append(options.extra);

  const foot = el("div", "channel-foot");
  const pill = el("span", "pill");
  const detail = el("span", "muted small");
  setStatus(pill, detail, saved?.lastDelivery);
  const test = el("button", "button secondary small-btn", "Send test");
  test.type = "button";
  if (route.id) test.dataset.testChannel = route.id;
  else {
    test.disabled = true;
    test.title = "Save first";
  }
  foot.append(pill, detail, test);
  li.append(foot);
  return li;
}

/** "Slack: Channel, ..." for every required input left empty; "" when none is. */
export function missingMessage(routes: Route[], targets: Map<string, AlertTarget>): string {
  const missing = routes.flatMap((r) => missingInputs(targets.get(targetKey(r)), r.args).map((m) => `${targets.get(targetKey(r))?.integrationName}: ${m}`));
  return missing.length ? `Fill in: ${missing.join(", ")}` : "";
}

type Delivering = { lastDelivery?: AlertDelivery | null };
type AlertState = { email: Delivering; push: Delivering; routes: (Delivering & { id?: string })[] };

/** "Send test" on any channel of the form: the answer goes into that channel's status line and the page's state. */
export function bindTestButtons(
  form: HTMLFormElement,
  options: {
    send: (channel: string) => Promise<{ delivery: AlertDelivery }>;
    state: () => AlertState | null;
    onError: (message: string) => void;
  },
): void {
  form.addEventListener("click", async (event) => {
    const button = (event.target as HTMLElement).closest<HTMLButtonElement>("button[data-test-channel]");
    if (!button) return;
    const channel = button.dataset.testChannel!;
    button.disabled = true;
    try {
      const { delivery } = await options.send(channel);
      const holder = button.parentElement; // the channel's footer: its status pill and detail
      const pill = holder?.querySelector<HTMLElement>(".pill");
      const detail = holder?.querySelector<HTMLElement>(".muted.small");
      if (pill && detail) setStatus(pill, detail, delivery);
      const state = options.state();
      const tested = channel === "email" ? state?.email : channel === "push" ? state?.push : state?.routes.find((r) => r.id === channel);
      if (tested) tested.lastDelivery = delivery;
    } catch (error) {
      options.onError(`Test failed: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      button.disabled = false;
    }
  });
}
