"""The shared way a bundle's rows are written."""

from typing import Any


class RowRestore:
    """The shared upsert: create a row or overwrite the one with the same natural key."""

    # ── Connections & config ────────────────────────────────────────────────────────────────────
    def _upsert(self, model, key_field: str, key_value, values: dict):
        """Find a group-scoped row by (group_id, key_field==key_value); create it, or update it when
        overwrite is on. Returns (row, skipped) where skipped is True only for an existing row left
        untouched. Commits."""
        existing = self.repos.session.query(model).filter(model.group_id == self.repos.group_id, getattr(model, key_field) == key_value).first()
        if existing:
            if not self._overwrite:
                return existing, True
            for k, v in values.items():
                setattr(existing, k, v)
            self.repos.session.commit()
            return existing, False
        row = model(session=self.repos.session, group_id=self.repos.group_id, **{key_field: key_value}, **values)
        self.repos.session.add(row)
        self.repos.session.commit()
        return row, False

    def _import_simple(self, model, key_field: str, rows: list[dict[str, Any]], build) -> int:
        """Upsert a list of rows keyed by `key_field`. `build(d)` maps a bundle dict to (key, values);
        return (None, _) to skip a row. Rolls back and logs per-row on error."""
        if not self.repos.group_id or not rows:
            return 0
        count = 0
        for d in rows:
            try:
                key, values = build(d)
                if key is None:
                    continue
                _, skipped = self._upsert(model, key_field, key, values)
                if not skipped:
                    count += 1
            except Exception as e:
                self.repos.session.rollback()
                self._fail(model.__tablename__, d.get("slug") or d.get("name"), e)
        return count

    def _record(self, kind: str, item: object, problem: object) -> None:
        """Keep something in the bundle that did not come back for the result's `errors` count and `failed` list."""
        self._failed.append({"kind": kind, "item": None if item is None else str(item), "problem": str(problem)[:200]})

    def _fail(self, kind: str, item: object, problem: object) -> None:
        """`_record`, and log it."""
        self._record(kind, item, problem)
        self.logger.error(f"Failed to import {kind} {item}: {problem}")

    def _reject(self, what: str, problem: object) -> None:
        """A bundle row a save would have refused: it is still restored (nothing is lost), but switched off."""
        self._failed.append({"kind": "rejected", "item": what, "problem": str(problem)[:200]})
        self.logger.error(f"Imported {what} switched off, it isn't valid: {problem}")
