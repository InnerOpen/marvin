"""Finding an entry type a caller names, the same way everywhere."""

import uuid


def find_entry_type(session, group_id, ref: str):
    """The workspace's (or a built-in) entry type by slug or id, or None. A workspace's own type wins over the system
    type of the same slug, as the entry type repository has it."""
    from marvin.db.models.platform.entry_types import EntryTypes

    ref = str(ref or "")
    named = session.query(EntryTypes).filter(EntryTypes.slug == ref)
    found = named.filter(EntryTypes.group_id == group_id).first() or named.filter(EntryTypes.group_id.is_(None)).first()
    if found is None:
        try:
            found = session.get(EntryTypes, uuid.UUID(ref))
        except ValueError:
            return None
    return found if found is not None and found.group_id in (None, group_id) else None
