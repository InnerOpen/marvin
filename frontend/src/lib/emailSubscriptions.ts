/** An email template's event connections, as its edit page saves them. */

/** Event type → subscription id, for the subscriptions the page's save may remove. */
export function editableSubscriptions(subscriptions: any[], offered: string[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const s of subscriptions) {
    const eventType = s.event_type ?? s.eventType;
    if (eventType && offered.includes(eventType)) out[eventType] = s.id;
  }
  return out;
}
