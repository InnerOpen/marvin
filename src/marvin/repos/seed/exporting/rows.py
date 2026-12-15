"""The shared way a workspace's rows are read."""


class RowExport:
    """The shared read of a workspace's rows of one model."""

    def _group_rows(self, model, order_col="slug"):
        """Fetch all rows of a group-scoped model for this workspace, ordered for stable output."""
        col = getattr(model, order_col, None)
        q = self.repos.session.query(model).filter(model.group_id == self.repos.group_id)
        return q.order_by(col).all() if col is not None else q.all()
