/**
 * The `subscribed_events` part of the webhook edit page's save. A checklist left as it was loaded sends
 * nothing: it only lists the events on offer (none at all when they could not be loaded), so sending it back
 * would drop the subscriptions it does not show.
 */
export function subscriptionPatch(loaded: string[], checked: string[]): { subscribed_events?: string[] | null } {
  if (loaded.length === checked.length && loaded.every((event) => checked.includes(event))) return {};
  return { subscribed_events: checked.length ? checked : null };
}
