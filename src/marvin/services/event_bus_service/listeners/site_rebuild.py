"""Queues a site rebuild when what the sites serve changes."""

from pydantic import UUID4
from sqlalchemy.orm.session import Session

from marvin.services.event_bus_service.event_types import Event, EventTypes, event_entity
from marvin.services.publish_visibility import is_publishable_type, item_served_to_sites, item_visible_to_sites

from .base import BuiltinReaction


class SiteRebuildReactionListener(BuiltinReaction):
    """
    Requests a static-site rebuild when something a site can fetch from the publishing API changes, so a
    publish, an edit to a live entry, a collection change or a site-settings change reaches the site
    without a workflow. The rule: a change counts only if it changes what the API serves (see
    services/publish_visibility and routes/publish/publishing_controller); when this can't tell, it
    counts — a spare (coalesced) build beats a stale site.

    Requests are coalesced per workspace (services/site_rebuild): a burst of edits becomes one build,
    sent once they go quiet. Ignored as changing nothing a visitor can see: a draft saved, archived,
    trashed or deleted (an entry that was never published, or already in the Trash — so emptying the
    Trash rebuilds nothing), anything done to an entry of a non-publishable type (a newsletter signup
    confirmed), changes to a collection that isn't "Visible to sites" — unless that change is the
    visibility toggle itself — an edit to an asset or resource no site can see (attached to a published
    entry, in a public collection, or the site's logo/favicon), and settings no site renders. An asset or
    resource going into or out of the Trash counts when a site can see it. Off when the workspace turns off
    "Rebuild the site automatically" (preferences.site_auto_rebuild). Best-effort: never breaks the write.
    """

    # Events that can change what a static site renders. Entry-scoped ones count only for a published
    # entry (or one leaving 'published') of a publishable type; an entry delete counts only for one that
    # was published (the event carries the status it had: the row is gone). Collection events count only
    # for a public collection, or one changing visibility. Asset and resource events count only when the
    # publishing API serves the item.
    ENTRY_EVENTS = frozenset(
        {
            EventTypes.entry_created,  # an entry can be created already published
            EventTypes.entry_published,
            EventTypes.entry_unpublished,
            EventTypes.entry_archived,
            EventTypes.entry_trashed,
            EventTypes.entry_updated,
            EventTypes.entry_added_to_collection,
            EventTypes.entry_removed_from_collection,
            EventTypes.entry_tag_attached,
            EventTypes.entry_tag_detached,
            EventTypes.entry_resource_attached,
            EventTypes.entry_resource_detached,
            EventTypes.asset_attached_to_entry,
            EventTypes.asset_detached_from_entry,
        }
    )
    # Counted whatever they carry: nothing in the event says what changed, and a site fetches the thing —
    # the workspace's identity (name, slug), the entry-types list (rendering, capabilities, URL patterns).
    ALWAYS_EVENTS = frozenset(
        {
            EventTypes.workspace_updated,
            EventTypes.entry_type_updated,
            EventTypes.entry_type_deleted,
        }
    )
    # An asset or resource moved into or out of the Trash: counts only when a site can see it (a trashed
    # item is judged by its links, trashed or not — the move is what changes).
    TRASH_EVENTS = {
        EventTypes.asset_trashed: "asset",
        EventTypes.asset_restored: "asset",
        EventTypes.resource_trashed: "resource",
        EventTypes.resource_restored: "resource",
    }
    # An asset or resource edited or deleted for good: counts only when the API serves it (not in the Trash,
    # and a site can see it). A delete asks the flag the event carries — the row is gone.
    ITEM_EVENTS = {
        EventTypes.asset_updated: "asset",
        EventTypes.asset_deleted: "asset",
        EventTypes.resource_updated: "resource",
        EventTypes.resource_deleted: "resource",
    }
    label = "Queues a site rebuild"
    subscriber = "site_rebuild"
    REACTS_TO = (
        ENTRY_EVENTS
        | ALWAYS_EVENTS
        | frozenset({EventTypes.entry_deleted, EventTypes.workspace_settings_changed})
        | frozenset(TRASH_EVENTS)
        | frozenset(ITEM_EVENTS)
        | frozenset({EventTypes.collection_created, EventTypes.collection_updated, EventTypes.collection_deleted})
    )
    # Leaving 'published' is visible even though the entry no longer is — but only when it was published:
    # archiving a draft changes nothing a site serves.
    LEAVING_EVENTS = frozenset({EventTypes.entry_unpublished, EventTypes.entry_archived})
    COLLECTION_EVENTS = frozenset({EventTypes.collection_created, EventTypes.collection_updated, EventTypes.collection_deleted})
    MEMBERSHIP_EVENTS = frozenset({EventTypes.entry_added_to_collection, EventTypes.entry_removed_from_collection})
    # Document-data fields that name the changed thing, for a change line whose message doesn't.
    TITLE_FIELDS = ("entry_title", "collection_name", "resource_name", "name")
    # EventBusMessage stores an empty body as the "generic" placeholder — not a description.
    EMPTY_BODY = "generic"
    # Workspace settings no site renders: a settings change touching only these queues no rebuild. A field
    # counts by its first dotted segment, so "agents" covers every "agents.<slug>[.<field>]" an agent edit names.
    # A denylist on purpose: a setting nobody has classified (a new `site_*` field, say) rebuilds. The site's own
    # settings (`site_*`, name, slug) are what the publishing API's /site serves.
    UNSEEN_SETTINGS = frozenset(
        {
            "audit_overrides",
            "agents",
            "trash_auto_empty_days",
            "notifications",
            "storage",
            "custom_events",
            "first_day_of_week",
            "scheduled_publish_requires_approval",
            "integration_alert_reminder_hours",
            "workflow_max_steps",
            "approval_expires_hours",
            "paid_approvals_per_day",
            "submission_protection_json",
        }
    )

    def __init__(self, group_id: UUID4) -> None:
        from ..publisher import ConsolePublisher

        super().__init__(group_id, ConsolePublisher())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        try:
            with self.ensure_session() as session:
                if not self._enabled(session):
                    return
                if not self._visible(session, event):
                    self.logger.debug(f"Site rebuild skipped: {event.event_type.name} changes nothing a site can see")
                    return
                from marvin.services.site_rebuild import request_rebuild

                body = event.message.body if event.message else None
                request_rebuild(
                    session,
                    self.group_id,
                    f"content change: {body if body and body != self.EMPTY_BODY else event.event_type.name}"[:200],
                    change=self._change(event),
                )
        except Exception as e:
            self.logger.warning(f"SiteRebuildReactionListener: could not queue a rebuild: {e}")

    @classmethod
    def _change(cls, event: Event) -> dict:
        """The line this event adds to the rebuild's "what changed" list, worded like the event log."""
        from marvin.services.site_rebuild import rebuild_change

        message = getattr(event, "message", None)
        body = getattr(message, "body", None)
        label = body if body and body != cls.EMPTY_BODY else getattr(message, "title", None) or event.event_type.name.replace("_", " ").capitalize()
        names = (getattr(event.document_data, field, None) for field in cls.TITLE_FIELDS)
        title = next((n for n in names if isinstance(n, str) and n), None)
        if title and title not in label:
            label = f"{label} — {title}"
        entity_type, entity_id = event_entity(event)
        return rebuild_change(label, event.event_type.name, entity_type, entity_id)

    def _enabled(self, session: Session) -> bool:
        """On unless the workspace turned it off — and only where a rebuild reaches something: with no deploy
        hook or deploy integration on `webhook_triggered`, a queued rebuild would build nothing and only toast."""
        from marvin.services.site_rebuild import auto_rebuild_enabled

        return auto_rebuild_enabled(session, self.group_id)

    def _visible(self, session: Session, event: Event) -> bool:
        """Whether this event changes what a site can see. When it can't tell, it says yes — a spare
        (coalesced) rebuild beats a stale site."""
        if event.event_type in self.COLLECTION_EVENTS:
            return self._collection_visible(session, event)
        if event.event_type == EventTypes.entry_deleted:
            return self._deleted_entry_visible(session, event)
        if event.event_type == EventTypes.workspace_settings_changed:
            changed = getattr(event.document_data, "changed_fields", None)
            return not changed or not {str(f).split(".", 1)[0] for f in changed} <= self.UNSEEN_SETTINGS
        if event.event_type in self.ALWAYS_EVENTS:
            return True
        if event.event_type in self.TRASH_EVENTS or event.event_type in self.ITEM_EVENTS:
            return self._item_visible(session, event)
        return self._entry_visible(session, event)

    def _item_visible(self, session: Session, event: Event) -> bool:
        """An asset or resource event. A trash/restore is judged by the item's links (it is the move that
        changes what the API serves); an edit, or a delete for good, only if the API serves the item."""
        kind = self.TRASH_EVENTS.get(event.event_type) or self.ITEM_EVENTS[event.event_type]
        if event.event_type in (EventTypes.asset_deleted, EventTypes.resource_deleted):
            # The row is gone: the delete recorded whether it was served. An older event, or one without it, counts.
            served = getattr(event.document_data, "visible_to_sites", None)
            return served is None or bool(served)
        item_id = getattr(event.document_data, f"{kind}_id", None) or event.entity_id
        if not item_id:
            return True
        from marvin.db.models.platform import Assets, Resources

        row = session.get(Assets if kind == "asset" else Resources, item_id)
        if row is None:
            return True
        if event.event_type in self.TRASH_EVENTS:
            return item_visible_to_sites(session, kind, row)
        return item_served_to_sites(session, kind, row)

    def _entry_visible(self, session: Session, event: Event) -> bool:
        entry_id = getattr(event.document_data, "entry_id", None) or event.entity_id
        if not entry_id:
            return True
        from marvin.db.models.platform.entries import Entries

        entry = session.get(Entries, entry_id)
        if entry is None:
            return True
        if entry.entry_type is not None and not is_publishable_type(entry.entry_type):
            return False  # never served, whatever its status
        if event.event_type in self.MEMBERSHIP_EVENTS and not self._collection_public(session, event.document_data):
            return False  # entries list only their public collections
        if entry.status == "published":
            return True
        # An event that took the entry out of 'published' is visible too: an update, trash or archive whose
        # diff says it was published. Unpublish/archive with no status in the diff can't be told: it counts.
        before = getattr(event.document_data, "before", None) or {}
        if "status" in before:
            return before["status"] == "published"
        return event.event_type in self.LEAVING_EVENTS

    def _deleted_entry_visible(self, session: Session, event: Event) -> bool:
        """The row is gone; its type survives by slug in the event, and so does the status it had. Only a
        published entry was on the site — a draft, or one already in the Trash (so every Empty Trash and
        nightly auto-empty), leaves nothing to rebuild. An event without the status can't be told: it counts."""
        slug = getattr(event.document_data, "entry_type", None)
        if slug:
            from marvin.db.models.platform import EntryTypes

            entry_type = session.query(EntryTypes).filter_by(group_id=self.group_id, slug=slug).first()
            if entry_type is not None and not is_publishable_type(entry_type):
                return False
        before = getattr(event.document_data, "before", None) or {}
        return "status" not in before or before["status"] == "published"

    def _collection_visible(self, session: Session, event: Event) -> bool:
        data = event.document_data
        is_public = self._collection_public(session, data, getattr(data, "collection_id", None) or event.entity_id)
        was_public = (getattr(data, "before", None) or {}).get("is_public")
        return is_public or (was_public is not None and bool(was_public) != is_public)

    @staticmethod
    def _collection_public(session: Session, data, collection_id=None) -> bool:
        """The collection's visibility as the event recorded it, else as stored; unknown counts as public."""
        recorded = getattr(data, "is_public", None)
        if recorded is not None:
            return bool(recorded)
        collection_id = collection_id or getattr(data, "collection_id", None)
        if not collection_id:
            return True
        from marvin.db.models.platform import Collections

        collection = session.get(Collections, collection_id)
        return collection is None or bool(collection.is_public)
