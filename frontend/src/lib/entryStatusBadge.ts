// How an entry's status shows in the List and Cards views: its words and its tone (the `.s-*` colours in global.css).

const BADGES: Record<string, { label: string; cls: string }> = {
  inbox: { label: "Inbox", cls: "s-inbox" },
  processing: { label: "Processing", cls: "s-processing" },
  draft: { label: "Draft", cls: "s-draft" },
  needs_review: { label: "Needs Review", cls: "s-review" },
  approved: { label: "Approved", cls: "s-approved" },
  published: { label: "Published", cls: "s-published" },
  archived: { label: "Archived", cls: "s-archived" },
  trashed: { label: "In Trash", cls: "s-archived" },
};

/** A status this build does not know is shown as it is, uncoloured. */
export const statusBadge = (status: string): { label: string; cls: string } => BADGES[status] ?? { label: status, cls: "s-default" };
