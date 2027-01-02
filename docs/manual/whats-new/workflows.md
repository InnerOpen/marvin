# Workflows

A workflow (an "automation" in the API) is a trigger, optional conditions and up to ten ordered steps that run against your workspace content without code.

## What it does

- **Triggers** decide when the workflow runs. **Conditions** gate it. **Steps** (`actions`) run in order; each step's output becomes `$previous` and `$steps.<id>.output`, and a failing step stops the rest — then the workflow's **on-failure steps** (`on_failure`), if it has any, run on the same entry (see [When a step fails](#when-a-step-fails)).
- Runs are recorded (status `success`, `partial` or `failed`, per-step timing and output) and every run emits `automation_ran` or `automation_failed`, which `chained` and `on_error` triggers react to. These events and `automation_started` are about the workflow (`entity_type: automation`). They also name the triggering event's subject in `trigger_entity_type`, `trigger_entity_id` and `trigger_entity_label`: the entry, the incoming webhook, or the workflow a chained run follows. A manual or scheduled run has none. `automation_ran`'s message names each step and its outcome, for example "Automation 'send-issue' ran — webhook 'Buttondown: send issue' → 201". It lists three steps and counts the rest, and a query run's repeats collapse to one line with a count (`×12`). `automation_failed`'s message names the failing step and its error. Both carry the steps in `steps`. `automation_started` fires when a run begins (manual, scheduled, event-, webhook- or agent-started, query runs included) with the run's `execution_id`, which `automation_ran` / `automation_failed` repeat, so the admin's "is running…" toast becomes the result in place; it is deliberately not offered as a trigger, since reacting to runs starting would loop. Chains are bounded: an event at reaction depth 3 or more triggers nothing. A workflow never reacts to an event its own run caused (its entry step's `entry_updated`, its own `automation_ran`), or one a reaction to its run caused; other workflows still react to it, and a later, independent event triggers it as usual.
- **How each workflow is doing, at a glance.** Every card on the Workflows page shows its last run with a mark — **✓** succeeded, **✕** failed or partly failed — and, when any of its runs failed in the last 7 days, "· N failed this week" in red, even if the latest run went fine. Such a workflow also counts as **Needs attention** (the Status filter, `?status=attention`), with the reason on the card. The dashboard's "N workflow runs failed (7 days)" adds up those counts and links straight to that filter. The list API (`GET /api/automations`) returns the count as `failedRuns7d`.
- Steps run with the author's current workspace role (definer's rights): entry and emit-event steps need AUTHOR; task, webhook and integration steps need ADMIN; an AI operation needs its own minimum role. If the author is demoted or removed, steps above their new role fail.

### Trigger types

| `trigger.type` | Fires when | Extra keys |
|---|---|---|
| `event` | A listed workspace event occurs | `event` (name) |
| `manual` | You press **Run** or call `POST …/run` | It can ask for inputs when it runs — see [Run inputs](#run-inputs) |
| `schedule` | A scheduler task fires; saving upserts a `run_automation` task (`wf-<id>`), deleted again when the trigger changes | `schedule_type: "interval"`, `schedule_config: {"interval_seconds": n}` |
| `chained` | Another workflow finishes (`automation_ran`) | `automation`: slug/id, or `any` |
| `on_error` | Another workflow fails (`automation_failed`) | `automation` |
| `incoming_webhook` | An [incoming webhook](incoming-webhooks.md) receives a POST | `webhook`: slug, or `any` |
| `mcp` | An external MCP host calls the workflow's own tool, `marvin_wf_<slug>` (see [Settings](#settings)); **Run** also works | |

Event triggers accept only the curated catalog: Members (`member_added`, `member_role_changed` — the run reads the person as `${member.*}`: `id`, `username`, `name`, `email`, `role`; the event's `user_id` is the admin who did it), Entries (`entry_created`, `entry_updated`, `entry_published`, `entry_unpublished`, `entry_archived`, `entry_trashed`, `entry_restored`, `entry_deleted`, resource/tag/asset attach and detach), Collections, Assets, Resources, Forms (`form_submission_received`, `submission_surge_detected`, `form_*`), Entry types and Site (`site_deployment_started`, `_completed`, `_failed`; a trigger naming the old `site_build_*` names is saved as its `site_deployment_*` counterpart). Site events come from an **Emit event** step (usually a workflow on a host's deploy-notification webhook), so a second workflow can react to them — for example, tell someone when a deploy fails; reaction depth keeps such chains bounded. Your own [custom events](#custom-events) (`custom.<name>`) are offered under a **Custom** heading once registered. Under **Operations**: the platform reporting a failure or a shortfall — see [Answer a failure](#operational-events). Under **Social**: a new comment, reply or mention on a connected network — see [Start on a new comment](#new-comment-trigger).

### Custom events {#custom-events}

Marvin's catalog lists what Marvin itself sends. A workspace can add events of its own, named `custom.<name>`: a "milestone reached", a "kit shipped". Nothing in Marvin sends one but a workflow's **Emit event** step; everything else treats it like any other event.

**Register one** under **Settings → Automation → Custom events** (`/automation/custom-events`, workspace OWNER/ADMIN), or `PUT /api/groups/custom-events/{name}`. A name is `custom.` and a slug: it starts with a letter and uses lowercase letters, digits and underscores (40 characters at most). Give it an optional title and description and up to 12 **fields**, each a key and a simple type: `string`, `number`, `boolean` or `date`. A workspace can register 50. Registering an existing name replaces it. An event a workflow still starts on or sends can't be removed (the page says which workflows); what the Event Log recorded stays.

**Send it** with an Emit event step: `{"kind": "emit_event", "event": "custom.milestone", "payload": {"milestone": "Shipped", "badge": "First ${entry.title}"}, "message": "${entry.title} shipped"}`. The payload may name only the event's fields (a key it doesn't have fails the step, and the validator and the AI authoring guide say so first); each value is a template, then held to its field's type: `"12"` becomes the number 12 for a `number`, `"yes"` the boolean true, an ISO date or date and time the date; a value that doesn't fit fails the step, and an empty one is left out. The event is about the run's entry when there is one (`entity_id`, default `$event.entry_id`) and carries the workflow's reaction depth + 1. A dry run shows the resolved payload and sends nothing. An unregistered name is never sent.

**React to it.** A workflow can start on it: the editor's trigger list has a **Custom** heading, and the run reads `${event.payload.<field>}` (and `${entry.*}` when the event is about an entry). A workflow never wakes for an event its own run sent; another one does, which is how one workflow hands work to the next. Chains stop where every emitted event does: at reaction depth 3 the event is recorded but nothing reacts to it. Webhook, email and integration subscriptions name a custom event like any other (the pickers list it, with its fields): a webhook receives `eventType: "custom.milestone"` and `documentData: {eventName, payload, workspaceId}`, and an email template reads each field as `{{ field }}`. The Events pages show it under **Custom** with what sends and reacts to it, and `describe_event` explains it with its fields. Custom events are always recorded in the Event Log.

### Answer a failure (operational events) {#operational-events}

A workflow can start on the events that say something is failing or running short. They are listed under **Operations** in the trigger list:

| Event | Fields (`${event.<field>}`) |
|---|---|
| `webhook_delivery_failed` | `webhook_id`, `webhook_name`, `delivered_event_type`, `status_code`, `error_message`, `attempts` |
| `integration_attention_needed` / `integration_attention_resolved` | `integration_slug`, `integration_name`, `provider`, `provider_name`, `alert_id`, `code`, `error`, `count`, `reminder`, `title`, `summary` |
| `scheduled_task_failed` | `task_id`, `task_name`, `task_slug`, `task_type`, `error_message`, `consecutive_failures`, `transient` |
| `ai_budget_threshold_reached` / `ai_budget_exceeded` | `current_value`, `limit_value`, `percent`, `detail` |

`describe_event` and the AI authoring guide list the same fields. **Whose failure it is.** A workflow is never woken by a failure its own run caused: its Emit event step that a down webhook can't deliver, its AI call that crosses the budget, its integration step that makes a connection fail. That failure goes to the other workflows and to the usual alerts, but not back to the one that made it, so answering a failure can't start a loop. This also holds when the delivery runs after the workflow's run ended: the failed delivery is announced with the workflows that sent the event it carried, and those sit it out (a workflow that merely ran earlier in the same chain, without sending the event, still answers it). A failure nothing a workflow did caused wakes every workflow that answers it.

**Whose workspace.** A workflow runs in the workspace the event belongs to. A scheduled task that is the platform's own (the system tasks in Admin) has no workspace, so no workflow hears its failure (it shows under **Admin → Scheduled Tasks**). A workspace's own scheduled tasks do.

**A backup channel.** These events still reach **Settings → Automation → Notifications** (email to owners and admins, push, a chat connection) with no workflow involved, and a workflow that answers one and fails itself is reported there as a failed workflow. So a workflow is an addition to the alerts, never the only way to hear. A workflow runs on every event: for one that should act once per incident, look for an open task first (the Library's *Integration health companion* and *Webhook repair desk* do), or gate it with a condition such as `event.consecutive_failures` ≥ 2.

### Conditions and context

Operators: `eq`, `neq`, `contains`, `in` (a comma-separated string is accepted), `starts_with`, `exists` (`value: false` inverts), `changed`, `changed_from`, `changed_to`, and the number comparisons `gt`, `gte`, `lt`, `lte` (**is more than**, **is at least**, **is less than**, **is at most**: both sides read as numbers, typed-in text too; anything that isn't a number never matches). `longer_than` and `shorter_than` (**is longer than**, **is shorter than**, in characters) compare a text's length — or a list's item count — with a number; nothing there counts as length 0. A top-level list is AND; `{"all": […]}`, `{"any": […]}` and `{"not": …}` nest (the validator checks the conditions inside a group like any other). An unknown operator never matches. The `changed*` operators read `event.changed_fields`, `event.before` and `event.after` from an `entry_updated` event (and the publish, unpublish, archive, trash and restore events, which carry the same diff).

**A type's own field changing.** The diff covers `status`, `title` and `slug` and every changed field of the entry's type, as `data.<field>`: `entry.data.price` with `changed` is true when the price changed, `changed_from` / `changed_to` compare the old and new value, and `event.changed_fields` `contains` `data.price` says the same. The values are `${event.before.data.price}` and `${event.after.data.price}`. They are kept small, because an event outlives the edit (it goes to the Event Log and to webhooks): a number, yes/no or a short text (up to 160 characters) is carried as it is; a longer text such as a body, a list, an object, or a field whose name reads as a secret (`password`, `token`, `api_key`…) shows `‹elided›` — the field is still named in `changed_fields`, so “the body changed” works, but not what it said. An event names up to 100 changed fields and carries values for the first 25. The field picker offers `event.after.data.`, `event.before.data.` and `entry.data.`, and `describe_event` lists the diff fields.

The builder sends every value as text. `eq` and `neq` convert it to the type of the value being compared: `true`/`false` (also `yes`/`no`, `on`/`off`, `1`/`0`) against a checkbox, a number against a number field.

| Namespace | Contents |
|---|---|
| `event.*` | Every field of the event's data, plus `event_type`, `entry_id`, `entity_type`, `entity_id` (what the event is about), `webhook_slug`, `payload`, `changed_fields`, `before`, `after`, `user_id`. `entry_id` is set only when the event is about an entry. Forms: `event.submission_data.<field>`. |
| `entry.*` | `id`, `entry_type`, `status`, `title`, `slug`, `summary`, `data.<field>` (the entry type's fields), `metadata.<key>`, `image` (the featured image's public URL, or empty). Present for entry events and for every row of a query run. |
| `asset.*` | `id`, `slug`, `name`, `asset_type`, `mime_type`, `filename`, `file_size`, `description`, `tags`, `collections` (the slugs of the collections it is in, so a condition `asset.collections` **contains** `<slug>` keeps a workflow to one collection), `metadata.<key>`, `url` (its public URL, or empty), `trashed`, `derived_from` (the id of the asset it was made from — a [Process an image](#process-an-image) step's or an entry type's media derivative; empty for an original), `origin` (`upload`, `derived` or `generated`). Present for `asset_*` events and for every row of an asset query run. |
| `resource.*` | `id`, `slug`, `name`, `resource_type`, `description`, `tags`, `collections` (slugs), `metadata.<key>`, `url` (its link), `external_id`, `trashed`. Present for `resource_*` events and for every row of a resource query run. |
| `form_submission.*` | `id`, `form` (the form's name), `form_slug`, `data.<field>`, `status`, `submitted_at`, `flagged` (submission protection held it), `review_reasons`. Present for `form_submission_received` and for any run on an entry of a form (a submittable entry type) — see [Classify a form submission](#classify-a-form-submission). |
| `previous.*`, `steps.<id or index>.output.*` | Step outputs; usable in step inputs only, never in conditions. |

A numeric path segment indexes a list: `event.payload.items.0.id`.

Templates in step inputs: `$event.entry_id` or `${event.count}` alone keeps the value's type; `Summary: ${previous.summary}` embeds as text, so `${entry.image}` or `${entry.data.<field>}` can be handed to a webhook or integration. `${entry.url}` is the entry's page on the site (absolute when the Canonical URL is set, otherwise the site path; empty when its type has no page URL pattern). `${site.url}` is the workspace's Canonical URL (Settings → General), or empty when it isn't set — e.g. the base a newsletter integration makes an issue's relative links absolute against. A template can turn its value first with filters — `${path|url}` URL-encodes it for a share link's text or a query string (`https://bsky.app/intent/compose?text=${steps.post.output.text|url}`), `${entry.published_at|date:'%d %b %Y'}` formats a date — see [Filters](#filters). A member event's run reads the person as `${member.name}`, `${member.email}` and so on. An entry also carries the dates every entry has, whatever its type's fields: `${entry.published_at}`, `${entry.publish_at}` (scheduled), `${entry.expire_at}`, `${entry.created_at}` and `${entry.updated_at}` (UTC). `{{SLUG}}` secret refs resolve only in a configured webhook's headers, in a webhook step's `secret_ref`, in a **Call a web API** step's `headers` and `secret_ref`, and in a Run integration step's `args` (see below). Only a reference written in the step itself counts: a `{{SLUG}}` arriving in the run's data (a comment, a form message, an earlier step's answer) is sent as text. A workspace **Variable** (Settings → Variables) fills in anywhere a step takes text: write `{{SHOP_URL}}`, as the Variables page shows it, or `${vars.SHOP_URL}` (which takes [filters](#filters)) — in a Wait for approval step's question, an email, an agent's message, a request's body and so on. Only Variables: a Secret is never filled in this way, a Variable with the same name as a Secret is left to the Secret (in a header or an integration argument, as before), and a name with no Variable stays as written, which the editor's check points out before you save.

### Run on a query {#run-on-a-query-of-entries}

Tick **Run on a query** and pick what it runs over — **Entries**, **Assets** or **Resources** — to run the steps once per match instead of on the triggering item. The rest of this section is about entries; [assets and resources](#run-on-assets-or-resources) follow it.

For entries, the steps run the steps once per matching entry instead of on the triggering entry. This is how to bulk update entries: with a **Set fields** step (`set_data`) it changes the same fields on every entry the query matches. Each row gets the full `entry.*` context above, so a condition on `entry.data.<field>` works per row; conditions act as the query's WHERE clause. A run acts on at most **250** entries (`MAX_TARGET_ENTITIES`). **Preview matches** shows the true count and says when it is capped, so narrow the query itself (for example with **Fields equal**) rather than relying on conditions to filter a larger set.

The form fills a `target`, `{"entity": "entry", "query": {…}}`, using the same entry query as the agent's `find_entries` tool and bulk agent actions. Form labels map to keys: **Entry type** → `entry_type`, **Status** → `status`, **Title contains** → `text`, **In collection** → `collection`, **has images** / **has assets** / **has resources** → `has_images` / `has_assets` / `has_resources`, **Metadata equals** → `metadata`, **Fields equal** → `data`. **Edit as JSON** accepts every key:

| Key | Meaning |
|---|---|
| `entry_type` / `entry_types` | type slug(s); `-` and `_` spellings both match |
| `status` / `statuses` | the publish status (`inbox`, `draft`, `needs_review`, `approved`, `published`, `archived`, `trashed`). Any other value matches nothing; filter a type's own `status` field with `fields` or `where`. Entries in the [Trash](trash.md) match only a query that asks for `trashed`. |
| `text` (alias `query`) | title or slug contains (case-insensitive) |
| `tags`, `collection` / `collections` | any of these, by slug or name |
| `entries` | exactly these entries, by id or slug (one or a list) — the entry a field names: `{"entries": "${entry.data.project}"}`. The other way round, the entries whose field names this one, is `{"data": {"project": "${entry.slug}"}}` |
| `asset` / `resource` | linked to this asset / resource (id or slug): the entries that use a picture, or a supplier |
| `fields` (alias `data`), `metadata` | exact match, `{field_key: value}`; typed text matches checkbox and number values; an empty value matches nothing |
| `where` | `[{"field": key, "op": op, "value": v}]`, where `field` is a field key or `metadata.<key>`; ops `eq`, `neq`, `in`, `contains`, `exists`, `missing`, `gt`, `gte`, `lt`, `lte`. Comparisons read number-like text (`"$1,170"` → 1170). An unknown op makes the query match nothing (with a note), so a typo never widens the target. |
| `created_after` / `created_before`, `updated_…`, `published_…` | ISO dates or datetimes (UTC), or relative to the moment the run reads them: `-7d`, `-12h`, `-2w` (ago; `+3d` is ahead), `now`, `today` (midnight UTC). A date it can't read stops the query with a note instead of being ignored |
| `sort` | `{"by": <key>, "direction": "asc"}` (or `"desc"`); `by` is `title`, `created_at`, `updated_at`, `published_at`, `position` or a field key. A field sorts numerically when its values are number-like, empty values last. `position` is the order of the one `collection` the query names, as the site shows it (its order, then newest published). Default: newest created first. |

In `where` and `sort` a bare key is always the entry type's own field. `where` and sorting by a field read at most 5,000 entries. Query values may be `${event…}` templates, so a webhook payload can carry the query.

#### Run on assets or resources

With **Assets** or **Resources**, the target is `{"entity": "asset", "query": {…}}` (or `"resource"`) and each row gets `asset.*` / `resource.*` (see the context table above), so a condition on `asset.mime_type` or `resource.tags` works per row. The same 250-row cap applies. The steps that act on an item are **Move to Trash** and **Restore** (with **Acts on** left at *The current item*, a bare `trash` or `restore` step acts on each row); webhook and integration steps can read the row through templates such as `${asset.url}`. Other entry ops act on entries only, and `entity_query` always finds entries. Items in the Trash match only a query that asks for them (**in the Trash**, `trashed: true`), which makes "restore everything in the Trash" one query.

| Key | Meaning |
|---|---|
| `text` (alias `query`) | name or slug contains; an asset also by filename (**Name contains**) |
| `tags` | has any of these tags, by slug or name (**Tagged**, comma-separated) |
| `collection` / `collections` | in this collection / any of these (**In collection**) |
| `unattached` | `true`: used by no entry; `false`: used by at least one (**Used by an entry**). A version made from an original still in the library doesn't count as unattached (it goes with its original) unless the query asks for versions (`versions: true` or `source`) |
| `unused` | assets only: `true`: on no entry yet: attached to none (as `unattached`) and named by no entry's asset field either (an entry saved before asset fields attached what they name can hold an id it never attached); `false`: the rest. A guided setup's "pictures that have no entry yet" |
| `ids` | exactly these (ids or slugs; a list or comma-separated text), e.g. `{"ids": "${input.pictures}"}` for the pictures a guided setup's multi-select step handed its run. Present but empty matches nothing |
| `trashed` | `true`: only items in the Trash (**in the Trash**) |
| `entry` | attached to this entry (id or slug), in the entry's own order — a project's pictures or materials: `{"entry": "${entry.id}"}` |
| `role` | assets only: attached in this role (`hero`), to `entry` or, without it, to any entry |
| `exclude` | leave this one out (id or slug): "the others", e.g. `${asset.id}` in a run about that asset |
| `checksum` | assets only: exactly this file (its sha256) — `${asset.checksum}` finds an earlier upload of the same file |
| `created_after` / `created_before` | ISO dates or datetimes (UTC), or relative: `-7d`, `-12h`, `-2w`, `now`, `today` |
| `asset_type` / `asset_types` | assets only: `image`, `svg`, `document`, `video`, `audio`, `archive`, `other` (**Asset type**) |
| `mime_type` / `mime_types` | assets only: exact MIME type, e.g. `image/svg+xml` (**MIME type**) |
| `origin` / `origins` | assets only: `upload`, `derived` (made from another asset by a media step or recipe), `generated` (an image an integration made) |
| `decision` | assets only: what the person said when an approval step showed the picture — `approved`, `denied`, `expired`, `stale`, or `none` (never asked). See [A picture's decision stays with it](#a-pictures-decision-stays-with-it). |
| `versions` | assets only: `false` leaves out versions of an original still in the library; `true` keeps only versions; `all` keeps both (**Versions**). A workflow's asset target runs on **originals only** unless it sets `versions`, `source` or `origin: derived` — so a bulk job never makes copies of copies |
| `source` | assets only: the versions made from this asset (id or slug) |
| `resource_type` / `resource_types` | resources only: the resource's type, e.g. `supplier` (**Resource type**) |

An asset or resource query takes only these keys: no `where`, `sort`, `status`, `fields` or `metadata`. Saving a workflow whose target, or whose entry step's `entity_query`, has an unknown key or the wrong shape is refused with the path of each problem (`POST /api/automations/validate` lists them too). The [Workflow Library](https://github.com/InnerOpen/marvin/blob/develop/docs/workflow-library/catalogue.md) has worked examples: *Trash every unattached image*, *Restore all resources in the Trash* and *Post new uploads to a chat channel*.

### Make a call once (idempotency keys) {#idempotency}

A **webhook** or **integration** step can carry an `idempotency_key`, a template that names what makes this call the same call again: `handoff-${entry.id}`, `subscribe-${entry.data.email}`. The first call goes out and its output is kept. The same key at the same webhook (or integration action), in the same workflow, within the window calls nothing: the step is recorded as a success and its output is the first call's, so `${steps.<id>.output…}` reads what it read the first time, plus `idempotency: {key, duplicate: true, recorded_at}`.

- **The window** is `idempotency_window_hours`, 1 to 720, 24 by default. When it ends the next call goes out and a new window starts. The editor has both fields under the step ("Make this call once", "For how many hours").
- **A failed call doesn't count.** The step gives its key back, so a retry (an integration's retry resumes at the failed step with its own seed) or the next event makes the call. A call still in flight holds the key, so two duplicates racing deliver once; one a crashed worker never finished is open again after five minutes.
- **Different keys are different calls**, and so is the same key at another destination or in another workflow. An entry saved ten times with `handoff-${entry.id}` is handed off once a day, not once per save: put what changed into the key if a later change should go out.
- **A key that reads nothing** (`${entry.data.missing}`) fails the step instead of treating every call as one.
- **A dry run** shows `would: call` or `would: skip (duplicate)` with the key, and claims nothing; after a skip it hands the next step the output a real run would.
- Marvin keeps a hash of the key, the workflow, the destination and the output (up to 100,000 characters; a larger one is dropped, the call still counts). The scheduled **Prune Workflow Runs** task deletes keys whose window ended.

### Step kinds

| `kind` (builder label) | Fields | Behaviour |
|---|---|---|
| `entry` (Entry action) | `op` (`publish`, `unpublish`, `archive`, `trash`, `restore`, `add_to_collection`, `remove_from_collection`, `set_metadata`, `set_data`, `request_review`, `create`, `attach_asset`), `entity_id` (default `$event.entry_id`), `entity_slug`, `entity_query` (the query above; must match exactly one entry — with `if_none: skip`, no match ends the step quietly with output `{skipped: true, reason: "no matching entry"}` instead of failing it; more than one match still fails; in the builder, **By query (find exactly one)** with **If no entry matches, skip this step instead of failing the run**), `collection_slug`/`collection_id`, `metadata`, `data`, `reason` | Status ops emit the matching lifecycle event (`unpublish` returns the entry to `draft`; `restore` returns an archived entry to `draft` and a trashed one to the status it had, a published one as a draft). **Move to Trash** (`trash`) sends `entry_updated` and `entry_trashed`; an entry already in the Trash is skipped (`{skipped: true}`), so a target of "all entries" + `trash` can be run again safely. `trash` and `restore` also act on an asset or a resource: with no `entity_type` (**Acts on**: *The current item*) they act on each row of an asset or resource target, or on the asset/resource an `asset_*` / `resource_*` event is about; with `entity_type: "asset"` / `"resource"` they act on one named by `entity_slug` or `entity_id` (default `$event.asset_id` / `$event.resource_id`); they send only `asset_trashed` / `asset_restored` (or the resource events), and one already where the op would put it is skipped. No other op takes an `entity_type`. There is no op to delete forever or empty the Trash — see [Trash](trash.md). A publish the publish gate refuses (a missing required field, a placeholder link, a passed expiration date) fails the step with that reason. **Set metadata** (`set_metadata`) merges templated keys into the entry's metadata. **Set fields** (`set_data`) merges into the entry type's own fields, converts typed text to the field's type (true/false for a checkbox, a number for a number field) and validates against the schema, so an unknown select option fails the step. Both drop values that resolve empty and fail if nothing is left. **Send to review** (`request_review`) moves the entry to Needs review; its optional templated `reason` is added to the entry's `metadata.review_reasons` (once — a repeat isn't listed twice), and the review queue's entry cards show it beside a flagged submission's own reasons. **Create an entry** (`create`) makes a new one: `entry_type` (a slug), `title`, optional `data` (that type's fields, typed and validated as **Set fields** does) and `metadata`, `status` `draft` (default) or `inbox` — publishing is a following **Publish** step with `entity_id: ${steps.<id>.output.entry_id}`, which checks the type's publish rules. Templates work in every value. Its output is `{entry_id, slug, created}`; it sends `entry_created`, and the same event handled twice (same correlation id, workflow and step) finds the entry it made instead of making a second (`created: false`; the key is kept in the new entry's `metadata.automation_created`). |
| `webhook` (Call webhook) | `webhook_id` or raw `url`; `method` (raw URL only; default `POST`), `body`, `secret_ref`, `auth_scheme` (`Bearer` default, or `Token`) | A configured webhook's URL, method, `{{SLUG}}` headers and custom payload are used, with `${event…}` templates resolved. Timeout 15 s. A non-2xx response fails the step. Output: `status_code`, `ok`, `webhook_id`, `body` (parsed JSON or text). Deliveries appear in the webhook log. |
| `integration` (Run integration) | `integration` (the connection's slug from its card, not the provider's), `action` (the provider action key) — or `capability` instead: `notify` with `args` `title` and `body` sends through whatever message action that integration has (Slack's `send_message`, Apprise's `notify`), so one workflow works with either — `args` (templated). On a `capability` step `integration` may be a template, `${event.integration}`, so a run that starts on a [new comment](#new-comment-trigger) acts on the connection the comment came through | Runs one action of an enabled [integration](integrations.md) with its stored credentials; the provider's result is the step output. An action that requires approval runs only after a [Wait for approval](#wait-for-approval) step, and only when it was approved. An action that makes images (an `image.*` capability, such as OpenAI Images' **Generate image**) keeps each one as an asset — see [Generated images are kept](#generated-images-are-kept). A top-level arg whose whole value is `{{SLUG}}` is replaced by that workspace secret for the call only (the stored workflow keeps the reference); a secret that does not exist fails the step. A provider may give its error a stable code (Buttondown: `blocked`, `suppressed`, `spammy`, `unknown`), which on-failure steps read as `${error.code}`. An input the provider links to one of its read actions gets a searchable picker above the arguments (see [Pick a value from the service](integrations.md#pick-a-value-from-the-service)). `social.post` posts to social networks, and without an `integration` to every connected one — see [Post to social networks](#post-to-social-networks). |
| `approval` (Wait for approval) | `message` (what is asked; templates allowed), `detail` (the long part of the question, shown folded under it; templates allowed), `approvers` (`editor`, the default, or `admin`), `expires_in_hours` (1–720; default the workspace's **Approvals wait**, else 72), `choices`, `image`, `fields` (boxes to change before approving, e.g. a prompt), `redo`, `approved_when` | The run waits here for a person — see [Wait for approval](#wait-for-approval). |
| `agent` (Run an agent) | `agent` (a persona agent's slug), `message` (the job; templates allowed), `playbooks` (up to 3 published names), `max_steps` (1–15; default 8), `on_entry` (default true) | Hands a job to one of the workspace's agents and waits for its answer — see [Run an agent](#run-an-agent). |
| `collect` (Gather items) | `entity` (`entry`, `asset`, `resource`), `query` (a target's keys), `fields`, `limit` (default 25, at most 250) | Gathers a set into one output so the steps after it see them all — see [Gather items](#gather-items-many-one). |
| `wait` (Wait) | `for` (a span) or `until` (a date) with `offset` and `at` | Keeps the run and goes on later — see [Wait](#wait). |
| `repeat` (Repeat for each) | `for_each` (a list), `as` (the item's name), `steps` (1–5), `limit`, `on_item_error` | Runs its steps once for each item — see [Repeat for each](#repeat-for-each). |
| `parallel` (Parallel branches) | `branches` (2–5, each a `name` and `steps` 1–5), `join` (`all`, the default, or `any`), `on_branch_failure` (`fail`, the default, or `continue`) | Runs independent branches of steps and joins them — see [Parallel branches](#parallel-branches). |
| `fetch` (Check a web address) | `url` (+ `method` `GET`/`HEAD`, `find`) or `links` (a text, + `base`) | Reads a public web address, or checks the links in a text. A dead link is output, not a failure — see [Check a web address](#check-a-web-address). |
| `request` (Call a web API) | `url`, `method`, `query`, `headers`, `body` (+ `body_type`), `secret_ref` / `auth_scheme`, `retries`, `timeout_seconds`, `fail_on_error`, `idempotency_key` | Calls any web API and hands its answer to later steps; needs an admin's role — see [Call a web API](#call-a-web-api). |
| `schema_check` (Check against a schema) | `document`, `schema` or `schema_resource`; `fail_on_invalid`, `max_errors` | Holds a JSON document up against a JSON Schema and reports what doesn't fit. An invalid document is output, not a failure, unless `fail_on_invalid` — see [Check against a schema](#check-against-a-schema). |
| `email` (Email a member) | `to` (a member's id or email), `subject`, `body` (markdown), `heading`, `button_text` + `button_link`, `once_per` | Writes to a member of the workspace — never an outside address — in the workspace's email layout; sent once per event. See [Email a member](#email-a-member). |
| `alert` (Send an alert) | `title`, `level` (`info`, the default, `warning` or `error`), `message` (optional), `details` (optional: text, or a template to a list or an object — a line per item), `link` (optional: a page in the admin or a web address; default the workflow's runs), `idempotency_key` + `idempotency_window_hours` (send once) | Alerts the workspace's owners and admins. The level sets the bell's colour — a warning or an error stays until dismissed and shows under **Failures only** — and puts "Warning:" or "Error:" ahead of the title in an email or a chat. The bell shows the title and message, with the details under **More ▾**; Settings → Automation → Notifications sends it where **Sent by a workflow** alerts go (email, push, Slack or another connected channel), details included. All its text takes templates and `{{SLUG}}` Variables. **Send once**: the same key from this workflow within the window (default 24 hours, at most 720) sends nothing. It records a `workflow_alert` event (the Events log keeps its details in full); a dry run shows the alert and where it would go, and sends nothing. |
| `metric` (Record a metric) | `op` (`record`, the default, `add` or `read`), `metric`, `value`, `variant`, `subject`, `unit`, `window` (`day`/`week`/`month` or `2026-10-18` / `2026-W42` / `2026-10`), `at`; for a read `window_from`, `window_to`, `limit` | Records a number as an observation for a metric, variant and window — or adds to a count, or reads observations back. Recording again replaces the number; adding raises it, once for each event; a dry run writes nothing. Observations, not conclusions — see [Record a metric](#record-a-metric). |
| `snapshot` (Save or restore a version) | `op` (`capture`, the default, or `restore`), `label`, `snapshot` (an id), `parts`, `entity_id`/`entity_slug` | Keeps a version of an entry and puts it back — see [Save and restore a version](#save-and-restore-a-version). |
| `record` (Read or change a person's record) | `op` (`read`, `update` or `attach_file`), `record`, `type`; for update `data`; for attach_file `field`, `source` or `image_b64` + `content_type`, `name` | Reads, changes or attaches a private file to a site person's own record, for the person whose action started the run, and nobody else. Needs an ADMIN author — see [A person's own records](#a-persons-own-records). |
| `delete_entries` (Delete entries in bulk) | `query` (an entry query), `mode` (`preview`, the default, `trash` or `permanent`), `confirm_total`, `description` | Counts what the query selects by type (preview), then moves it to the Trash or deletes it for good in one job, with one `entries_bulk_deleted`. A delete needs `confirm_total`, the preview step's total; deleting for good needs an ADMIN author and an approval for admins before it. See [Trash: Bulk delete](trash.md). |
| `create_entries_from_template` (Create entries from a template) | `entry_type`, `template` (one of the type's templates), `assets` (ids or slugs, or a template naming a list), `mode` (`preview`, the default, or `create`), `replace`, `confirm_total` | One entry per picture: the preview answers each row (title from the picture's name, the values set); create makes them as Inbox drafts with the picture set and attached, and fills an entry a picture already has instead. `confirm_total` is the preview step's `todo`. AUTHOR (EDITOR when it fills). One `entry_template_applied`. See [Entry templates](entry-templates.md). |
| `apply_template` (Apply a template) | `entry_type`, `template`, `entries` (ids or slugs, or a template), `mode` (`preview` or `apply`), `replace`, `confirm_total` | Fills existing entries: empty values only unless `replace`; tags and collections added, status kept; approved, published and archived entries left alone. EDITOR author. One `entry_template_applied`. |
| `apply_picture_preset` (Treat pictures with a preset) | `entry_type`, `preset` (one of the type's picture presets) or `template` (one that names a preset), `assets` or `entries` (ids or slugs, or a template naming a list, e.g. a guided setup's picks), `role`, `mode` (`preview`, the default, or `apply`), `confirm_total` | Each original makes one new picture (crop, size, grade and format in one pass), kept as its version and reused by a re-run; originals are never changed and no `asset_uploaded` is sent. With `entries` the treated picture takes the original's place (the role, featured by default, and the template's asset field). `confirm_total` is the preview's `todo`; output `treated` (original → treated id) and `ids`. AUTHOR (EDITOR for entries). See [Entry templates](entry-templates.md#picture-presets). |
| `automation_result` (Record an automation result) | `status`, `integration`, `remote_id`, `entry_id`, `target`, `message`, `finished_at` | Reports back on work handed to another system: settles that hand-off's result, or keeps the report as a new one. See [Record an automation result](#record-an-automation-result). |
| `media` (Process an image) | `op` (`resize`, `crop`, `convert`, `grade`, `inspect`, `palette`), `source`, the op's own fields, `attach_as` | Makes a new image from an image, or reads one — no AI or provider needed. See [Process an image](#process-an-image). |
| `operation` (AI operation) | `op` (AI operation slug), `input`, `entity_type`, `entity_id`/`entity_slug`, `write_back` | Offered only when AI is enabled and the **Workflows** invocation source is on. **Write the result back to the entry** (`write_back: true`) follows the workspace approval mode: the result is applied or staged as a suggestion, and the output's `_write_back` says which (`applied` or `staged`). On an asset or resource the step sees the item (an image asset's picture, for an operation that looks at images) and `write_back` is a map of output keys to the item's fields, for example `{"alt_text": "alt_text"}`: an asset takes `alt_text`, `description`, `name`, `tags` or `metadata.<key>`, a resource `description`, `name`, `tags` or `metadata.<key>`. It follows the same approval mode, and needs a workflow author who is an EDITOR or above (else `_write_back` is `not_permitted`). The workspace's AI limits apply: over the daily request or monthly cost limit the step fails, and the per-request token cap bounds the call (see [Agents and Ask → Usage and limits](agents-and-ask.md#usage-and-limits)). |
| `handler` (Run task) | `task`, `config` | Allowlist: `request_site_rebuild`, `publish_scheduled_entries`, `unpublish_expired_entries`, `ai_reindex_embeddings`, `resync_smart_collections`, `media_enrich`. `request_site_rebuild` queues a coalesced rebuild (see [Operations → Site rebuilds](../operations.md#site-rebuilds)). |
| `emit_event` (Emit event) | `event`, `entity_id` (default `$event.entry_id`); for custom events `payload`, `message`; for site events `message`, `error`, `site_url`, `deployment_id` (templated) | An entry event (`entry_*`) is re-emitted for the entry in context, at depth + 1. A site event (`site_deployment_started` / `_completed` / `_failed`; the old names `site_build_*` emit the same events) needs no entry: it records the build or deploy with the given message (default "Site deploy failed" and so on), failure reason and site URL, and shows as an activity toast. For a site event the builder adds message, failure-reason and site-URL inputs; `deployment_id` is set through **Edit as JSON**. A workspace's own `custom.<name>` event (see [Custom events](#custom-events)) takes `payload` (its registered fields, values templated), an optional `message` and an optional `entity_id` (the entry it is about; default `$event.entry_id`, none if the run has no entry). Other events are refused. |

Only the first 10 steps run — or the workspace's **Steps per workflow** (Settings → General, 1–25) — and the validator warns when there are more.

### Run a step only when… (if/else)

Any step can carry `when`: conditions in the same shape and with the same operators as the workflow's own
**Conditions**, checked just before that step runs. Besides the event and the entry they can read what earlier steps
returned, `steps.<id>.output.<key>` and `previous.<key>`. When they don't hold, the step is **skipped**: shown with a
`–` in the run's steps (not a failure), the run goes on, and a later reference to that step's output reads as nothing.
Two steps with opposite `when`s make an if/else:

```json
{"kind": "webhook", "id": "stock", "webhook_id": "<stock checker webhook uuid>"},
{"kind": "entry", "op": "set_metadata", "metadata": {"availability": "in stock"},
 "when": {"field": "steps.stock.output.body.in_stock", "op": "eq", "value": true}},
{"kind": "entry", "op": "request_review", "reason": "Out of stock",
 "when": {"not": {"field": "steps.stock.output.body.in_stock", "op": "eq", "value": true}}}
```

A dry run shows each skipped step with the verdict of its conditions. The editor warns when a `when` reads a step
that hasn't run by then. In the guided editor, open **Only run this step when…** under a step: the same condition rows
as the workflow's own (a grouped condition, `any` or `not`, is edited as JSON there).

### Your own AI instructions (custom AI step)

An **AI operation** step can run **Custom prompt** instead of a built-in operation: your instructions, and the answer
fields you want back. In JSON it is `"op": "custom"` with:

| Key | What it is |
| --- | --- |
| `prompt` | The instructions (up to 8,000 characters). `${entry.title}` and other templates are filled in when it runs. |
| `output_schema` | The answer as a JSON Schema object, for example `{"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}` (1–20 properties). The guided editor builds it from **Answer fields**: a name, a kind (text, number, whole number, yes/no, list of text) and what it's for. |
| `see` | What the AI gets besides the instructions: `item` (the entry, asset or resource it runs on; the default), `attachments` (an entry's attached assets and linked resources), `images` (the pictures: an image asset, or an entry's attached images; needs a model that can see images), `persona` (the workspace persona and tone). |
| `write_back` | Optional, a map from answer field to where it goes: on an entry `summary`, `tags` or `metadata.<key>`; on an asset `alt_text`, `description`, `name`, `tags`, `metadata.<key>`; on a resource `description`, `name`, `tags`, `metadata.<key>`. It follows the approval mode (applied, or staged as a suggestion). An entry's title, status and typed fields are never written this way; to fill a field, add a **Set fields** step reading `${steps.<id>.output.<name>}`. |

The answer is checked against the answer fields. If it doesn't match, the AI is told what was wrong and asked once
more (both calls count against the AI budget); a second miss fails the step. Give the step an `id` and later steps read
the answer as `${steps.<id>.output.<name>}`, including in a `when`. The material the AI is given is marked as data: text
in an entry that reads like instructions is not followed. A dry run shows the instructions with their templates filled
in, and calls nothing.

```json
{"kind": "operation", "id": "ask", "op": "custom",
 "prompt": "Write one open question readers of “${entry.title}” could discuss.",
 "output_schema": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]},
 "write_back": {"question": "metadata.discussion_question"}}
```

Workflow Library recipes that use it: **Community question**, **Marvin margin notes**, **Soundtrack brief**,
**Resource attachment notes** and **Asset attachment social kit**.

### Classify a form submission {#classify-a-form-submission}

A workflow that starts on `form_submission_received` (or runs on an entry of a form) reads the submission as
`${form_submission.*}` — what the visitor sent, as the public form saved it. An **AI operation** step with
`op: "classify-form-submission"` finds that submission itself (no `entity_type` or `entity_id` needed; name
`entity_id` to classify another) and answers `category`, `confidence`, `is_spam`, `sentiment`, `tags` and
`action_required`. Give the step an `id` and read the answer as `${steps.<id>.output.<key>}`, in a `when` or in
later steps. `input.categories` is the list to choose from (default inquiry, support, feedback, other).

```json
{"kind": "operation", "id": "sort", "op": "classify-form-submission", "input": {"categories": ["lead", "support", "press"]}}
```

A dry run asks no AI: the step previews with a stand-in for each text answer (`‹AI answer: category›`) and the steps
after it preview as they will run. The submission's text goes to the workspace's AI provider; submissions that
submission protection already flagged are best left out with a condition on `event.flagged`.

Workflow Library recipe: **Form submission sorter**.

### Save and restore a version {#save-and-restore-a-version}

Entries had a history of *what happened* but no record of *what they looked like*. A **Save or restore a version** step
(`kind: "snapshot"`) keeps one, and puts it back later:

```json
{"kind": "snapshot", "id": "save", "label": "before the rewrite"}
{"kind": "snapshot", "op": "restore", "snapshot": "${steps.save.output.snapshot_id}"}
```

**Capture** (the default) keeps the entry's title, summary, description, fields, metadata, status, its collections and
which assets are attached (references — the files aren't copied). Smart collections, tags and linked resources aren't
kept. Output: `snapshot_id`, `label`, `created`. An entry whose latest version is already identical gets that one back
(`created: false`), so a run repeated for the same entry adds nothing; an entry keeps its **latest 20** versions and the
oldest go first. They are removed with the entry.

**Restore** puts `snapshot` back on its entry; left out, the entry's latest (or the latest with `label`) is used.
`parts` says what comes back: `content` (title, summary, description, fields, metadata — metadata whole, except the
Trash record), `collections` (added to the ones it was in, removed from the others), `assets` (the links it had are made
again in their role, the ones added since are detached; an asset that has been trashed or deleted since is listed as
`missing`). The default is those three. **`status` is only restored when you list it**: restoring content never publishes
or unpublishes an entry by itself, and a status that would publish goes through the same publish checks as any edit. It
never moves an entry into or out of the Trash (an entry in the Trash must be restored from there first). Restoring runs
through the entry service, so the usual events go out at the next reaction depth (`entry_updated`, collection and asset
link events, a status change's own) and other workflows see them. A restore that would change nothing writes nothing;
output: `restored`, `changed`, and what changed by part.

A dry run previews the same difference (`would`: `capture` | `reuse`, or `restore` | `leave`) and writes nothing; when the
snapshot comes from an earlier step that only previewed, there is no id yet and it says so. Both ops need the workflow
author to be at least an AUTHOR, like any entry step. A typical use: capture before an AI rewrite, and restore in an
`on_failure` step.

**API**, for a person: `GET`/`POST /entries/{id}/snapshots` (list; keep one, `{"label": …}`),
`GET …/snapshots/{snapshot_id}/diff?parts=…` (what a restore would change), `POST …/snapshots/{snapshot_id}/restore`
(`{"parts": […]}`) and `DELETE …/snapshots/{snapshot_id}`. AUTHOR and above, on entries the caller may change (an AUTHOR:
their own until approved or published). There is no snapshot list on the entry page yet; use the API or a workflow.

### Record an automation result {#record-an-automation-result}

When a connection's action [hands work off](automation-results.md#recorded) (starts a run in another system), Marvin keeps one result for it, in flight, without a step. When the other side reports back (usually a workflow that starts on an [incoming webhook](incoming-webhooks.md)), a **Record an automation result** step (`kind: "automation_result"`) settles it:

```json
{"kind": "automation_result", "integration": "n8n", "status": "${event.payload.status}",
 "remote_id": "${event.payload.execution_id}", "entry_id": "${event.payload.marvin.entry_id}",
 "message": "${event.payload.message}", "finished_at": "${event.payload.finished_at}"}
```

- `status` (required) is **the other system's own word** (`success`, `error`, `waiting`, a template is fine). The connection named in `integration` turns it into Marvin's **in flight**, **succeeded** or **failed**, so the workflow stays free of that system's vocabulary. A word the connection does not know leaves the result in flight with the word in its message. With no `integration`, the connection that installed the incoming webhook the run answers reads the word (so a plugin's report-back workflow names none, whatever its connection is called), else the connection of the result the report finds; failing both, only Marvin's own three words are understood.
- Which result: the one with `remote_id` (the run's id on the other side; on that connection when `integration` is given), else **the newest one still in flight** for `entry_id` (default: the triggering entry) and `integration`. A report that matches neither is **kept as a new result** (with `target`, what it was about) rather than dropped. An `entry_id` that is not an entry of this workspace is left off.
- `message` and `finished_at` (ISO 8601 or epoch seconds; default: now) are kept on the result. Reporting a failure again after someone dismissed it brings it back as needing a look.

Output: `result_id`, `status` (Marvin's), `matched` (`remote_id`, `entry` or `none`) and `created`. A dry run says what it would do (`would`: `settle` or `record`) and writes nothing. It needs the workflow author to be at least an AUTHOR, like an entry step. The workflow editor has a form for it.

### A person's own records {#a-persons-own-records}

The records people keep on a [site](../site-users.md) are private to them. A **Read or change a person's record** step
(`kind: "record"`) lets a workflow work on them, but only for **the person whose action started the run**. Only a run
started by `app_record_saved`, `app_record_deleted` or `app_file_uploaded` has one:

- a site account: the account the event names (`event.app_account_id`);
- a workspace member signed in to the site: the member whose own record or file the event is about.

Any other run (manual, scheduled, an incoming webhook, an entry event, a form, or another event even when a person's action
set it off) has no person, and the step refuses it before it reads anything. So does a run for an account that has since
been disabled or deleted, or for someone who is no longer a member. No step field names the person. A draft with a record step on any other trigger is refused, and the
editor warns about it.

```json
{"kind": "record", "op": "read", "id": "request"}
{"kind": "record", "op": "update", "data": {"status": "in progress", "notes": "${steps.brief.output.text}"}}
{"kind": "record", "op": "attach_file", "source": "${steps.edit.output.images.0.asset.id}", "field": "picture"}
```

- `record`: the record's id (a template is fine). Left out, it is the record the event is about (`app_record_saved`). On
  `app_record_deleted` and `app_file_uploaded`, name one. `type`: a record type's slug; a record of another type is not found.
- **`read`** gives `record_id`, `type`, `data` (the fields), `created_at` and `updated_at`: `${steps.request.output.data.notes}`.
- **`update`** merges `data` over the record's fields: a key you give replaces that field, the others stay. The result is
  checked exactly as the website checks a change: the type's fields and their kinds (an unknown key is refused), the record's
  size and the person's space, and file fields only take the person's own files. A refused change leaves the record as it
  was. A value that comes out empty (nothing, `""`, an empty list or object) is left out, so the step never clears a field
  or deletes a person's files. Output: `record_id`, `data`, `changed` (the
  keys that changed; none, and nothing is written).
- **`attach_file`** keeps a copy of a picture as one of the person's **private files** and names it in `field`, one of the
  type's `asset` or `asset-list` fields. An `asset` field takes it in place of the file it had (that one is deleted, as on the
  website). An `asset-list` field adds it. The picture is `source`: an asset an earlier step of this run made, such as an
  `image.edit` result (an id, a slug or a template, e.g. `${steps.edit.output.images.0.asset.id}`). Any other asset (an
  upload, an Ask or Playbook file, one another run made, or one a record's field names) is "Asset not found". Or it is `image_b64` (base64, or a `data:` address) from an earlier step, with `content_type`.
  `name` is the file's name (default: the asset's). The same rules as an upload apply: the type must take files of that
  kind (`ownership.files`), within its size, the person's file space and the 500-file limit. A type that takes no files is
  refused. The step never turns files on. The bytes are copied to the server's private folder (`DATA_DIR/app_private`),
  never to the public asset storage, and only the person can download them (`GET /my/files/{id}`). **The original asset
  stays where it is, public as before: the step does not delete, move or hide it.** The same bytes attached to the same
  field again are kept once (`created: false`). Output: `file_id`, `name`, `size_bytes`, `content_type`, `record_id`, `field`.

Another person's record (another account, another workspace, a made-up id, or a template that comes out as one of those)
is "Record not found", the website's own answer, for every op. The file and the record change are saved together: if
anything fails after the bytes are written, neither is kept and the bytes are removed. Nothing the step does makes a record
or a file public, and it sends no `app_record_saved`, so it never starts a workflow again.

The person stays the same through a [Wait for approval](#wait-for-approval) step, whoever decides: a run can wait for an
approval and then change the record. A dry run finds the record, checks the change or the file (kind, size, space) and
writes nothing. A dry-run read lists the field names only, not their values. An admin's dry run against a logged event
(`event_id`) previews as that event's person: field names and refusals, never values. The workflow's author must be an
ADMIN or OWNER.

**Where a person's data can end up.** Like every step's output, what a `read` or an `update` returns (the record's
fields) is kept in the run's details, which only Admins and Owners can open. Once the author puts it in a later step, it
goes wherever that step sends it: an approval's message or details (seen by the Editors who decide), an AI prompt, an
email, a webhook or an integration. **Deleting a person's account or data ("Delete my account and everything I own",
`DELETE /me`) does not remove the copies that workflow step outputs, parked runs and AI run logs already hold.** Read only
what the workflow needs, and pass on only what it must.

**Example: a request that waits for an approval, edits a picture and keeps it privately on the request.** A person saves a
`techpack-request` record. The workflow starts on `app_record_saved` for that person, writes the image prompt, waits for an
Approval card, edits the picture, and keeps the result on their request:

```json
{"trigger": {"type": "event", "event": "app_record_saved"},
 "conditions": [{"field": "event.record_type", "op": "eq", "value": "techpack-request"}],
 "actions": [
   {"kind": "record", "op": "read", "id": "request"},
   {"kind": "operation", "op": "custom", "id": "brief", "see": [], "prompt": "Write an image prompt for: ${steps.request.output.data.notes}",
    "output_schema": {"type": "object", "properties": {"prompt": {"type": "string"}}, "required": ["prompt"]}},
   {"kind": "approval", "id": "ok", "message": "Make this picture? ${steps.brief.output.prompt}"},
   {"kind": "integration", "id": "edit", "capability": "image.edit", "source": "techpack-base",
    "args": {"prompt": "${steps.brief.output.prompt}"}, "when": {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}},
   {"kind": "record", "op": "attach_file", "source": "${steps.edit.output.images.0.asset.id}", "field": "picture",
    "when": {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}}
 ]}
```

`techpack-base` stands for a picture of the workspace's to start from. The edited picture is kept as an asset, as every
`image.edit` result is; the person's request gets its private copy, and their site shows it from their own records.

### Run inputs

A manual workflow can ask for what it needs when it runs: **Ask when it runs** under the trigger (`trigger.inputs`).
Each input has a `name` (steps read it as `${input.<name>}`), a `label`, a `type` and whether it's `required`:

| type | The Run form shows | Notes |
|---|---|---|
| `text` | a text box | up to 2,000 characters |
| `textarea` | a several-line box | a written brief (a sound, a scene, a picture to make): up to 20,000 characters, line breaks kept |
| `number` | a number box | `"3"` arrives as 3 |
| `choice` | a list of `options` | anything else is refused — the list is the only choices |
| `entry` | the entry's slug or id | the run works on that entry: `${entry.*}`, entry steps and a step's `see: ["item"]`, as if the entry had triggered it (one per workflow) |
| `asset` | the asset's slug, id or link | a file in this workspace's library to work from (audio to transcribe, a picture to refer to): the asset's page link or its public link also work. `${input.<name>}` is the asset's **id**; a trashed asset or one from another workspace is refused |

**Run** opens a small form with them; the API takes them in the body (`POST /api/automations/{id}/run` with
`{"inputs": {"piece": "brass-lantern", "remix": "a haiku"}}`), and the agent's `run_workflow` tool takes `inputs`
(`list_workflows` shows each workflow's). A missing required input, an unknown name or a value that doesn't fit is
refused (400) with what to fix; a default fills an empty one. A dry run fills a missing one with a stand-in
(`‹name›`). The Workflow Library's **Surprise remix button** asks for an entry and one of the remixes you set up.

The schedule trigger can also be set **At set times (cron)** in the editor — an expression (`0 9 * * 1`, Mondays at
9:00) and a time zone; before, the editor only offered "every N minutes/hours/days" and re-saved a cron schedule as daily.

### Using one step's result in another

Give a step an **id** (the box next to its kind) and later steps read its result as `${steps.<id>.output.<key>}`.
Under each step the editor shows the keys it gives, ready to copy — `${steps.week.output.text}` for a Gather items step
with id `week`, `${steps.story.output.headline}` for an AI step whose answer has a `headline`. In **Only run this step
when…** write the same path without `${ }`: `steps.week.output.count`. Steps are numbered in the order they run.

In a dry run an AI step isn't asked, so its answer is a stand-in (`‹AI answer: title›`), and a value read from a step
that only previewed (an image not yet made) shows where it comes from — the steps after them preview as they will run.

**Set metadata** and **Set fields** save nothing when the values are already there: no "last updated" change and no
`entry_updated`, so a weekly check that finds the same answer leaves the entry alone.

### Filters {#filters}

A template can turn its value before it's used: `${path|filter}`. Filters chain left to right, and some take arguments
after a colon, separated by commas; quote an argument that holds a comma, a colon or a bar. Saving a workflow with a
filter that doesn't exist (or the wrong number of arguments) is refused.

| Filter | Gives |
|---|---|
| `default:x` | `x` when the value is missing or empty |
| `upper`, `lower`, `capitalize`, `title`, `trim` | the text in that case, or without the spaces at its ends |
| `truncate:n` (+ an ending) | at most `n` characters, ending on a whole word with … |
| `replace:old,new` | every `old` replaced by `new` |
| `slug` | a-url-slug |
| `strip_html`, `escape`, `markdown` | plain text from HTML; text safe inside HTML; markdown made into HTML (as emails do) |
| `url` | URL-encoded, for a link's text or a query string |
| `join` (+ a separator), `split` (+ a separator), `first`, `last`, `length` | a list as text (`, ` by default), text as a list (at `,`), a list's first or last item, how many |
| `date` (+ a format, + a timezone) | a date (ISO text, a date or epoch seconds) formatted with strftime codes, `%Y-%m-%d` by default, or `iso` |
| `round` (+ decimals) | a number rounded (to a whole number by default) |
| `json`, `base64`, `sha256`, `md5` | the value as JSON text, base64-encoded, or hashed (hex) |

```text
${entry.published_at|date:'%d %b %Y, %H:%M',Europe/Madrid}   → 19 Oct 2026, 23:30
${entry.title|truncate:60|default:'Untitled'}
${entry.tags|join:' · '}                                    → leather · repair
${member.email|lower|trim|md5}                              → a Gravatar id
```

A filter never fails a run: a `date` given something that isn't a date, or a `round` given a word, passes the value
through unchanged.

### Gather items (many → one)

A workflow runs once per item — the trigger's, or each row of a query run. A **Gather items** step (`collect`) is the
other direction: it runs a query and hands the whole set to the steps after it, under any trigger. That makes a weekly
digest from the week's articles, a contact sheet from a series, a report over a project's notes.

**Linked items.** A query can follow links from the run's entry: `entries` (the entry a field names), `data` (the
entries whose field names this one), `asset` / `resource` (the entries using one), an asset or resource query's `entry`
(what this entry holds, in its order), and `collection` with sort `position` (a series in its own order). A key whose
template resolved to nothing matches nothing, never everything.

- `entity` and `query` are a target's (see [Run on a query](#run-on-a-query-of-entries)); values may be templates and
  dates may be relative (`"published_after": "-7d"`). An asset query leaves versions out unless it asks, as a target
  does. `limit` caps the rows (default 25, at most 250); `total` still counts every match.
- **Output:** `rows` — each the facts a run binds as `${entry.*}` / `${asset.*}` / `${resource.*}` (an entry's id,
  type, status, title, slug, summary, url, image and published_at; an asset's id, name, slug, url, size, alt text,
  tags and origin; a resource's id, name, type, url, description and tags), plus any extra `fields` paths
  (`data.body`, `metadata.price`) — `count`, `total`, and `text`: one line per row (title or name, summary or size,
  link) with each extra field under it, ready for a custom AI step's prompt (`${steps.<id>.output.text}`).
- `only_invalid: true` (entries) keeps only the entries that break their type's current rules, each with its `problem`
  ("Field 'price': Required field is missing or null") — after an entry type's fields change, the ones to fix.
- A **render** step's `images` can take `${steps.<id>.output.rows}` whole: the `grid` (contact sheet) and
  `moodboard` templates draw up to 48 pictures; an entry row stands for its main picture, labelled with its title.
- It only reads, so a dry run runs it too. Put `when` on the steps after it (`steps.<id>.output.count` **is more
  than** 0) to skip an empty week.

```json
{"kind": "collect", "id": "week", "entity": "entry",
 "query": {"entry_type": "article", "status": "published", "published_after": "-7d"}, "fields": ["data.body"]},
{"kind": "operation", "id": "issue", "op": "custom",
 "prompt": "Write this week's newsletter from these articles:\n${steps.week.output.text}",
 "output_schema": {"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}}, "required": ["title", "body"]},
 "when": {"field": "steps.week.output.count", "op": "gt", "value": 0}}
```

### Check a web address

A **Check a web address** step (`fetch`) reads the web for a workflow, through the same guarded client integrations use:
public addresses only (a private or local one is refused, also after a redirect), 10 seconds, 2 MB.

- **`url`** — one address (templates allowed: `${resource.url}`). Output: `status`, `ok` (2xx/3xx), `content_type`,
  `title` (a page's), `text` (the first 20,000 characters) and `json` (an API's answer). `find` takes words to look for
  on the page, ignoring case — `found` lists the ones there (`"find": "sold out"`, then **Only run this step when**
  `steps.<id>.output.found.0` exists). `method: HEAD` asks only whether it answers.
- **`links`** — a text (`${entry.data.body}`): its links (markdown, HTML or bare; relative ones against `base`, default
  the site URL), up to 50, checked a few at a time. Output: `checked`, `broken` (`[{url, status, error}]`),
  `broken_count` and `text` (one line per broken link). Broken means no answer, 404, 410 or a 5xx; 401, 403 and 429 are
  servers refusing robots, so they don't count.
- No answer is `status: 0` with an `error` — output, never a failed step, so a `when` decides what happens. A dry run
  doesn't fetch.

```json
{"kind": "fetch", "id": "links", "links": "${entry.data.body}"},
{"kind": "integration", "integration": "alerts", "capability": "notify",
 "args": {"title": "Broken links in ${entry.title}", "body": "${steps.links.output.text}"},
 "when": {"field": "steps.links.output.broken_count", "op": "gt", "value": 0}}
```

### Call a web API

A **Call a web API** step (`request`) sends a request to any public web API and gives its answer to the steps after it:
a record added in Airtable, a subscriber added to Mailchimp or MailerLite, a short link made. **Check a
web address** only reads; this one sends, so it needs an admin's role, like a webhook step.

- **`url`** and **`method`** — `GET` (default), `POST`, `PUT`, `PATCH`, `DELETE` or `HEAD`. **`query`** — fields added
  to the address, URL-encoded (`{"q": "${entry.title}"}`).
- **`headers`** — templates allowed, and `{{SLUG}}` resolves to a workspace secret or variable, so a key is never typed
  into the workflow (saving one that holds a credential typed in is refused). **`secret_ref`** — a secret sent as
  `Authorization: <auth_scheme> <secret>`: `Bearer` by default, `Token` for APIs that want it, `Basic` for a
  `user:password` secret (encoded for you).
- **`body`** — sent as JSON by default; `body_type: form` sends a form's fields, `body_type: text` sends it as it is. A
  `GET` or `HEAD` takes no body: use `query`.
- Output: `status`, `ok` (2xx), `content_type`, `headers` (names in lower case), `json` (when the answer is JSON), `text`
  (the first 20,000 characters) and `url`. A later step reads `${steps.<id>.output.json.id}`.
- An answer that isn't 2xx fails the step with what the server said, unless `fail_on_error: false`: then it is output,
  and a `when` on `steps.<id>.output.ok` decides. `retries` (0–3) repeats a call that met a network blip, a 429 or a 5xx,
  after 1, 2 and 4 seconds; `timeout_seconds` (default 15, at most 60).
- Public addresses only, through the same guarded client integrations use (a private or local one is refused, also
  after a redirect); answers over 2 MB are refused. An `idempotency_key` makes the call once, as on a webhook step (see
  [Make a call once](#idempotency)). A dry run shows the request, credentials masked, and sends nothing.

An Airtable row for each published entry (an Airtable personal access token kept as the secret `AIRTABLE_TOKEN`; the
base and table ids are part of the address):

```json
{"kind": "request", "id": "row", "method": "POST",
 "url": "https://api.airtable.com/v0/appXXXXXXXXXXXXXX/Published",
 "secret_ref": "AIRTABLE_TOKEN",
 "body": {"fields": {"Title": "${entry.title}", "Date": "${entry.published_at|date:'%Y-%m-%d'}", "Link": "${entry.url}"}},
 "retries": 2, "idempotency_key": "airtable-${entry.id}"}
```

`{{SLUG}}` resolves in `headers` and `secret_ref` only, not in the address. An API whose tokens expire within the hour
(Google's OAuth tokens) needs an integration instead.

### Check against a schema

A **Check against a schema** step (`schema_check`) holds a JSON document up against a [JSON Schema](https://json-schema.org)
and reports what doesn't fit — an agent's capability document, an API's answer, a story an AI wrote.

- **`document`** — what to check: usually a Check a web address step's parsed answer (`${steps.page.output.json}`), or
  any template (an entry's field, a run input). Text holding a JSON object or array is read as JSON; any other text is
  checked as the text itself. Documents over 100 KB are reported, not checked.
- **`schema`** — the schema, written inline (Draft 2020-12 unless it says otherwise; `format` isn't asserted, so use a
  `pattern`; a `$ref` can point only inside the schema, nothing is fetched) — or **`schema_resource`**: a resource (id or
  slug) whose metadata holds the schema under `schema` (an object or its JSON text), so several workflows share one. A
  malformed inline schema is refused when you write the workflow, in the editor and in the validator; a schema that
  arrives by template or resource and can't be used fails the step.
- Output: `valid`, `errors` (`[{path, message}]`, in path order; `$.agents[0].name` names the place), `error_count`,
  `truncated` and `text` (one line per problem, for a note or an AI prompt). `max_errors` (default 20, at most 50) bounds
  how many are listed; a long message is cut at 300 characters.
- A document that doesn't fit — or that never arrived — is output, never a failed step, so a `when` on `valid` decides
  what happens. Set **Stop the run when the document doesn't fit** (`fail_on_invalid`) to fail the run instead.
- A dry run checks a document it has; when an earlier step didn't really run (a fetch, an AI answer) there is nothing to
  judge and `valid` is empty.

```json
{"kind": "fetch", "id": "page", "url": "${entry.data.capabilities_url}"},
{"kind": "schema_check", "id": "check", "document": "${steps.page.output.json}",
 "schema": {"type": "object", "required": ["name", "url"], "properties": {"name": {"type": "string"}}}},
{"kind": "entry", "op": "request_review", "reason": "Doesn't fit the schema:\n${steps.check.output.text}",
 "when": {"field": "steps.check.output.valid", "op": "eq", "value": false}}
```

It checks the shape of a document, not what the document says: it can't run an agent or follow links between passages.
Two Library recipes use it: **Agent directory intake** (a submitted capability document is fetched and checked) and
**Choose your own adventure** (an AI writes a branching story as nested passages; the schema holds every branch to a
choice or an ending before it is drafted).

### Email a member {#email-a-member}

An **Email a member** step (`email`) writes to one person in the workspace: a welcome, a heads-up that something of theirs
was published, a note to the owner an entry names. It needs an SMTP profile (Settings → Email), the platform's or the
workspace's; with none the step fails and says so.

- **`to`** — the person, by user id or by the email address on their account: `${member.id}` or `${member.email}` on a
  member event, an entry field that holds an address, a Gather items row. They must be a **member of this workspace**: an
  outside address, someone who is only in another workspace, or a typed-in word fails the step and nothing is sent (the
  message is the same for "no such person" and "elsewhere", so a workflow can't be used to learn who has an account). The
  email goes to the address on their account. A fixed outside recipient is still an email subscription's `specific`
  recipient (Settings → Email).
- **`subject`** and **`body`** — templates; the body is markdown (headings, bold, italic, links, bare addresses) and any
  HTML in it is shown as text. It is set in the workspace's email layout (its own template file, else Marvin's), which
  names the workspace; **`heading`** (default the subject) titles the layout, and **`button_text`** + **`button_link`** (an
  `http(s)` address; left out when the link resolves to nothing) add its button. `${site.url}` is the public site and
  `${site.app_url}` where the admin app lives (the configured `FRONTEND_URL`).
- **Links for a role** — give each kind of member its own step with *Only run this step when…* on `member.role` (the New
  member welcome recipe sends writers a button to the workspace and readers one to the site).
- **Sent once.** The step records each send (by event, step and person) before it sends: the same event handled twice, a
  retry of the run or a re-run sends nothing the second time (the output says `sent: false, skipped: true`). **`once_per`**
  (a template such as `welcome:${member.id}`) widens that — this step writes to that person once, whatever the event. A
  send the mail server refuses fails the step and gives the record back, so a retry sends it. A manual run has no event, so
  without `once_per` it sends every time.
- Needs an admin author, like a webhook or integration step; a demoted author's step fails closed. Put an
  [approval](#wait-for-approval) step before it to have a person agree to each send.
- A **dry run** resolves the person, renders the email (`body_html`) and says whether it would go (`would_send`: false when it
  was already sent, or the workspace can't send mail) — it sends nothing and records nothing. Output: `sent`, `to`, `name`,
  `role`, `subject`.

```json
{"kind": "email", "id": "welcome", "to": "${member.id}", "subject": "Welcome to the Studio",
 "body": "Hi ${member.name},\n\nYou joined as **${member.role}**.",
 "button_text": "Open the workspace", "button_link": "${site.app_url}",
 "once_per": "welcome:${member.id}", "when": {"field": "member.role", "op": "neq", "value": "VIEWER"}}
```

The **New member welcome** Library recipe is this step on `member_added`.

### Record a metric

A **Record a metric** step (`metric`) notes a number down against a **metric**, a **variant** and a **window**, so a workflow can keep a plain log of results — clicks on two versions of a post, followers each week — and a person can read it later. It records **observations, not conclusions**: nothing here compares variants, tests significance or says what caused a number. The list says what was recorded, and the reading is yours.

- **`metric`** — a name: lowercase letters, digits, `-` and `_` (up to 64 characters), e.g. `clicks`.
- **`value`** — a number, usually a template (`${input.clicks}`, an earlier step's output). `1,204` is read as 1204. Something that isn't a number fails the step, naming it. With `op: "add"` it is optional and means 1 (see below).
- **`variant`** and **`subject`** — optional labels (up to 100 characters; templates allowed): `a` / `b`, and what the numbers are about (an entry's slug, a campaign). Both are part of the key.
- **`window`** — which stretch of time the number belongs to. **`day`** (the default), **`week`** (Monday to Sunday, ISO weeks: `2026-W42`) or **`month`** mean the one the run falls in, worked out in the **workspace's time zone** (Settings → Site), so a run at 11:30 pm New York time on the 31st is still that month's, whatever UTC says; **`at`** points at another date to take it from (`${entry.published_at}`). Or name it outright: `2026-10-18`, `2026-W42` or `2026-10` (a template may give it).
- **`unit`** (optional) — what the number counts, up to 16 characters. These are shown formatted: **`cents`** and **`dollars`** as US money (`11261` cents reads `$112.61`), **`percent`** (`12.5%`), **`ratio`** (`0.125` reads `12.5%`), **`seconds`**, **`minutes`** and **`hours`** as a duration (`3725` seconds reads `1h 2m`), **`bytes`** as a size (`1536000` reads `1.5 MB`) and **`count`** as a whole number with separators (`35,413`). Any other text follows the number (`12 kg`); the step's Unit box suggests the formatted ones. Left out, a row keeps the unit it already has, and naming one on an existing row changes it even when the number is the same. The dashboard's **Metrics** panel and the Metrics page use it; a metric whose rows name different units is shown as *mixed units* and is not added up.
- **The dashboard shows a Metrics panel** (editors and above, hidden when nothing has been recorded): each metric with how many observations it has, all of its values added up, and the same for windows that started in the last 30 days, counted from today in the workspace's time zone.
- **One observation per metric, variant, subject and window.** **`op: "record"`** (the default) **replaces the value** — a run repeated for the same window, a retry, a scheduled check that reads the same number twice never double-counts, and an unchanged number saves nothing. Use it for a total you already have ("clicks so far", "followers today"). To count things as they happen, use **`op: "add"`** (below).
- Output: `recorded`, `created`, `changed`, `metric`, `variant`, `subject`, `window`, `value` and `previous_value` (empty when new). A **dry run** resolves everything and says what it would do (`would`: `create`, `change` or `leave`) and writes nothing; with no number yet (an AI answer that wasn't asked for) it previews without one.

With **`op: "add"`** the step **counts**: it raises the window's number by `value` — 1 when you leave `value` out, a negative number to count down. A workflow that records 1 for each signup shows how many signups there were that week, where `record` would show 1. Same `metric`, `variant`, `subject`, `window` and `at` as a record. **Each event is counted once**: the step claims a key made of the run's event, the workflow and the step (in `metric_contributions`, in the same transaction as the new number), so the same event handled twice — a re-delivery, a retry, a run of the same trigger again — adds nothing the second time, while a different event adds again; inside a repeat each item counts once. A write that fails leaves no claim behind, so a retry can still count. Each manual run is its own event. Clearing a window on the Metrics page starts its count over. Output: `value` (the window's new total), `previous_value` (0 for a new window), `added`, `window`, `changed`, plus `created`, `metric`, `variant`, `subject` and `counted` (`false`, with `skipped`, when the event was already added). A **dry run** says `would: "add"` with the previous and new value and writes and claims nothing (`would: "leave"` when this event is already counted).

With **`op: "read"`** the step lists observations back: `metric`, optionally one `variant` / `subject` and a range `window_from` to `window_to` (any window form; a window counts when it starts inside the range), up to `limit` (default 50, at most 250). Output: `rows` (`[{metric, variant, subject, window, value}]`, newest window first), `count`, `total` and `text` — a plain list headed "Observations, not conclusions:" for a note or a prompt. A filter that resolves to nothing fails the step rather than widening the report. Reading changes nothing, so a dry run runs it.

```json
{"kind": "metric", "id": "a", "metric": "clicks", "value": "${input.a_clicks}", "variant": "a", "subject": "${entry.slug}", "window": "week"},
{"kind": "metric", "id": "report", "op": "read", "metric": "clicks", "subject": "${entry.slug}"}
```

Counting signups, one per member added:

```json
{"kind": "metric", "op": "add", "metric": "signups", "window": "week"}
```

**Where they are listed.** **Settings → Automation → Metrics** (`/automation/metrics`; editors and above) shows each metric as a table of windows by variant — plain numbers — and every observation below it; an owner or admin can remove one (a workflow that records that window again writes it afresh). Through the API: `GET /api/groups/metrics` (the metrics, with how many observations and the first and last window), `GET /api/groups/metrics/observations?metric=&variant=&subject=&window_from=&window_to=&limit=&offset=` (editors and above; `variant=` empty means observations with no variant; `422` for a window that isn't a day, week or month) and `DELETE /api/groups/metrics/observations/{id}` (admins). A workspace keeps at most 50,000 observations. They are a deliberate record: no scheduled task trims them (remove the ones you don't want). The Library's **Social experiment log** recipe uses it.

### Process an image

A **Process an image** step (`media`) works on one picture (JPEG, PNG or WebP; anything else fails the step with "not
an image Marvin can process"). It needs no AI and no integration, and costs nothing — except a subject crop, which asks
the workspace's AI model where the subject is.

**Which picture** (`source`): by default the asset the run is about (`${asset.id}`: an `asset_*` event's, or each row of
an asset query run). It can also be an asset's id or slug, the URL it is served at (`${entry.image}` — the entry's
main picture — or `${asset.url}`), `${steps.<id>.output.asset.id}` to work on what an earlier step made, or
`role:<role>` — the run's entry's picture in that role (`role:hero`). A URL that isn't one of the workspace's own
assets is refused; a media step never fetches the web.

| `op` | Fields | Result |
|---|---|---|
| `resize` | `width` and/or `height`; `fit` `inside` (default: the whole picture within the box) or `cover` (fills `width` × `height` exactly, trimming from the centre) | A new asset. Never scales up: a smaller picture keeps its size. |
| `crop` | `aspect` (`1:1`, `4:5`, `16:9`…), `focus` `center` (default), `subject`, or a fixed point `x,y` (0 to 1 from the left and from the top: `0.5,0.3` keeps the upper middle) | A new asset: the largest window of that shape, as near the point as the picture allows. `subject` asks a vision model where the main subject is and centres the window on it; without one (AI off for workflows, no model that sees images, the budget reached) it crops from the centre, and the output's `focus_used` and `focus_note` say so. The vision call is logged and costed in AI usage like any workflow AI step, and made once per picture per run: a run's square, portrait and landscape crops of one picture share it. |
| `convert` | `format` `jpeg`, `png` or `webp` | A new asset in that format (JPEG puts transparency on white). |
| `grade` | `preset`: `rustic-warm`, `warm`, `cool`, `muted`, or one of the workspace's own media presets; and/or the free settings `brightness`, `contrast`, `saturation` (0 to 3; 1 leaves it as it is, 1.1 is 10% more), `warmth` (0.5 to 1.5; above 1 warmer) and `vignette` (0 to 1: how much the corners darken) | A new asset with that colour grade. Settings go over the preset's; a setting at "as it is" is left out, so it never makes a second copy of the same picture. |
| `inspect` | — | `width`, `height`, `orientation` (`landscape`, `portrait`, `square`), `aspect` (width ÷ height), `sharpness`, `mime_type`, `file_size`. Nothing is written. |
| `palette` | `colors` (1–16, default 5) | `colors`: the main colours as `#rrggbb`, most common first. Nothing is written. |
| `render` | `template` (a built-in one) or `html` (your own), `fields`, `images`, `width` / `height` | A new image drawn from an HTML/CSS template — see [Render a template](#render-a-template). |

`format` and `quality` (1–100, default 90) re-encode the result of any op that makes a picture.

- **Originals are never changed.** The new asset is in the Assets library like any other, with its lineage in its
  metadata: `derived_from` (the source asset), `derivation` (the op and its settings), the workflow, the step and the
  event's correlation id. Its page says **Made from** the source.
- **Made once.** The new asset is named after its source, the op and its settings (`harbour--resize-1a2b3c4d`), so a
  re-run, a retry or the same event twice reuses it (`reused: true`) instead of making a copy. One you moved to the
  Trash isn't brought back: the step fails until it is restored or deleted.
- **Output:** `asset` (`id`, `slug`, `name`, `url`, `width`, `height`, `mime_type`), `source_id`, `reused`.
- **Tag it** (`tags`, templates allowed) tags the new asset — the same picture made again keeps its tags.
- **Attach as** (`attach_as`) links the new asset to the run's entry in that role (`asset_attached_to_entry`, which now
  carries the `role`). It needs a run about an entry — an entry event, `asset_attached_to_entry`, or an entry query —
  or **On entry** (`attach_to`): an entry id or slug, such as one this run just created
  (`${steps.draft.output.entry_id}`), so a scheduled run can attach a card to the post it drafted.
- **No loops:** a new picture made here sends no `asset_uploaded`, so an "image added → resize" workflow doesn't
  trigger itself. A condition `asset.derived_from` **exists** `false` keeps a workflow to originals.
- **Sharpness** is the variance of a Laplacian on a downscaled grey copy: blurry pictures score low (often under
  100), crisp ones in the hundreds or more. Compare it with **is less than** in **Only run this step when…**.
- A dry run reports what each step would make (`would_create` or `would_reuse`) and writes nothing; `inspect` and
  `palette` run, since they only read.

```json
{"kind": "media", "id": "q", "op": "inspect"},
{"kind": "entry", "op": "request_review", "reason": "The picture looks blurry",
 "when": {"field": "steps.q.output.sharpness", "op": "lt", "value": 60}}
```

### Documents and privacy

Four more **Process an image** ops work on PDFs and on what a picture shows. Each new picture is a version of its
source, made once — the same rules as above.

| op | Takes | Gives |
|---|---|---|
| `extract_text` | a PDF or a picture; `ocr` (`auto`, `never`) | `text` (pages marked `[page N]`), `pages` (`page`, `text`, `method`: `pdf` or `vision`), `page_count`, `read_with_ai`, and `note` when pages were skipped. A PDF's own text is read free; a scanned page (one with almost no text) or a picture is read by the workspace's vision model — one AI call each, up to 20 pages, logged in **AI Executions** as `read-text`. `ocr: never` keeps it to the PDF's text. |
| `pages` | a PDF; `page` (default 1), `count` (1–10), `width` (default 1200), `format` (default WebP) | `asset` (the first), `assets` (each with its `page`), `page_count`. Each page is a picture saved as a version of the PDF; `attach_as` attaches every one in that role. An entry links an asset once, so for a cover in another role, make it at another size. |
| `find_sensitive` | a picture; `find` (`face`, `plate`, `text`; default all) | `regions` (`kind`, `box` as fractions of the picture), `count`. One vision call (`find-sensitive`), once per picture per run. Nothing is written. |
| `redact` | a picture; `boxes` (`${steps.<id>.output.regions}`, or `[[x, y, w, h]]`) — or, without them, it asks as `find_sensitive` does; `find` | a copy with each region pixelated in large blocks and softened, so nothing readable survives: `asset`, `count`, `regions`. With nothing to blur it makes nothing (`count: 0`). |

| `zip` | `files` (a gather step's rows — an entry brings the files attached to it — or assets), `name` | a ZIP asset: each entry a folder with its files and `entry.json` (its facts), loose assets under `files/`, and `manifest.json` listing everything. Files in the Trash are left out; past the upload size cap the rest are skipped and listed. The same files and facts make the same ZIP once. |

| `watermark` | a picture; `text` (templates allowed, e.g. `© ${site.url}`) and/or `logo` (an asset — a transparent PNG works best); `position` (`bottom-right` — the default — `bottom-left`, `top-right`, `top-left`, `center`, or `tiled`: repeated diagonally across the picture, so it can't be cropped away); `opacity` (default 60); `size` (the mark's width as a percent of the picture's, default 25) | a watermarked copy as a version of the picture: `asset`. Text is white with a soft shadow, readable on light and dark pictures. Free and local; the same picture and settings make it once. |

A **render** can be printed instead of photographed: `format: "pdf"` turns the page into a PDF whose pages are width ×
height (A4 is 794 × 1123), the content flowing onto as many pages as it needs. The printable **guide** template (title,
intro, a body whose blank lines start paragraphs, `## ` headings, `- ` lists and `1. ` steps, and pictures at the end) is
a PDF by default.

PDFs are read and rendered in a separate, time-limited process (`MEDIA_PDF_TIMEOUT_SECONDS`, default 60, and a memory
cap), as renders run Chromium: a damaged or hostile PDF fails its step with the reason — it can't crash or hang the
server. Ask's **read a file** goes through the same reader.

Without a vision model, reading a picture or finding what to blur fails the step with the reason; a PDF's own text and
its pages need none. The Workflow Library's **OCR notebook**, **Document preview factory**, **Privacy crop desk**, **Archive
packager**, **Workshop field guide**, **Watermark new pictures** and **Watermark a set of pictures** use them.

### Render a template

The `render` op draws a new image from an HTML/CSS template filled with text and pictures — a quote card, a poster,
a trading card — and saves it as an asset like any other made image (lineage, made once, **Attach as**, **Tag it**).

- **Built-in templates** (`template`), each with its own size, text fields and pictures (* needed):

  | Template | Size | Text | Pictures |
  |---|---|---|---|
  | `card` | 1080×1350 | title*, text, footer, accent | image |
  | `quote` | 1080×1080 | quote*, attribution, source, accent | background |
  | `poster` (retro) | 1200×1800 | title*, subtitle, tagline, year, footer | image* |
  | `trading-card` | 750×1050 | title*, subtitle, stats (one `Label: value` per line), text, number, accent | image* |
  | `meme` | 1080×1080 | top, bottom | image* |
  | `side-by-side` | 1600×900 | title, left_label, right_label | left*, right* |
  | `comic-4` | 1200×1400 | title, caption1*–caption4*, footer | panel1–panel4 |
  | `newspaper` | 1200×1600 | masthead*, date, headline*, deck, body* (paragraphs split by a blank line), banner | image |
  | `grid` (contact sheet) | 1600×1600 | title, footer | tiles* (a list) |
  | `moodboard` | 1600×1200 | title, notes, colors (hex codes, comma-separated, or a palette step's list) | tiles* (a list) |

- **Your own** (`html` instead of `template`): HTML and CSS using `{{ fields.<name> }}` for text and
  `{{ images.<name> }}` as an image URL (e.g. `background-image: url('{{ images.photo }}')`), at `width` × `height`
  (1080×1080 by default). It is a sandboxed Jinja template: text is escaped, and a name you use but don't fill fails
  the step. Use `vw` / `vh` units to scale with the size.
- **Text** (`fields`) takes templates (`${entry.title}`, `${steps.<id>.output.<key>}`); a built-in template's
  needed text that resolves to empty fails the step, and a name it doesn't have is refused.
- **Pictures** (`images`) are named like **Which picture**: an asset id or slug, `${steps.<id>.output.asset.id}`, or
  `role:<role>`. An optional picture by role that the entry doesn't have is left out (the template does without
  it); a needed one fails the step. The first picture is the one the new asset is **Made from**; without pictures it
  counts as generated.
- **Locked down:** the page runs no script and loads nothing from the network — not even a font or an image from a
  URL; pictures are inlined from your assets and fonts are the server's (Lato, Open Sans, DejaVu, Liberation, Noto
  Color Emoji). Up to 4000 px a side.
- Rendering takes about half a second and costs nothing. It needs the server's headless Chromium
  (`chromium-headless-shell`, in the Marvin image); without it a render step fails saying so. A dry run fills the
  template in (so a missing field shows) without drawing it.

```json
{"kind": "media", "id": "card", "op": "render", "template": "quote",
 "fields": {"quote": "${steps.pick.output.quote}", "attribution": "Grace Martin Franklin"},
 "images": {"background": "role:hero"}, "attach_as": "quote-card"}
```

### Generated images are kept

A **Run integration** step whose action makes images (an `image.*` capability — OpenAI Images' **Generate image**)
keeps each picture as an asset before the result reaches the run: the output's `images` become
`[{"asset": {"id", "slug", "url", …}}]` (an edit or upscale action's single image becomes `asset`). The asset is named
after the step's `name` argument, else "<workflow> — <entry title>", and records how it was made: `generated_by`
(`<provider>.<action>`), the whole `prompt`, the `model`, the entry it was made for, and the run (and, after an
approval, who approved it and whether they changed the prompt: see [Wait for approval](#wait-for-approval)). Its page says so in one
line — **Generated by … (model) · for the entry … · by the workflow …** — with the entry and the workflow linked, and
the same ids in its File Metadata link there too. A picture returned as a
link is fetched through Marvin's guarded client (public hosts only, 20 MB at most); the upload size and type limits
apply. **Attach as** (`attach_as`) on the step links the pictures to the run's entry in that role, and `tags` tags them. Because the run now
carries references instead of image data, it can wait for approval *after* generating ("use this cover?") and be
retried. The same event handled twice keeps one set of pictures.

**Editing a picture.** An action that changes a picture it's given (`image.edit` — OpenAI Images' **Edit an image**,
v0.3.0) takes the step's **Picture to edit** (`source`: an asset id or slug, `${asset.id}`, `${entry.image}`,
`role:hero` or an earlier step's `${steps.<id>.output.asset.id}`, as a media step's). Marvin passes the picture as
`image_b64` / `image_mime` for that call only — it's never in the step's output or the image's lineage — and keeps
the result as a *version* of the picture: made from it, `edited:<provider>.<action>`, the prompt recorded. OpenAI Images'
edit takes `prompt`, `background` (`auto`, `transparent`, `opaque`) and `fidelity` (`high` keeps the picture's details).
The Workflow Library's **Background remover**, **Product scene studio** and **Seasonal variation** use it; each asks an
editor first (a paid edit). `source` on an action that doesn't work on pictures is refused.

**Any image generator.** A step can name the capability instead of one provider's action:
`{"kind": "integration", "integration": "<slug>", "capability": "image.generate", "args": {"prompt": …, "count": 1}, "attach_as": "hero"}`
runs the generate action of whichever image connection it names (OpenAI Images today). `"capability": "image.edit"` does the
same for an edit, with the step's `source` and `references` as for a named action (`image.upscale` too, for a connection that
offers it). A connection whose generate or edit action asks for approval (OpenAI Images does) runs it after a
[Wait for approval](#wait-for-approval) step, as a named action does; the draft check says so when the approval step is missing. The Workflow Library's **Create an image for this
entry** is this shape, and **Suggest an image for new entries** writes the prompt it reads.

### Wait

A **Wait** step (`wait`) keeps the run and goes on later, from the next step:

- `for` — a while: `30m`, `12h`, `3d`, `2w`.
- `until` — a moment: a date (`2026-11-08`) or a date and time, usually a template (`${entry.data.event_date}`);
  `offset` moves it (`-7d` a week before, `+1d` a day after) and, for a date, `at` is the time of day (default
  `09:00`). It's read in the workspace's time zone (Settings → Site), and the offset is counted on the calendar: a week
  before 09:00 is 09:00, whatever the clocks did in between.

While it waits the run shows **waiting** under **Runs** (the step says until when). A sweep every minute picks it up
when its time comes and runs the steps after it in a new run, with the entry as it is by then; they read
`${steps.<id>.output.waited_until}` and `resumed_at`. A run's inputs and the earlier steps' outputs are kept. A moment
already past doesn't wait: the run goes on at once and the step's output says `late: true` — put **Only run this step
when…** `steps.<id>.output.late` is not `true` on what shouldn't happen late. If the entry goes to the Trash, or the
workflow is switched off or its steps change while it waits, the run stops there (**cancelled**, with the reason);
switching the workflow off is how to stop a waiting run. A wait is at most a year; a dry run shows `would_wait_until`.
The Workflow Library's **Event countdown** drafts reminders a week and a day before an event.

**Editing while runs wait.** A waiting run goes on with the workflow *as it is then*: a changed prompt, voice or field
applies, and a step added or removed before the Wait step doesn't move it (the step is found by its id). Only
switching the workflow off, removing the Wait step itself, or the entry going to the Trash cancels a waiting run — and
then `automation_failed` says why, so an admin alert or an `on_error` workflow can react.

**Cancelling a wait.** Under **Runs**, a run parked at a Wait step has a **Cancel** button (admins): it stops there —
the steps after the wait never run, what ran before it stays, and the run's status becomes `cancelled`
(`POST …/executions/{id}/cancel`; 409 when the run isn't waiting at a Wait step — one waiting for an approval is
decided on Automation → Approvals).

### Repeat for each

A **Repeat for each** step (`repeat`) runs a few steps once for each item of a list — usually what a
[Gather items](#gather-items-many-one) step found:

```json
{"kind": "repeat", "id": "credit", "for_each": "${steps.people.output.rows}", "as": "person",
 "steps": [
   {"kind": "operation", "id": "note", "op": "custom", "prompt": "Write a short thank-you to ${person.title}…", "output_schema": {…}},
   {"kind": "entry", "op": "create", "entry_type": "article", "title": "Thanks, ${person.title}", "data": {"body": "${steps.note.output.body}"}}
 ]}
```

- **The item** is `${<as>.*}` (`as`, default `item`; it can't take a name a run already reads, such as `entry` or
  `steps`), and its place is `${each.index}` (from 0), `${each.number}` (from 1) and `${each.count}`.
- **`for_each`** is a list (a gathered `rows`, a list in an earlier step's output), one object, or comma-separated
  text (`"a, b, c"`). Nothing there: the step runs no items and succeeds.
- **Inner steps** (1–5) read each other's output for the same item as `${steps.<id>.output}`, and each may have its own
  **Only run this step when…** (`when`, read per item). Nothing of one item carries into the next, and after the
  repeat the item is gone again. A wait, an approval or another repeat can't go inside — put an approval before it.
- **A create inside** makes one entry per item, keyed on the item's id (or its place), so the same event handled twice
  makes none again, in whatever order the list comes.
- **At most `limit` items** (default and maximum 25); past it, the output says how many were `left_out`.
- **A failing item** (`on_item_error`): `stop` (the default) fails the step with which item and step failed, and items
  done before it stay done; `continue` notes it and goes on — the step fails only if every item did.
- **Output:** `count`, `done`, `failed`, `results` (per item, each inner step's output by id), `errors`
  (`{index, step, error}`).
- **In the guided builder**, choose **Repeat for each**: **For each** (the list), **Call each one** (the item's name),
  **At most** and **If one fails**, then the steps to repeat (indented, lettered a, b, c — **+ Add a step to repeat**,
  up to 5). An Entry action inside usually targets the item: **Target entry → By id** with `${person.id}`.

### Run an agent {#run-an-agent}

A **Run an agent** step (`agent`) hands a job to one of the workspace's [agents](agents-and-ask.md) and waits for its answer, so a workflow can do what a one-shot AI step can't: follow the agent's [Playbooks](playbooks.md), look things up across several tool calls, and leave drafts for a person:

```json
{ "kind": "agent", "id": "social", "agent": "writer",
  "message": "Draft a Bluesky post and a Mastodon post for ${entry.title} (${entry.url}).",
  "playbooks": ["social-post"], "max_steps": 8 }
```

- **It works alone, within its own permissions.** The agent gets only the tools its own permission matrix (Settings → AI → Agents) sets to **Allow**, at the role of the workflow's author, like an agent run from an MCP client. A tool set to **Ask first** or **Off** isn't offered, because nobody can approve a call in the middle of a run. So an agent that should save drafts needs **Entries: author** set to **Allow** for it; the editor warns when it isn't. Put a **Wait for approval** step after the agent step to gate anything that goes public.
- **Playbooks.** The agent's own always-load Playbooks are in its instructions, as in any run. `playbooks` adds up to three more, loaded in full for this run (published, and not [manual-only](playbooks.md#manual-only)). The run's Playbooks are listed on the run.
- **Write the text itself.** `compose_entry` and `revise_entry` hand the writing to Marvin's own AI, which never loads Playbooks, so an agent that follows a Playbook and then calls them loses the Playbook's voice. Tell the agent in the message to write the text itself and save it with `create_draft` or `update_draft`; the step adds the same reminder to the agent's instructions, and the two Library recipes below say it in their messages. The tools aren't removed from the agent.
- **`on_entry`** (default on) tells the agent which entry the run is about (its id, slug, type, status and link) after your message. Turn it off for a run with no entry.
- **Output** for later steps: `${steps.<id>.output.answer}` (the agent's text), `.entries` (the entries it saved or changed: `id`, `title`, `status`, `url`, `reviewLink`), `.playbooks` (the names it used), `.stopped` (`complete`, `max_steps` when it used its `max_steps` tool calls and had to answer with what it had, or `refused` when a call needed an approval nobody could give). The run also keeps `execution_id`, `tokens` and `cost_usd`. In the run detail the step shows the answer, the drafts with links, the Playbooks used, the tokens and cost, and a link to the AI execution (**Settings → AI → Executions**, trigger `automation`); the agent's thread is not shown in Ask.
- **Drafts only.** What an agent writes is a draft, an inbox entry or a staged change; publishing isn't an agent tool.
- **Guards.** The workspace's AI budget is checked before the run: over budget fails the step clearly and the workflow's **On failure** steps run. The entries the agent saves carry the run's reaction depth plus one, so the same depth limit as every other step applies, and the step never runs for an event this same workflow's own run caused (an agent that drafts an entry that starts the workflow again). An unknown, switched-off or model-only agent, or a Playbook that isn't published, fails the step. A **Run an agent** step can't be inside **Repeat for each** or **Parallel branches** (refused when saved).
- **Dry run.** It shows the agent, the message as it would be sent, the tools it would be given and the Playbooks, and makes no AI call.

Two [Library](#workflow-library) recipes use it: **An agent drafts from a published entry** (`agent-on-publish`) and **An agent reviews the week's changes** (`agent-weekly-review`, Mondays at 09:00); both need an agent that may save drafts.

### Parallel branches

A **Parallel branches** step (`parallel`) runs two to five named branches of steps independently and joins them: the
way to run several checks and decide once, or to try one source and fall back to another.

```json
{"kind": "parallel", "id": "checks", "join": "all", "on_branch_failure": "continue",
 "branches": [
   {"name": "text", "steps": [{"kind": "schema_check", "document": "${entry.data}", "schema": {…}, "fail_on_invalid": true}]},
   {"name": "images", "steps": [
     {"kind": "collect", "id": "pictures", "entity": "asset", "query": {"entry": "${entry.id}"}},
     {"kind": "schema_check", "document": "${steps.pictures.output}", "schema": {…}, "fail_on_invalid": true}]}
 ]}
```

- **Branches run one after another, in the order written, inside the run** — not at the same moment. What "parallel"
  means here is independence and a fixed merge: a branch reads what ran before the step (the entry, earlier steps) but
  never a sibling's output, nothing a branch ran leaks into the next one, and the result is merged by name in written
  order, so it can't depend on which branch happened to finish first.
- **Each branch** has a `name` (lower case, letters, digits and `_`; each different) and 1–5 steps, with the same
  step kinds and `when` as a Repeat's. Steps inside a branch read each other as `${steps.<id>.output}`. **A wait, an
  approval, a repeat or another parallel step can't go inside** (a run can't be parked, or nested, in the middle of
  branches): put the wait or approval before the step or after it. A save with one says so.
- **The join.** `all` (the default): every branch must succeed. `any`: the first branch that succeeds satisfies it and the
  branches after it are skipped (not run) — a fallback chain, cheapest first.
- **When a branch fails** (`on_branch_failure`): `fail` (the default) fails the step when the join isn't met — under `all`
  the first failing branch stops the rest, which are skipped; under `any` the step fails only if every branch did. What
  a branch had already done stays done. `continue` never fails the step for a branch: every branch under `all` still
  runs, and the output says how it went for a later step's `when` to act on.
- **Output:** `branches.<name>` (`status` `ok`, `failed` or `skipped`; `error` and `step` for a failure; `steps`, each
  step's output by id; `output`, the last step's), `order`, `count`, `ok`, `failed`, `skipped`, `satisfied` (the join was
  met), `winner` (under `any`), `errors` and `text` (one line per failed branch, for a note or a review reason). Read a
  value as `${steps.checks.output.branches.images.output.count}`.
- **A check that should block must fail its step**: a Check against a schema step with `fail_on_invalid`, say. A gate is
  `continue`, then one step with **Only run this step when** `steps.checks.output.failed` equals 0 (go ahead) and another
  with it greater than 0 (send `${steps.checks.output.text}` to review) — the [Publication release gate](#workflow-library)
  recipe does this.
- **Limits.** At most five branches of five steps; all the branches' steps together count against the workspace's
  **steps per workflow** (Settings → General), so a save warns, and a run fails with the count, when they're over it.
  A create inside a branch is keyed on the branch, so the same event handled twice makes nothing again.
- **A dry run** previews every branch and writes nothing. Under `any`, the branches after the first success show as
  `skipped` with what they would have done.
- **In the guided builder**, choose **Parallel branches**: **Join when** (all / any), **If a branch fails** (stop / carry
  on), then each branch (**+ Add a branch**) with its name and its steps (**+ Add a step to this branch**).

### Post to social networks {#post-to-social-networks}

A **Run integration** step with `capability: "social.post"` posts to Instagram, a Facebook Page, Bluesky or Mastodon, whichever of those you have connected (each is its own integration plugin; Marvin uses no third-party posting service). The step says "post this", never "post to Instagram": every network's plugin turns the same arguments into its own API call.

```json
{"kind": "approval", "id": "ok", "message": "Post “${entry.title}”?\n${steps.draft.output.post}"},
{"kind": "integration", "id": "post", "capability": "social.post",
 "args": {"text": "${steps.draft.output.post}", "images": ["${entry.image}"], "link": "${entry.url}"},
 "per_network": {"bluesky": {"text": "${entry.title|truncate:280}"}},
 "idempotency_key": "share-${entry.id}",
 "when": {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}}
```

- **A person approves first, always.** Posting is public and can't be quietly undone, so a `social.post` step needs a **Wait for approval** step before it: saving a workflow without one is refused ("needs a person's approval: put an Approval step before it"), and at run time it only runs in a run that was resumed after an approval (a dry run needs the approval step ahead of it too). There is no opt-out: Marvin treats every action that declares `social.post` as approval-gated, whether or not its plugin says so. Put a `when` on the decision (as above) so a denied or expired run posts nothing.
- **`args`**: `text` (required: the post), `images` (up to 10), `alt` (one text per picture) and `link`. An entry in `images` is a plain `https://` address, or a library asset by **id or slug**, or a list of them (`${steps.pics.output.rows}`, a Gather step's assets; an entry row stands for its main picture, and one without a picture is left out). Marvin hands each network the asset's **public URL**; one that is missing, in the Trash, private (an Ask file that was never moved to the library), not a picture or not served over `https://` is refused by name and nothing is posted. `alt` defaults to the assets' own alt text.
- **Every connected network.** Leave `integration` out and the step posts to every enabled integration in the workspace that offers `social.post`, one after another in slug order. Name an `integration` (its slug) to post to that one only; then the output is that network's own (`posted`, `post_id`, `url`, `network`). Saving a workflow with nothing connected that can post is refused.
- **Output of the fan-out**: `results` (one entry per network: `integration`, `network`, `posted`, `url`, `post_id`, `error`), `posted_count` and `failed_count`. One network failing, or refusing (a text too long, Instagram needing a picture), doesn't stop the others. The step then fails at the end naming each failure and where it did post, unless `fail_on_error: false`, which hands the failure to later steps as output (`failed_count`). Give the step an `idempotency_key` such as `share-${entry.id}`: each network is its own call with its own claim, so running the step again posts only to the networks that haven't got it.
- **`per_network`** overrides `args` for one network, keyed by the integration's slug or its network's name (`bluesky`, `mastodon`; a slug wins over a name). Templates and filters work inside it: `{"bluesky": {"text": "${entry.title|truncate:280}"}}` gives Bluesky (300 characters) a shorter text than Mastodon (500) or Instagram (2,200).
- **Dry run**: each plugin is asked what it would post (`dry_run: true`) and sends nothing; the output shows each network's `would_post`, or its refusal, in `results`. A real post always says `dry_run: false` explicitly.

- **Caption check.** Under a `social.post` step's arguments the editor checks the `text` for each connected network that posts, as you type: its length against that network's limit (Bluesky counts graphemes), what the feed shows before "… more", and what loses readers — over the limit, the first sentence cut off, an opening greeting or hashtag, a link where links aren't clickable (Instagram), too many hashtags, stock phrases. A `${…}` template is checked as written. **The approval before it shows the real thing:** when the step after a **Wait for approval** is `social.post`, the approval (Automation → Approvals) shows the text the run will post — interpolated as the approved run will — with each network's check. See [Social → Caption check](social.md#caption-check).

The Workflow Library recipe **Share a published entry everywhere** is this whole shape: entry published, an AI-drafted post, approval, then post to every connected network.

### Answer comments and reach out (social engagement) {#social-engagement}

A **Run integration** step can also read and answer comments on a connected network, with these capabilities (each network's plugin maps them onto its own API; see [Integrations → Social engagement](integrations.md#social-engagement) for what each network can do):

| `capability` | `args` | Output | Approval step first? |
| --- | --- | --- | --- |
| `social.comments` | `since` (the `cursor` an earlier read returned), `limit` (50), `kinds` (`comment`, `reply`, `mention`) | `items` (oldest first: `id`, `kind`, `post_id`, `post_url`, `author` {`id`, `handle`, `name`}, `text`, `created_at`, `url`, `network`) and `cursor` | no |
| `social.reply` | `comment_id` (an item's `id`), `text`, `private` (default `true`: a private reply to the commenter; `false` replies in the thread) | `replied`, `reply_id`, `private`, `url`, `network` | **yes** |
| `social.like` | `comment_id` | `liked` | no |
| `social.hide` | `comment_id`, `hidden` (default `true`) | `hidden` | no |
| `social.delete_comment` | `comment_id` | `deleted` | **yes** |
| `social.repost` | `post_id` | `reposted`, `url` | **yes** |
| `social.message` | `to` (`{"id": …}` or `{"handle": …}`), `text` | `sent`, `message_id` | **yes** |

```json
{"kind": "integration", "id": "read", "integration": "mastodon", "capability": "social.comments", "args": {"limit": 20}},
{"kind": "approval", "id": "ok", "message": "Reply “${steps.read.output.items[0].text}”?"},
{"kind": "integration", "integration": "mastodon", "capability": "social.reply",
 "args": {"comment_id": "${steps.read.output.items[0].id}", "text": "Thanks for asking!", "private": false}}
```

- **Name the `integration`.** Posting fans out to every connected network; these don't, because a comment id means something to one network only. A step without an `integration` is refused when you save it and at run time.
- **Approval.** `social.reply`, `social.message`, `social.repost` and `social.delete_comment` need a **Wait for approval** step before them, exactly like `social.post` (refused at save otherwise, and at run time unless the run was resumed after an approval; Marvin treats the action as gated whether or not its plugin says so). `social.comments`, `social.like` and `social.hide` don't: reading is harmless and a like or a hidden comment is easily undone.
- **A person in the Social inbox is the approval too.** Replying, messaging or deleting from the [Social inbox](social.md#inbox) needs no workflow: an admin pressing the button acts on one item through its own narrow path. Workflows still need the Approval step.
- **Missing arguments** (`comment_id`, `post_id`, `text`, `to`) are refused at save (a template counts as a value) and again, by name, at run time.
- **Dry run**: `social.reply` and `social.message` are asked what they would send (`dry_run: true` set by the run, never by a typed argument) and send nothing; the others call nothing.
- A network that can't do what you asked (a private reply on a network without them) refuses with the code `unsupported`, which fails the step like any plugin error.
- **Automatic keyword replies aren't a workflow.** They are the engagement engine's rules (a published rule is the approval for its text, set per network): see [Social → Rules](social.md#rules) and [Social → Auto-reply](social.md#auto-reply).

### Start on a new comment {#new-comment-trigger}

A workflow can start when a new comment, reply or mention arrives on any connected network that offers `social.comments` (Instagram, a Facebook Page, Bluesky, Mastodon; see [Social](social.md)). The trigger is the event `social_comment_received`, listed under **Social** in the trigger list. Use it to classify the comment with AI, send it to review, answer after an Approval step, hide spam, like it or record a metric.

A run reads the item as `${event.<field>}` (and conditions key on `event.<field>`):

| Field | What |
| --- | --- |
| `id` | The item's id on its network: the `comment_id` of `social.reply`, `.like`, `.hide` |
| `kind` | `comment`, `reply` or `mention` |
| `text` | What was written |
| `author` | `author.id`, `author.handle`, `author.name` (any may be empty) |
| `post_id`, `post_url` | The post it is on |
| `created_at`, `url` | When it was written (ISO 8601, UTC) and its own address |
| `network` | The network's name, e.g. `instagram` |
| `integration`, `integration_id` | The connection it came through: its slug (what a step's `integration` names) and its id |
| `bucket` | What it needs, when Marvin sorted it on arrival: `keyword` (it hit a published rule's keyword) or `support` (only emoji, tags or a few words of praise); empty while unsorted. One of the [six buckets](social.md#buckets); a condition on it offers them as choices |

```json
{
  "trigger": {"type": "event", "event": "social_comment_received"},
  "conditions": [
    {"field": "event.kind", "op": "eq", "value": "mention"},
    {"field": "event.text", "op": "contains", "value": "refund"}
  ],
  "actions": [
    {"kind": "approval", "id": "ok", "message": "Reply to ${event.author.handle}: “${event.text}”?"},
    {"kind": "integration", "integration": "${event.integration}", "capability": "social.reply",
     "args": {"comment_id": "${event.id}", "text": "Sorry about that, we have sent you a message.", "private": false}}
  ]
}
```

- **Nothing to switch on.** The events come from the same 5-minute poll as the auto-reply engine, the **Social engagement** scheduled task, which Marvin creates and enables itself while a connected network offers `social.comments` ([Social → What Marvin makes](social.md#what-marvin-makes)). A network is announced whatever its auto-reply is set to (even **off**), and whether or not you have any rule.
- **Once each, never a backlog.** Every new item is announced once. The first poll of a connection announces nothing that is already there; it only notes where the newest item is. Nothing older than 7 days is announced, and the account's own comments and replies never are, so a workflow's public reply can't start the workflow again. The poll is every 5 minutes, so a comment starts its workflow up to that long after it was written.
- **A templated `integration`.** A `capability` step may name its connection as `${event.integration}` (it is checked when it runs, and has to come out as a connection's slug). Saving still checks the Approval step and the arguments. An `action` step names its slug.
- **Approval is as ever.** `social.reply`, `social.message`, `social.repost` and `social.delete_comment` need a **Wait for approval** step first; `social.hide` and `social.like` don't, so a spam rule can hide a comment on its own. Not every network can hide or like (Mastodon can't hide; Instagram has no like): that step then fails like any plugin error, so limit it with a condition on `event.network`.
- Comments are other people's words and are sent to your AI provider if a step classifies them. The Workflow Library's **Triage new comments** does that: it sorts each comment into question, praise, complaint or spam, counts it as a metric, hides spam where you say the network can, and sends the rest that need you to a notification channel.

### Wait for approval

A **Wait for approval** step (`approval`) stops the run until a person decides. The members who may decide — editors and
above, or admins and above (`approvers`) — get a push notification ("Waiting for your approval") and find it under
**Automation → Approvals**, with the workflow, the entry and the question (`message`). The app's icon badge counts it.
They **Approve** or **Deny**, optionally with a note, and the run goes on from the next step. The step's output is
`${steps.<id>.output.decision}` (`approved`, `denied`, `expired` or `stale`), `decided_by`, `decided_by_name` and
`note`: give the step an `id` and use **Only run this step when…** on the steps after it.

- **Where the note goes:** on the approval itself, in the step's output (`${steps.<id>.output.note}`), in the approval's event, and — when the step shows a picture or audio (`image`) — on that asset's metadata (`approval.note`). **Automation → Approvals** also lists the **latest 50 decisions** under *Recently decided*, newest first: the decision, who made it, when, and the note, for approvals with or without a picture. The API is `GET /api/automations/approvals?state=decided`.

- **One tap:** on Chrome and Android the notification has **Approve** and **Deny** buttons when every step after the
  approval can be undone in Marvin (trash, restore, archive, add to or remove from a collection, send to review, create
  a draft). Anything else — publishing, setting fields or metadata, an integration, a webhook, an AI step — gets no
  buttons: the tap opens Approvals so the person looks first. Each approver's buttons work once, for 15 minutes, as
  them and at their role now; afterwards the run is decided in Approvals.
- **Expired:** if nobody decides within `expires_in_hours`, the run goes on with `expired` (checked hourly).
- **A person's answer starts a new chain.** Marvin stops a chain of workflows started by one another after three hops, so a
  loop cannot run away. The run that goes on after a person decides counts its hops from zero again: a Keep / Redo
  question whose Redo hands the entry to another workflow that starts it again can be answered Redo as many times as
  someone likes (before, the second Redo of the same sound did nothing). Each round still waits on a person. An
  approval nobody answered (`expired`) goes on as deep as it was asked.
- **A picture's decision stays with it:** an approval step that shows a picture (`image`) writes its outcome onto that
  asset's metadata as `approval` — `decision` (`approved`, `denied`, `expired`, `stale`), who (`decided_by`,
  `decided_by_name`), `decided_at`, the `note`, and `approval_id` — when the picture is one of the workspace's assets.
  A denied generated image stays in the library, so this is what tells it from one that was kept: the asset page
  says "Denied by … — note", the library shows a **Denied** badge and filters by **Decision**, and a workflow can
  gather `{"entity": "asset", "query": {"decision": "denied", "created_before": "-30d"}}` to trash them later.
- **An approval can play a sound, and Approve returns at once.** An approval step's `image` can name a recorded take (an audio asset's URL, e.g. `${steps.say.output.asset.url}`): the Approvals page and the dashboard show a player instead of a picture, so a voice line is heard before it is kept. Approving or denying now records the decision and returns straight away; the steps after it run in the background.
- **A recording shows as a play button in the Entries list and cards.** An entry whose lead asset is audio (a voice line's take, attached with an `attach_asset` step) gets a play button where a picture would be, instead of a broken image. In a dry run an `attach_asset` step whose asset comes from an earlier step says so instead of failing. When a take is made again, the list plays the latest one. The Assets library does the same for audio files, in both the List and Grid views.
- **A finished audio job can be listened to, line by line.** A job entry whose fields hold `{url, timeline}` (the stitched audio of a story and where each line and sound sits) now shows a player above its fields, with a row per line: click it to jump there, and open the line to change it. **Settings → Workers** shows the queue of heavy jobs (counts by status, recent jobs with what happened, the job kinds) and whether a dispatcher is running, with a warning when jobs are queued and nothing is watching, or one has run past its time. Workers that register themselves (a runner announces the kinds it can do, each with what it takes, accepts, produces and needs) appear there too, with a table of what they can do and who is running each, and a warning when a queued job's kind has no running worker.
- **Stale:** approving an entry that has changed since the question was asked gives `stale`, not `approved` — what was
  approved is not what would be acted on.
- **Actions that need approval:** an integration action that requires approval (OpenAI image generation, or a network's
  `social.reply`) can run in a workflow only after an approval step, and only when it was approved; the editor refuses it
  elsewhere.
- The run that waited shows ⏸ and **waiting** in its steps, then **resumed**; what happens after the decision is a new
  run linked to it, starting with the decision.
- A run on a query waits once per matching entry. An approval step can't be an on-failure step. A dry run shows the
  question and the steps after it as if approved, and waits for nobody.

```json
{"kind": "approval", "id": "ok", "message": "Feature “${entry.title}” on the home page?"},
{"kind": "entry", "op": "add_to_collection", "collection_slug": "featured",
 "when": {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}}
```

- **A short question, the rest folded away:** `message` is what a card, a list row and the push show, so it is kept to
  600 characters. Put the long part (a whole image or voice prompt) in `detail` (up to 20,000 characters): it sits under
  the message, closed, behind *Show the details* (on Approvals and on a guided setup's cards). A message over 600 characters is not lost: its start stays as the
  message and the whole of it goes first in the detail.

API: `GET /api/automations/approvals` (what you may decide, EDITOR+; narrow it with `automation=<slug>`, `entry_id=`
(repeat it, up to 50) and `execution_id=`, which apply before the list's cap of 100; each row carries `executionId` and
`detail`), `POST /api/automations/approvals/{id}/decide`
with `{"decision": "approve" | "deny", "note": …}` (403 below the step's role, 409 already decided or expired). Events:
`workflow_approval_requested`, `workflow_approval_decided`.

**Ask for one of several** — `choices`: 2–8 labels (templates allowed), or one template that resolves to a list
(`${steps.ideas.output.titles}`). The Approvals page shows a button per choice and **None of these**; approving with
one sets `${steps.<id>.output.choice}` (the label) and `.choice_index` (from 0), so a later step can act on the pick
(`"role": "thumbnail-option-${steps.pick.output.choice_index}"`); denying picks none. The API takes `choice` (the
label or its index) on `decide`, and refuses an approval with choices that names none (422). In the builder, **Choices**
on the Wait for approval step.

**Change the text before approving** — `fields`: up to 4 boxes the approver may change before approving, each
`{"name": "prompt", "label": "Prompt", "value": "<template>"}` (`type` `textarea`, the default, or `text`;
`max_length` up to 20,000; `required`, the default, refuses a blank change). Each box shows its `value` resolved,
exactly as the step after it would send it; the Approvals page and a guided setup's card show the boxes above
Approve/Deny. The run reads `${steps.<id>.output.fields.<name>}`: the text as approved, or as asked when nobody changed
it (so an unchanged prompt goes out byte for byte), or when it was denied or expired; `.edited` lists the boxes
changed. Give the paid step that text, so what is shown and what is sent can't drift:

```json
{"kind": "approval", "id": "spend", "message": "Make the sound “${entry.title}”? It uses sound-effect credit.",
 "fields": [{"name": "prompt", "label": "Prompt", "value": "${entry.data.prompt}"}]},
{"kind": "integration", "integration": "elevenlabs", "action": "sound_effect",
 "args": {"text": "${steps.spend.output.fields.prompt}"},
 "when": {"field": "steps.spend.output.decision", "op": "eq", "value": "approved"}}
```

- A changed text is data: it is sent as written and never filled in. A change that brings in a Secret reference
  (`{{NAME}}`) or a template (`${…}`) the asked text did not have is refused (422), as is an unknown box, a blank
  required one, or one over its `max_length`.
- The approval keeps both texts: the one asked and the one approved (`GET /api/automations/approvals` has `fields` with
  each box's asked `value`, `fieldValues` and `editedFields`; *Recently decided* shows "Prompt (changed)" with the
  original folded under it). The `workflow_approval_decided` event names the boxes changed (`edited_fields`), never their text.
- **Redo with changes:** `redo` names the choice that makes it again (`"choices": ["Keep", "Redo"], "redo": "Redo"`, and
  the same box, `"value": "${steps.spend.output.fields.prompt}"`, on the Keep/Redo question). Picked with a changed box
  (the button reads "Redo with changes"), the change is kept, and the next approval on the same entry with a box of
  that name starts from it ("as you changed it on Redo"), once. Keep with a change carries nothing.
- **Asked already:** `approved_when` (conditions, like `when`): when they hold, the step asks nobody and goes on at
  once as `approved` (`.auto` true, nobody decided) with the boxes as they are, e.g. when a page has already had the
  spend approved (`entry.data.spend_approved` is `yes`). It is not a person's approval: an action that requires one
  still refuses. A step's `when` keeps its meaning: a skipped approval gives no output.
- **What a paid step made remembers it:** a picture or a sound made in a run a person approved keeps, on the asset,
  the whole prompt it was made from (`prompt`, or `text` for a sound; up to 20,000 characters), the approval
  (`approval_id`, `approved_by`, `approved_by_name`, `approved_at`) and `prompt_edited: true` when a box was changed.
- API: `POST /api/automations/approvals/{id}/decide` with `"fields": {"prompt": "…"}` (a box left out, or unchanged,
  stays as asked; ignored on a deny).
- **Likely cost:** an approval that guards a paid step (an integration action marked paid, or one that needs an
  approval) says what it is likely to cost, on the Approvals page and a guided setup's card: "About 400 ElevenLabs
  credits (for 4 seconds, going by the last 3 like it)", "About $0.05 (a call, going by the last 2 like it)". It comes
  only from this workspace's own earlier calls of the same action on the same connection (the rows in AI executions):
  credits per character times the text's length for speech, credits per second times the `duration_seconds` asked for
  a sound or music, else the typical call; pictures of another `size` or `quality` don't count. With nothing to go by
  it says "cost unknown"; it never guesses. Several paid steps add up when they share a unit. API: `estimate`
  (`text`, `items`, `total`) on a pending approval.
- **Approve all N:** when two or more approvals of the same workflow wait (twenty sounds, say), the Approvals page and
  a guided setup's cards show a bar over them: "20 waiting from …", the likely cost in all, and **Approve all 20**
  (one button per choice when they ask to pick: **Keep all 20**, **Redo all 20**) and **Deny all 20**. Each card keeps
  its own prompt: change a card's box first and that one is sent changed. Untick a card's **In "all"** to leave it
  out (the buttons then say "these 19" and the cost follows). The runs go on one after another, not all at once; one
  that can't be taken (already decided, a box refused) says why and the others still go. API:
  `POST /api/automations/approvals/decide-many` with `{"decision": "approve", "items": [{"id": …, "choice": …,
  "fields": {…}}]}` (up to 50), answered per item with its `status` or its `error` and `code`.
- **A daily limit on paid approvals:** Settings → General → Workflows → **Paid approvals a day** (blank: no limit).
  An approval that guards a paid step (the same rule as the likely cost) counts once it is approved; from midnight
  UTC. A paid card says "3 of 20 paid approvals used today" (and how many are left near the end); past the limit
  Approve is refused (409: "Today's limit of 20 paid approvals is reached…") until the next day, Deny still works, and
  **Approve all** approves in order until the limit and reports the rest as not taken. It counts approvals, not
  calls: a batch that makes inside its repeat (record twenty lines) counts once; a batch that only queues entries for
  other runs to make (Screenplay Studio's *Make the stills*) is not counted, nor is a step a page already approved
  (`approved_when`). API: `paid` and `spendLimit` (`limit`, `usedToday`, `resetsAt`) on an approval.

### One run per entry at a time

A workflow never runs twice on the same entry at the same moment. If a run of it is already working on that entry —
a retry, the same event delivered twice, **Run** pressed again on a query — the next one waits for it (up to two
minutes), then reads the entry again and checks the workflow's conditions again before doing anything. So a listing
that the first run just made isn't made a second time. Different entries, and different workflows, still run side by
side. (A run that crashed holds its entry for at most five minutes.)

### When a step fails

`on_failure` is a second list of steps, run when any step of `actions` fails: in the same run, on the same entry (each row's own entry in a query run), after the failed step. They read the failure as `${error.message}` (the step's error), `${error.code}` (the provider's code; `unknown` when it gave none), `${error.step}` (the failed step's `id`, else its position from 0), `${error.kind}` and `${error.at}` (when it failed, ISO 8601). A typical pair records the reason and sends the entry to review, so a refused signup doesn't sit in the inbox looking like a pending one:

```json
"on_failure": [
  {"kind": "entry", "op": "set_metadata",
   "metadata": {"subscribe_error": {"code": "${error.code}", "message": "${error.message}", "at": "${error.at}"}}},
  {"kind": "entry", "op": "request_review", "reason": "${error.message}"}
]
```

- The run is still recorded `failed` and still emits `automation_failed` (so `on_error` workflows and the toast still fire): the workflow's own work didn't happen. Its message ends "(on-failure steps ran)", or "(an on-failure step failed too)". **Runs** lists the on-failure steps after the workflow's own, labelled "on failure: …"; the run's step counts are the workflow's own steps.
- They run once. A failing on-failure step stops the rest and has no handler of its own, so a broken handler can't loop. A successful run skips them.
- An integration step's failure may already be handled by the integration's own error policy: review, retry, an admin alert (see [When an integration fails](integrations.md#when-an-integration-fails)). A workflow with on-failure steps runs those **instead of** the policy (only the connection's alert still fires), and `"integration_errors": "fail"` at the top of a definition opts a workflow out of policies without on-failure steps. The default, `"policy"`, applies them. When a policy handled the failure, `automation_failed` carries `handled: true` and `handling` (for example `["handled by Square: sent to review"]`); a retry run's `automation_ran` / `automation_failed` carries `retry_attempt`, and a retry chain announces only its first failure and how it ends.
- The guided builder has no fields for them: it says when a workflow has them and keeps them on save. Edit them in **Edit as JSON**. They're validated like `actions`, and up to 10 run.

## Where

**Workspace Settings → Automation → Workflows** (`/automation/workflows`). Each card offers **Run**, **Dry run**, **Runs** (the last 15 executions), **Enable**/**Disable**, **Edit**, **Copy JSON** and **Delete**. Trigger labels in the builder: Event, Manual (Run button), Schedule, After another workflow, When a workflow fails, Incoming webhook (external POST), MCP tool (external hosts).

## How to use

1. **New workflow**, or **Start from a recipe…** to begin from one of the [Workflow Library](#workflow-library)'s recipes. Then pick a **Trigger** and add conditions under **Only if** with the guided field picker (fields depend on the trigger; `entry.*` is offered only where an entry exists).
2. Add steps under **Then do**. To read a step's output later, give the step an `id` in **Edit as JSON** (`$steps.subscribe.output.body.id`).
3. **Save workflow**. Structural errors (unknown kind, missing field) block the save with `422`; advisory warnings (a condition that can never match) do not.
4. **Dry run** to see the resolved plan without executing, then tick **Enabled** and **Run**.

**Edit as JSON** takes the bare definition (`{"trigger": …, "conditions": […], "actions": […]}`) or a whole workflow, `{"name": "…", "slug": "…", "definition": {…}}`, which is what **Copy JSON** on a card copies (name, slug and definition, no ids). The slug travels because it is the workflow's identity: an "after workflow …" trigger names its workflow by slug, and a renamed workflow keeps its old one, so the copy keeps chains working in another workspace. Pasting a whole workflow fills **Name** (and, for a new workflow, the slug) and leaves the definition in the box; a slug this workspace already uses becomes the next free number (`archive-old-2`), and the paste says so. If the pasted trigger runs after a workflow this workspace doesn't have, the editor warns: copy that one over too. `enabled` in pasted JSON is ignored: a new workflow is saved disabled until you tick **Enabled**. Switching back to the guided builder carries the JSON over; if it doesn't parse, or holds something the builder can't show (a cron schedule, a non-text condition value, a condition group), the editor stays in JSON and lists the parts, or asks before dropping them. A refused save lists each invalid field (`actions.0.entry.op: Field required`).

A dry run of an event-triggered workflow (Event, Incoming webhook, After another workflow, When a workflow fails) runs against a sample event, so `${entry.title}` and `$event.*` resolve as they would on a real run. **Testing with** picks the sample: recent events of the trigger's type from the event log, then (for entry lifecycle triggers) recent entries with no logged event, built into the event the entry would emit. The default is the newest event whose conditions pass, else the newest event (marked "conditions fail"), else the newest matching entry. The panel shows whether the trigger fires on that event, a ✓/✗ line per condition with the value it got, **Would fire** or **Would not fire**, and the resolved steps (a webhook step shows its URL, headers and body; `{{SLUG}}` references stay unresolved and a credential typed into a header shows as `••••••`). Steps are resolved even when a condition fails. The entry is read as it is now, not as it was when the event was logged. Manual and scheduled workflows dry-run as before.

**Run** starts the workflow and doesn't wait for it: the button says **Started ✓**, the activity toast follows the run and says when it is done, and **Runs** has the result. A run over many entries (re-listing a whole shop, AI steps on a query) can take minutes, longer than a request may (Cloudflare gives up after about 100 seconds).

```json
{
  "trigger": {"type": "event", "event": "form_submission_received"},
  "conditions": [{"field": "event.flagged", "op": "eq", "value": false}],
  "actions": [
    {"kind": "webhook", "id": "subscribe", "webhook_id": "<webhook uuid>"},
    {"kind": "entry", "op": "set_metadata",
     "metadata": {"subscriber_id": "$steps.subscribe.output.body.id"}}
  ]
}
```

### Example: switch a field on for many entries

"Turn on **Sell online** for every available artwork with a price" is one workflow run once by hand:

1. **New workflow**, name it, **Trigger** → **Manual (Run button)**.
2. Tick **Run on a query** → **Entries**; **Entry type** → your artwork type; **Fields equal** → `availability` = `available` (the field's key and the value exactly as stored). Narrow with **Fields equal** rather than **Only if**: the query is what's capped at 250, conditions only skip rows inside it.
3. If "has a price" isn't an equality, add it under **Only if**: `entry.data.price` **exists**.
4. **Then do** → **Entry action** → **Set fields**: `sell_online` = `true`. Values are typed: a checkbox takes `true`, a number `45`, not `"45"`.
5. **Preview matches** shows how many entries it will touch (and whether the 250 cap applies); **Dry run** shows the resolved plan.
6. **Save workflow**, tick **Enabled**, **Run** once and wait for it (see above); untick **Enabled** afterwards if it was a one-off.

Builder (an agent: ask "how do I…") gives these steps for your own types and fields, in these words, and can draft the workflow switched off for you to check.

### Workflow Library

**Settings → Automation → Workflow Library** (`/automation/library`) lists ready-made workflows. Each card says when it runs, what it changes (your content, another service, paid calls, notifications, email) and whether this workspace can use it: **Ready here**, **Needs setup** (with what is missing, such as a connected Buttondown integration), **Set up elsewhere** (it is not a workflow: the card lists the parts and links to the page each is set up on, such as Notifications or Email settings) or **Not possible yet** (an idea Marvin can't run, naming what it waits on). The page shows the first two by default. **Use in editor** opens the recipe in the workflow editor.

In the editor, **Start from a recipe…** opens the same recipes. Choose one to read what it does, then set it up: each setting is a picker of this workspace's own names (an entry type and its fields, a connected integration of the right kind, an outgoing webhook, a collection, a status), or a box for a number or text. **Use recipe** fills the builder with the workflow; nothing is saved until you press **Save workflow**, and it saves switched off, so dry-run it before you enable it. A note above the builder names the recipe and lists anything to check, such as a webhook this workspace doesn't have. A recipe the guided builder can't show in full opens in **Edit as JSON**. An event's page (**Subscribe → From the Library**) and a connected integration's card list the recipes for that event or provider.

A workflow saved from a recipe (in the editor, or drafted by the agent with `draft_workflow(recipe=…)`) remembers which recipe and which version of it it came from (`sourceRecipe`, `sourceRecipeVersion` on the workflow). The recipe's card then says **In use:** with a link to each such workflow ("(off)" when it is switched off) and **recipe updated since** when the recipe has been improved after that workflow was made; **Start from a recipe…** shows the same under **Already in use here**, so a second copy is a choice. The notification recipes take any connected integration that can send notifications — Slack or Apprise.

**Images for entries.** Two recipes keep an entry type's images coming without anything automatic spending credits.
**Suggest an image for new entries** runs when an entry of the type you choose is created with no image: the AI reads it
and saves one or two sentences describing the photograph that should go with it (metadata key `image_suggestion` by
default; no text, no faces, nothing the entry doesn't say). **Create an image for this entry** is a manual workflow with
one input, the entry: press **Run** and pick the entry, or have an agent call `run_workflow` (or an MCP client
`marvin_run_workflow`) with `inputs: {"entry": "<id or slug>"}`. It writes the suggestion first when the entry has none,
asks an editor to approve (the image costs credits on the connection you choose), then makes one picture with any
connection that can generate images and attaches it to the entry (role `hero` by default) for review. Agents can't generate
images themselves; they ask this workflow.

## API

All routes need workspace ADMIN or OWNER. See [API reference](../api/index.md).

| Method and path | Purpose |
|---|---|
| `GET /api/automations` · `POST /api/automations` | List, create (`name`, `slug?`, `enabled`, `definition`). |
| `GET` / `PATCH` / `DELETE /api/automations/{id}` | Read, update, delete (also removes the backing scheduled task). |
| `GET /api/automations/library` | Every Library recipe with `missing` (what this workspace lacks; empty: ready), the `capabilities` ideas wait on, and `refs` for the setup pickers. |
| `POST /api/automations/library/{id}/configure` | `{"vars": {…}}` → `{name, definition, issues}`, the recipe filled in for this workspace. Saves nothing. `404` unknown, `409` not usable here, `422` a bad setup value. |
| `GET /api/automations/options` | Trigger types, event catalog, operators, condition fields per trigger, step kinds, AI operations, webhooks, incoming webhooks, other workflows, and the definition JSON Schema. |
| `POST /api/automations/validate` | `issues[]` with `level` `error` or `warning`, `where`, `index`. |
| `POST /api/automations/preview` | Resolve a `target` query with an optional test `payload`; returns `matches` (capped, after conditions), `total`, `capped`. |
| `POST /api/automations/{id}/run` | Manual run, with an optional body `{"inputs": {…}}` (its [run inputs](#run-inputs); `400` says which doesn't fit); responds when the run finishes (`409` when disabled) — or, with `?background=true`, at once with `{"status": "started"}` while the run goes on (what the **Run** button does). Either answer of a real run carries `execution_id`, the run as it is recorded (it is recorded before it begins). With `?dry_run=true` it returns `plan` and records nothing. For an event-triggered workflow the dry run also takes `entry_id` or `event_id` (an event log row) and returns `sample`, `trigger_matched`, `conditions` (each with `field`, `op`, `value`, `actual`, `expected`, `pass`, or a nested `group`), `conditions_pass` and `would_fire`. |
| `GET /api/automations/{id}/samples?limit=` | The dry run's candidate samples: recent logged events the trigger fires on, then uncovered entries (default 10, at most 25), each with `kind`, `id`, `label`, `occurred_at`, `synthesized`, `conditions_pass`. Empty for a workflow no event triggers. |
| `GET /api/automations/runs/{execution_id}` | Where a run stands, for whoever started it (EDITOR+; `404` for a run the workspace doesn't have): `state` is `starting`, `running`, `waiting` (on a person: `waitingOn` lists each approval's `approvalId`, `message` and `approvers`), `working` (the run ended, the worker job its last step started has not: `job` with `entryId`, `slug`, `kind`, `status`, `finished`), `done`, `failed` (`error`) or `cancelled`. A run that went on after an approval or a wait is followed (`continuedBy`, at most 10 deep), so the id the Run button gave answers until the end. Also `stepsTotal`, `stepsOk`, `stepsFailed`, `startedAt`, `finishedAt`; no step outputs and no log. |
| `GET /api/automations/state?slug=` | One workflow by slug, for a page that offers to run it (EDITOR+, who may not list workflows): `found`, `id`, `enabled`, `name`, `canRun` (the caller is an admin and it is on). |
| `POST /api/automations/selection` | What a manual workflow would act on if it ran now, without running it (any member, as for reading entries): body `{slug, inputs, left_out?}`. When the workflow's first step is a `collect` of entries (no `when`, no `only_invalid`, not reading an earlier step, no `target`), it runs that step with those inputs, reading only, and answers `found: true`, the collect's `step` id, the entries' `ids` in its order, `count`, `total` (before its `limit`) and `limit`; each `left_out` reason (a `where` of 1 to 4 conditions) is counted in place of the collect's own `where` (`leftOut`, counts that may overlap). Otherwise `found: false`. `400` for inputs the workflow does not take. A guided setup's run step lists what it will work on with it. |
| `GET /api/automations/{id}/executions?limit=` · `GET …/executions/{execution_id}` | Run history (default 25, at most 100); detail includes per-step records and the definition snapshot. |

## Settings

A workflow is `enabled: false` when created. A disabled workflow does not run from events, the scheduler or **Run**, but can be dry-run. A workflow with the `mcp` trigger is exposed by the Marvin MCP server as a tool named `marvin_wf_<slug>` (non-alphanumerics in the slug become `_`; needs a user token, see [Marvin as an MCP server](marvin-as-mcp-server.md)). Separately, the agent's `run_workflow` tool runs any enabled workflow by slug, name or id, skipping its trigger and conditions as **Run** does, and the run is recorded under **Runs**. Like **Run**, it needs workspace ADMIN or OWNER (as does `list_workflows`).

**Agents can draft workflows.** Asked to create, build or set up a workflow, an agent reads the format from `workflow_authoring_guide` — its index first (what each section holds and when to read it, the step kinds in a line each, this workspace's entry types), then only the sections the request needs, several in one call — and saves it with `draft_workflow`. The workflow is created switched off, through the same save as **New workflow** (the same slug from the name, the same checks, recorded as created by you, so its steps run with your role), and the agent answers with a link that opens it in the editor (`/automation/workflows?workflow=<id>&edit=1`). Review the trigger and steps, dry-run it to see which entries it would act on, then tick **Enabled**. An agent never enables or runs a workflow it drafted. A draft also has to pass checks the editor doesn't make: every key must be one the format has (a `steps` list or a step's `type` is refused rather than ignored), and every name must exist (a triggerable event, an entry query key, an entry type, a collection, an AI operation, an allowed job, an integration action that can run unattended, an outgoing or incoming webhook, another workflow); template values (`${…}`) are left to run time. The agent gets each problem with its path, such as `actions[0].op`, and tries again. `update_workflow_draft` revises a workflow only while it is switched off. See [Agents and Ask](agents-and-ask.md#what-it-does).

## Since

Operational events as triggers (**Operations** heading: `webhook_delivery_failed`, `integration_attention_*`, `scheduled_task_failed`, `ai_budget_*`; a workflow never answers a failure its own run caused; Integration health companion and Webhook repair desk recipes): 2026-10-18.
Parallel branches (`parallel`; the Publication release gate recipe): 2026-10-18.

Run an agent (`agent`; the An agent drafts from a published entry and An agent reviews the week's changes recipes): unreleased (2026-10-21).

Custom events (`custom.<name>`: registered fields, Emit event `payload`, trigger and subscriptions, Achievement cabinet recipe): 2026-10-18.

Save or restore a version (`snapshot` step, `/entries/{id}/snapshots`, migration `c5b1eb095038`): 2026-10-18.

Record an automation result (`automation_result` step, migration `d3b9f27a6c14`; [Automation results](automation-results.md)): 2026-10-25.

Classify a form submission (`${form_submission.*}`, the `classify-form-submission` step from a workflow; Form submission sorter recipe): 2026-10-18.

Check against a schema (`schema_check`; Agent directory intake and Choose your own adventure recipes): 2026-10-18.

Email a member (`email`, `site.app_url`; New member welcome recipe): 2026-10-18.
Record a metric (`metric`, migration `c4139a718fc6`, the Metrics page and `/api/groups/metrics`; Social experiment log recipe): 2026-10-18. `op: add` (counts each event once; migration `4d8eabca4995`): 2026-10-18.

`form_submission_received` as a trigger: v1.0.0-rc.51 (`8f1443d1`). `auth_scheme`: rc.50 (`a65ba7d0`). `entry.summary` and `entry.data.*`: rc.52 (`433e949e`). Response `body`, `set_metadata` and metadata targeting: rc.59 (`1380e92e`). `entity_query`: rc.60 (`65ffb648`). Raw-URL `method` and templated stored URLs: rc.61 (`b88e4035`). Builder fixes: rc.63 (`57956e71`). `set_data`, the integration step, `entry.metadata` and list indexes in paths: rc.111. `entry.image`: rc.119. Full entry context per query row and **Fields equal**: rc.129. Typed values for checkbox and number fields: rc.131. The shared entry query (`where`, `sort`, date filters): rc.138. Unknown `where` ops match nothing, and `run_workflow` runs appear under **Runs**: rc.139. Site build and deploy events from `emit_event`: rc.144. `{{SLUG}}` in integration step args: rc.145. AI limits on operation steps: rc.146. Site events as notification subscriptions: rc.151; as workflow triggers: rc.152. `automation_started` and the shared `execution_id`: rc.165. Dry run against a sample event, with the condition checklist and `GET …/samples`: rc.173. A refused publish fails the entry step with the reason: rc.175. `${site.url}`: rc.177. Each event's subject, a run's trigger (`trigger_entity_*`) and step summaries in `automation_ran` / `automation_failed`, `$event.entity_type` / `$event.entity_id`: rc.178. `if_none: skip` and `${entry.url}`: rc.179. `on_failure`, `request_review` and an integration error's `${error.code}`: rc.193. Integration error policies (`integration_errors`, `handled` / `handling` / `retry_attempt` on run events), a workflow never re-triggering itself, and option pickers in the **Run integration** step: rc.197. A step's `when` (if/else), an operation step's `write_back` field map, custom AI steps (`op: "custom"`), **Create an entry** (`create`) and **Wait for approval** (`approval`, migration `5c2e8a91d4f7`): unreleased (2026-10-11). **Process an image** (`media`), generated images kept as assets, `attach_as`, `asset.derived_from`, the `role` on `asset_attached_to_entry`, and `gt` / `gte` / `lt` / `lte`: unreleased (2026-10-12). **Render a template** (`render`): unreleased (2026-10-12). **Gather items** (`collect`), relative query dates, lists of pictures in a render, and local times across the admin: unreleased (2026-10-12). Linked items in queries (`entries`, `asset`, `resource`, `entry`, `role`, `exclude`, `checksum`, sort `position`), `only_invalid`, `asset.checksum` and **Check a web address** (`fetch`): unreleased (2026-10-12). Step ids and the result key in the editor, dry-run stand-ins for AI answers, and unchanged Set metadata / Set fields saving nothing: unreleased (2026-10-12). Run inputs (`trigger.inputs`, `${input.*}`) and cron in the editor's schedule: unreleased (2026-10-12). `extract_text`, `pages`, `find_sensitive`, `redact` (pypdfium2), `zip` and printed renders (`format: pdf`, the guide template): unreleased (2026-10-12). An integration step's `source` (image edits): unreleased (2026-10-12). `watermark`: unreleased (2026-10-12). **Wait** (`wait`, migration `b7e2c4f9a1d3`): unreleased (2026-10-13). Entry dates in `${entry.*}` and the recipe date picker: unreleased (2026-10-13). `${path|url}`, `attach_to`, comma-separated `entries`, and the One-tap share links, On this day, Audience milestone and Collaborator shout-out recipes (with the entry page's **Share** box): unreleased (2026-10-13). **Repeat for each** (`repeat`, `${each.*}`) with its guided form, an Entry action's **By id** target, and **Edit** opening as JSON when the guided builder can't show a workflow in full: unreleased (2026-10-13). Approvals with `choices` (migration `c9d4e7a2b1f8`), `longer_than` / `shorter_than`, **Cancel** on a waiting run, and the Thumbnail audition, Platform preview checker, Time capsule and Intake triage recipes: unreleased (2026-10-13). **Call a web API** (`request`) and template [filters](#filters) beyond `url`: v1.1.0 (2026-10-19).

Post to social networks (`capability: "social.post"`, every connected network, `per_network`, assets as public URLs; Share a published entry everywhere recipe): 2026-10-19.

Social engagement steps (`social.comments`, `social.reply`, `social.like`, `social.hide`, `social.delete_comment`, `social.repost`, `social.message`; reply, message, repost and delete need an Approval step; the engine's auto-reply rules): 2026-10-20.

The `social_comment_received` trigger, a templated `integration` (`${event.integration}`) and the Triage new comments recipe: 2026-10-20.

## Related

- [Incoming webhooks](incoming-webhooks.md) · [Outgoing webhooks](outgoing-webhooks.md) · [Forms and submission protection](forms-and-submission-protection.md) · [Integrations](integrations.md)
- [Glossary](../glossary.md)

## A picture with the question, and attaching it only once approved

An **Approval** step can show a picture: `image` is a template to a picture URL — a step's generated asset
(`${steps.cover.output.images.0.asset.url}`) or the entry's main picture (`${entry.image}`) — and it appears on the
Approvals page and the dashboard card, so the approver judges the actual picture. A new entry op, **Attach a picture**
(`attach_asset`), links an asset to the entry: `asset` is the asset's id or slug (a template to a step's asset works),
`role` the role to link it in. Together they let a run make a picture, show it, and attach it only on a yes:

```json
{"kind": "approval", "id": "ok", "message": "Make a cover for “${entry.title}”? (one paid image)"},
{"kind": "integration", "id": "cover", "integration": "images", "action": "generate", "args": {"prompt": "…"},
 "when": {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}},
{"kind": "approval", "id": "keep", "message": "Use this cover?", "image": "${steps.cover.output.images.0.asset.url}",
 "when": {"field": "steps.ok.output.decision", "op": "eq", "value": "approved"}},
{"kind": "entry", "op": "attach_asset", "asset": "${steps.cover.output.images.0.asset.id}", "role": "cover-variant",
 "when": {"field": "steps.keep.output.decision", "op": "eq", "value": "approved"}}
```

Denied at the second step, the picture stays in the library, unattached. The library's **Alternate universe cover**
recipe has this shape.
- **Settings -> Workers is easier to read.** A worker that is not running shows a grey dot instead of a red one (a stopped dispatcher is not an error), colours follow the app's theme, and each job lists its whole log in an expandable block (a failure shows in red) with an Open the result link once it is done.
- **Packages: a bundle of blueprints under one label (back end).** A package is a named, versioned list of blueprints (entry types, workflows, collections, scheduled tasks, incoming webhooks) kept as one JSON file. A workspace can **install** one (`POST /api/groups/packages/install`), **preview** it first (what would be created, what already exists, what is blocked; nothing is changed), **download** it again as the file it came from, **build** one from its own content (`/export`, optionally **adopting** the chosen workflows and collections so they are grouped in place without being recreated), **switch on** its workflows in one step, and **remove** it (this only ungroups; nothing it created is deleted). The rules are the blueprints' own: it creates what is missing, never overwrites what exists, and workflows, tasks and webhooks start switched off. A file from outside is checked harder: only plain workspace content (no Playbooks, no per-connection event subscriptions), at most 200 blueprints and 2 MB, no ids that belong to another workspace, and no secret values (name a workspace secret with `{{NAME}}`). A workflow now reports `sourcePackage`, which the Workflows page will use to show a package as one collapsed section. Owners and admins only.
- **Packages in the interface: Automation -> Packages, and a collapsed section on the Workflows page.** (Packages has since moved to **Settings → Integrations**, at `/workspace/settings/integrations/packages`; the old address redirects there.) A package now shows on the Workflows page as one closed line with its name and counts ("Storyworld, 11 workflows, 11 on"); open it to see its workflows. A search or filter opens the packages that hold matches, and the sections you open stay open for the session. **Automation -> Packages** (a card in the Automation section, next to Workflows) lists what is installed (what each holds, how many workflows are on) with **Turn on workflows**, **Download** and **Remove** (this only ungroups; nothing is deleted). **Add a package** takes a package file, shows exactly what it would create, leave alone or be blocked on (and, for each workflow, when it runs and what its steps are), and only then installs. **Build a package from this workspace** lets you tick workflows, entry types and collections, name the package, download the file, and optionally **group them here** so they collapse together without being recreated. The Workspace Settings tab bar gains Workers. (Packages hold more than workflows: entry types, collections, scheduled tasks and incoming webhooks too; it sits under Automation because workflows are most of what they bring.) Also fixed: "Delete all of these" in the From a removed integration section can no longer reach workflows, tasks or webhooks that belong to a package.
- **Workers are set up from core.** The three record types workers read and write (`job`, `job-kind`, `worker`) now ship as **Workers** blueprints, so a workspace no longer needs the Storyworld package to run one. **Settings -> Workers** shows **Set up workers** when any is missing, and `marvin platform workers setup` does the same from the command line. Both create only what is missing. A record type that already has one of those names but not the fields workers use (a job board's `job`, say) is reported as not fitting (the blueprint result has a new `fits` field) and left alone, so setup never says "all set" over the wrong thing. The page also has **Run a worker**, with the commands for a process, Docker, Podman and Kubernetes or OpenShift filled in for your address and workspace (the token is never filled in), a line on what a runner and a dispatcher each do, and a **Remove** button on a worker that is not running (it goes to the Trash, and returns by itself if the worker starts again).
- **Automation -> Packages explains itself and shows what integrations bring.** The page now says a package is a named set of blueprints, and a new **Brought by integrations** block lists, for each integration, what its blueprints installed here (workflows, webhooks, tasks, collections, Playbooks), each linking to its page filtered to that integration. They are not packages and are still managed on the integration; this is only so everything that brings structure into a workspace is visible in one place. In the glossary, a blueprint is one unit and a package is a set of them.
- **The Workers record types are internal.** `job`, `job-kind` and `worker` are created like the Social rule types: kept out of All entries, the Drafts and other status lists, the counts, search and the AI index, and never published (they cannot be). Workers, workflows and Settings -> Workers still reach them by naming the type. Workspaces that already have them are unchanged until you turn **Show in content lists** off on each type in the Content model (LowBurnStudio's were switched).
- **Workspace Settings' tab bar fits on one line.** The page is wider, tabs are a little tighter, and between a phone and a wide desktop the tab icons are left out, so all of General, Members, Content Model, Email, Publishing, Automation, AI, Social, Integrations, Workers and Statistics sit on one row. (The Automation section's Results card appears only once a hand-off has been kept, so workspaces differ by one card.)
- **A spoken line keeps its own word timings.** When a speech step's provider returns when each word is spoken (`words`), the recording asset keeps them in its metadata next to its duration, voice and model. Timings belong to a recording, so choosing a different take for an entry (Use as Audio) brings that take's timings with it, and a render can time captions from the recording it uses. Recordings made before this have none.
- **The hourly backup no longer asks about every asset.** A remote (`s3`) backup target now treats an asset it already has as unchanged, instead of making a request to the asset store for each one every run (about 1,100 an hour, and the reason the run kept getting slower). It shortens the run and removes most of the places a throttled request could make a run "partial"; an asset that does get throttled is also tried again (up to four attempts). The nightly local target still compares sizes, and `BACKUP_ASSET_CHECK` overrides the choice per target.
- **A package's collections get a section of their own in the sidebar.** The collections a package installed (Screenplay Studio's Stories, Troupe, Cast, Script and the rest) are listed under a section named for the package, like Audience, instead of mixed in with your own collections. A package that installed a single collection is left in the Collections list. Your own and an integration's collections are unchanged. The collections API now says which package installed each one (`sourcePackage`). (Later: a package is listed under Collections by default, and its own section is a choice on the Packages page; see [Collections](collections.md#what-it-does).)
- **An HTML asset previews on its page.** Opening an HTML file in Assets now shows the page itself, not "Preview not available". It is shown in a sandboxed frame: the page's own scripts run (a filmstrip's next and play buttons work) but in a separate origin with no access to Marvin, your session or the page around it, so an uploaded page cannot act as you; It is shown as a letter-width sheet centred on the page, so it reads like a page; Open Raw still opens it in its own tab.
- **Edit Asset plays audio and video.** The Preview on an asset's edit page now has a player for an audio or video file (it showed only an icon), so an audio cut can be listened to where its name, description and tags are edited.
- **A voice sample plays where the actor is listed.** When an entry has a picture and also a recording (an actor's voice sample), its card and list row get a small play button, and in the editor the audio field shows a play button on its card, so a voice can be heard without opening the actor.
- **An HTML file attached to an entry previews on the entry's page.** An HTML asset in an entry's Assets list has a Preview that opens the page in place (a story's filmstrip, say) and a link to open it in its own tab.
- **Web addresses in an approval's message are links.** An approval whose message names an address (a workflow's "watch it first: https://...") now shows it as a link, on the Approvals page and the dashboard's approvals panel; it opens in a new tab.
- **Waiting approvals count on Workspace Settings.** The Automation tab's number now includes the approvals waiting for you (as the sidebar's does), and the Approvals card shows how many are waiting.
- **Worker events: a job's life is five events.** Marvin now sends an event when a `job` entry (what a worker takes) changes status: **Job Queued** (made, or put back, as `queued`), **Job Picked Up** (`claimed`), **Job Started** (`running`), **Job Done** (`done`, the result is on the job) and **Job Failed** (`failed`, the reason is on the job's log). They are listed under **Workers** in the Events pages and the workflow trigger list, and carry the job as the run's entry (`${entry.title}`, `${entry.data.kind}`, `${entry.data.result.*}`, `${entry.data.log}`), the status change on `${event.changed_fields}` / `${event.after.data.status}`. Webhook, email and integration subscriptions, and Settings → Automation → Notifications, can name them like any event, so "tell me when a job fails" no longer needs a condition on every entry update. A job whose status did not change (its log edited, say) sends nothing, and a `beat` or any other type with a `status` field is never a job. `entry_updated` is still sent as before.
- **Worker events: a worker that goes quiet is an event.** Marvin checks every minute whether each `worker` record's heartbeat (`last_seen`) is still fresh. One that is more than three minutes old sends **Worker Offline** once (it is marked `offline_since`, so a long outage is one event, not one a minute), and when its heartbeat returns the mark clears and **Worker Online** is sent. Both are under **Workers** with the job events, so a workflow, webhook, email or Settings → Automation → Notifications can name them: "tell me when my worker is down" and "tell me when a job fails" are now each one rule.
- **Settings shows a count on the Integrations and Workers tabs.** Like Automation, each tab now carries a number when something needs a look: **Integrations** counts the open alerts on your connections (the same number appears on the Health card), and **Workers** counts jobs that failed in the last day, jobs that ran past their time, jobs asking for a kind nobody registered, and queued jobs when the workers that reported before are all quiet. A workspace that never used workers shows nothing.
- **Needs-a-look links open the page as you left it.** The Automation line on the dashboard and the cards under Settings → Automation show the number but no longer pin the page to *Needs attention*, so the Status and From boxes keep whatever you last chose (they are remembered per page) and clearing them sticks. Pick **Needs attention** in the Status box to see just those.
- **A web address in an approval shows as a link card.** Where an approval's message names an address ("watch the filmstrip first: https://…"), it now appears as a small card with an arrow, the site in bold and the rest of the address beneath, instead of a bare underlined string. It opens in a new tab, on the Approvals page and in the Dashboard's waiting-for-you list.
- **A text file previews as text.** An asset that is plain text, Markdown, CSV, JSON, XML or YAML (a transcript, a script, a data file) now shows its contents on its View page and in the Preview panel of Edit Asset, in a read-only block, instead of only a file icon. The first 200,000 characters are shown, with a note that the rest is in the download. HTML files keep their own page preview.
- **Settings → Workers shows which image each worker runs.** A worker now reports its image name, release and the commit it was built from in its heartbeat (set `WORKER_IMAGE`, `WORKER_VERSION` and `WORKER_REVISION` in the image; the generic marvin-worker reads them), and each row says `image screenplay-studio-worker:v35 (1b702bf)`. A container cannot see its own image name, so the image has to say it; a worker that was not told shows nothing. The `worker` record gained `image`, `version` and `revision` fields.
- **Settings → Workers groups workers under the image they run.** Each image and release (for example `screenplay-studio-worker:v35.1`) is a heading with its build and how many of its workers are running, and its workers sit beneath it. A worker that does not report an image goes in a last group, "Image not reported". When two releases of the same image are running at once (an update half done), each heading says so. Different builds of one release show as "mixed builds".
- **A package can carry Playbooks (back end).** A package file may now include `playbook` blueprints (a `SKILL.md` plus text reference files, the same shape an integration ships). They arrive as **drafts**, never published: read each on the Playbooks page and publish it before agents can use it. **Turn on workflows** does not publish them. A preview only checks a Playbook's name (free, already there, or taken by something else) and creates nothing; installing again leaves one that is already there as it is. The same limits as an integration's Playbook apply (text files only, no scripts, at most 20 files and 256 KB), and the package check still refuses ids and secret values in them. Each package in the list now names its Playbooks and how many are published; removing a package keeps them. Building a package from a workspace's own Playbooks comes later.
- **An integration's paid calls are logged in AI Executions, apart from the AI spend.** A workflow step that calls an integration which bills for what it makes (ElevenLabs speech, by the character) now leaves a row in AI Executions under the provider's own name (`elevenlabs`), with the operation (`speech.synthesize`), the model and what the call used. These rows are **not** counted in the monthly total, the daily run count, the limits or the "no price" list: those are for the AI set up in AI settings, and an integration's calls (including the ones Marvin's media steps make through an integration) now stay out of them. **Settings -> AI -> Usage & Limits** gains an **Integrations this month** list, per provider: calls, characters, and the characters weighted by each model's cost multiplier when the integration reports it (ElevenLabs models such as Flash and v3 conversational bill half a credit per character). It shows no dollars; read it against the provider's own meter.
- **An integration's row in AI Executions shows what it used and what was sent.** Where an AI run shows tokens and dollars, an integration call shows its units and the model's multiplier (*285 characters × 0.5*) and what that bills (*142.5 billed*). Open the row to read the arguments it was sent (*Sent*) and what came back (*Output*): audio and other base64 shows only its size and long text is cut, because the asset or entry the call made holds the whole.
- **ElevenLabs credits are measured, not guessed.** From ElevenLabs 0.3.0 each paid call reads the account's credit count before and after (a free read), so its row shows the credits it really cost and how many are left (*300 credits · 98,760 left*), and **Integrations this month** adds those up. A sound effect or music is billed by the length of the audio, not the prompt, so the old *characters* figure understated it. When the count hasn't caught up the row falls back to the estimate. Earlier rows keep the estimate.
- **An image generator's row shows its tokens and cost.** An integration billed in tokens (OpenAI Images) shows its tokens like an AI run, and an estimated cost when the model has a price (an admin override, the provider's table or the price feed; **Admin → AI Pricing**). With no price the cost is a dash, not zero. These rows still stay out of the monthly AI spend and its limits. Only units-billed calls (ElevenLabs characters) show *characters × multiplier* instead.
- **ElevenLabs ships four Audio recipes** (Workflow Library, once an ElevenLabs connection exists): speak a text, make a sound effect from a description, compose music from a description, and transcribe a recording into a draft entry. The first three use a several-line box for what you want, ask before they spend, play the result and let you **Keep** it or **Discard** it (to the Trash); the asset keeps the text, voice and model in its metadata. Transcription takes an `asset` input and names the `speech.transcribe` capability, so any connection that offers it can run it.
- **A runner that is online offers a recipe for each thing it can do.** The Workflow Library gains a **Workers** group with one *Run “<kind>” on a worker* recipe per kind of job a worker that reported in during the last three minutes can do (the kinds on **Settings → Workers → What they can do**). It is built from the worker's advertised contract: the inputs it takes become the Run form (a file input is an `asset`, so a pasted link, slug or id is checked before a job is queued), and the one step creates the `job` entry a worker claims. The worker supplies labels only, never workflow text, and the recipe disappears when no worker offering that kind is online. Use it like any recipe: the editor opens it for you to save, switched off.
- **The guided builder no longer refuses a workflow because of an approval step's defaults.** An approval step that sets neither **Who may decide** nor **Expires after** (so it uses editors and the workspace's own expiry) made the builder say it "stayed in JSON" because it could not show `approvers` and `expires_in_hours`: it was writing its own defaults (editors, 72 hours) into the step and then reporting them as a difference. The builder now leaves both unset unless the step already set them or you choose something else; **Expires after** shows "the workspace default" when empty. Saving such a step from the builder no longer pins its expiry at 72 hours.
- **A workflow's Dry run keeps the entry or event you tested with.** Pressing **Dry run** again used to go back to the default sample (the newest matching event) and reset **Testing with**. It now tests the one you last picked for that workflow, until you pick another or leave the page; if that entry or event has since gone, it falls back to the default.
- **The guided builder keeps a run input's `required: true`, default and description.** A manual trigger input that said `"required": true` (as the Screenplay Studio workflows do), or had a `default` or `description`, lost those when opened in the guided builder, which then reported them as things it could not show. The **required** box now writes `required: true` when the input already said so (or you changed the box), and settings the form has no field for are carried through unchanged. An input that never said is still required, as before. Each input in **Ask when it runs** also has a **Default** box now (text, a number, an entry's slug, or one of the options), which the Run form fills in and a run started without a value uses.

