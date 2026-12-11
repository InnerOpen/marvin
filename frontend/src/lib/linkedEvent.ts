// The event log opens one event from a link (?event=<id>, the "Recent" list on an event's page). The page lists only the latest
// events, so an older event is fetched on its own and added to them: otherwise the link would open nothing.
// Pure apart from the `fetchOne` it is given, so it is tested with plain `node --test` (see linkedEvent.test.mjs).

const EVENT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type LinkedEvents = {
  events: any[];
  /** The linked event was older than the latest ones and has been added. */
  added: boolean;
  /** The link names an event this log can't show: it isn't in the workspace, or isn't the viewer's to see. */
  missing: boolean;
};

function idOf(event: any): string | undefined {
  return event?.eventId ?? event?.event_id;
}

function whenOf(event: any): number {
  return Date.parse(event?.occurredAt ?? event?.occurred_at) || 0;
}

/** `events` (newest first) with the linked event among them, fetched with `fetchOne(id)` when it isn't there already. */
export async function withLinkedEvent(
  events: any[],
  linked: string | null,
  fetchOne: (id: string) => Promise<any>,
): Promise<LinkedEvents> {
  if (!linked) return { events, added: false, missing: false };
  if (!EVENT_ID.test(linked)) return { events, added: false, missing: true };
  if (events.some((e) => idOf(e)?.toLowerCase() === linked.toLowerCase())) return { events, added: false, missing: false };
  try {
    const one = await fetchOne(linked);
    if (!one) return { events, added: false, missing: true };
    return { events: [...events, one].sort((a, b) => whenOf(b) - whenOf(a)), added: true, missing: false };
  } catch {
    return { events, added: false, missing: true };
  }
}
