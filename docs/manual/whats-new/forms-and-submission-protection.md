# Forms and submission protection

An entry type with `capabilities.submittable: true` is a form: a public POST to its submit URL becomes an `inbox` entry of that type, after rate limiting, a honeypot, CAPTCHA, schema validation and a spam policy you set once per platform and override per workspace.

## What it does

- A submittable entry type **is** the form; a submission **is** an entry (`status: "inbox"`, `created_by: null`). It uses the type's own field schema, so the site renders the form from the same schema the submission validates against.
- The submit path runs, in order: **rate limit** (per IP, per type, only when `rateLimitMax` is set; `429` when exceeded) → **honeypot** (a filled hidden field returns success without storing anything) → **CAPTCHA** (`captchaToken` in the body, verified with the provider; `400` on failure) → **validation** against the type's `fields` schema (`400 Validation failed: …`) → **submission protection** → entry creation.
- **Submission protection** classifies the submission by the first email-looking value (a field literally named `email` is preferred). Reasons: `domain_not_allowed:<d>`, `blocked_domain:<d>`, `disposable_domain:<d>`, `personal_domain:<d>`. Subdomains match (`mail.example.com` matches `example.com`). A submission with no email address gets no domain reasons.
- What a suspicious verdict means depends on `mode`: `review` (default) still accepts the entry but lands it as `needs_review` with `metadata_json.submission.review_reasons`; `reject` returns `400`; `off` skips the checks. IPs or CIDRs in `exempt_ips` skip every check. IPs or CIDRs in `blocked_ips` are suspicious whatever they send (reason `blocked_ip:<address>`), including a submission with no email; an address on both lists is exempt. The address a submission came from is shown on it (Audience, Submissions).
- With `capture_client_info` on, `metadata_json.submission` also records `ip_address`, `user_agent`, `referer` and `received_at`.
- **Surge detection**: a per-form counter emits `submission_surge_detected` exactly once, on the submission that makes the count equal `surge_threshold` inside `surge_window_minutes`.
- The entry title comes from `titleTemplate` (Jinja over the submitted fields), else the first non-empty text value, else `<type name> submission <timestamp>`.
- When `notify` is on (default), the scoped `form_submission_received` event fires; `entry_created` still fires from the entry service but is not the notification event.
- **Where the submissions go** is a per-form setting, `destination`: **audience** (the default) lists them under Audience › Submissions and, as a default, unlists the type (*Show in content lists* off) so they stay out of your content; **entries** keeps them as ordinary entries to review and publish (see [Where a form's submissions go](#where-submissions-go)).

### Where a form's submissions go {#where-submissions-go}

Two settings under **Submission settings** (`capabilities.submission`):

- `destination`: `audience` (default) or `entries`. **Audience**: people writing to you, kept out of your content. Choosing it sets `capabilities.listed` to false (the type's *Show in content lists* switch) as a default, so the entries stay out of All entries, the status lists (Inbox, Needs review, Archive…), their counts, search, the AI index, the dashboard pipeline and publishing (`services/entry_listing.py`), and are read under **Audience › Submissions**; the switch can be turned back on, and then they show in both. **Entries**: content to review and publish, e.g. testimonials, in Entries › Inbox as before (choosing it sets `listed` to true).
- `kind`: `message` (default) or `signup`. **Message**: someone writing to you, listed under Submissions (when the destination is Audience). **Signup**: newsletter signups, listed under Audience › Subscribers (whatever the destination). See [Audience](audience.md#subscribers).

A form that stored neither gets both defaults, so existing forms are Audience message forms; a migration set `listed: false` on them. The submission itself is unchanged: an entry of the form's type, `inbox` or `needs_review`, with the same events, match field and notification, and a workflow or query that names the type (`entry_type: <slug>`) still finds it. An invalid value is refused on save (`422`). See [Audience](audience.md).

### One entry per person

Set `matchField` (in the editor: **Same person = same …**) to the field that identifies a submitter, usually `email`. A later submission whose value matches an existing entry of the type updates that entry instead of creating a second one:

- **Matching** trims whitespace; a value that looks like an email address also ignores case (` Ann@Example.com ` is `ann@example.com`). The newest matching entry of the same type in the workspace wins. An empty value never matches.
- **Fields**: new non-empty values replace the stored ones; blank values leave them alone, and the match field keeps its stored spelling. The title is unchanged.
- **Metadata**: `metadata_json.submission` keeps the first `received_at` and gains `last_received_at` and `submission_count` (2 on the first repeat). Other metadata (an integration's subscriber id, say) is kept.
- **Status** stays as it is (a confirmed, `published` signup stays published), except `archived` goes back to `inbox`: someone who left and signs up again is a new signup.
- **Events**: the entry service fires `entry_updated` (plus `entry_restored` when an archived entry reopens), not `entry_created`, before `form_submission_received`. That event carries `duplicate: true`, `existing_entry_id` and `previous_status`, so a workflow can skip someone already confirmed (`event.previous_status` `neq` `published`).
- **The visitor sees the same response** (success message, redirect, `submissionId`) whether they were new or already on the list.
- **A flagged submission never touches the existing entry.** It still lands as a new `needs_review` entry, with `matches existing entry <id>` added to its review reasons and `existing_entry_id` / `previous_status` on the event (`duplicate` stays `false`).

Without `matchField` every submission creates an entry, as before. Saving an entry type whose `matchField` isn't one of its fields, or removing that field from the schema while it is the match field, is refused (`400`).

## Where

| Surface | Path |
|---|---|
| Entry type editor, "Submission settings" fieldset (shown while **Submittable** is checked) | `/workspace/entry-types/{id}` |
| Platform defaults (**Admin → Settings → Submission Protection**) | `/admin/submission-protection` |
| Workspace override (**Settings → Publishing → Submission Protection**), with a per-field **Use platform default** checkbox | `/workspace/settings/submission-protection` |
| Submissions (destination **Audience**, the default) | Audience › Submissions, `/workspace/audience/submissions` |
| Submissions (destination **Entries**) | Entries list, status `inbox` or `needs_review` |

## How to use

1. Open the entry type, tick **Submittable**, and fill the submission settings (where the submissions go, success message, honeypot, CAPTCHA secret ref, rate limit, title template, and **Same person = same …** for one entry per person).
2. On the site, fetch the form definition and render it from `formSchema`. When `metadata.honeypotField` is non-null, include a hidden input with that name.
3. POST the field values as a JSON object to the submit URL with an API client token that has `write:public_entries` (**Submit Public Entries** under **Forms** on the client's form; **Submit Forms**, `write:form_submissions`, is also accepted).
4. React to `form_submission_received` in a workflow (see [Workflows](workflows.md)); the payload carries `flagged`, `review_reasons`, `status`, `ip_address` and `user_agent`, so a step can skip flagged entries or forward the IP.

```bash
export MARVIN_SITE_TOKEN=...   # the API client token
curl -X POST "$MARVIN/api/publish/my-site/forms/newsletter/submit" \
  -H "Authorization: Bearer $MARVIN_SITE_TOKEN" -H "Content-Type: application/json" \
  -d '{"email": "ann@example.com", "_website": ""}'
```

## API

| Method and path | Auth | Notes |
|---|---|---|
| `GET /api/publish/{workspace_slug}/forms/{slug}` | API client, `read:published_entries` | Returns `slug`, `name`, `description`, `formSchema` (the entry type's schema) and `metadata.successMessage` / `metadata.honeypotField`. |
| `POST /api/publish/{workspace_slug}/forms/{slug}/submit` | API client, `write:public_entries` or `write:form_submissions` | Body is the submitted fields. Returns `success`, `message`, `submissionId` (the entry id), `redirectUrl`. |
| `GET` / `PUT /api/admin/submission-protection` | Platform admin | Read or replace the platform defaults (`SubmissionProtectionSettings`). |
| `GET /api/admin/submission-protection/presets` | Platform admin | `{"disposable": [...], "personal": [...]}` bundled domain lists. |
| `GET /api/groups/{group_id}/preferences/submission-protection` | Workspace member | `platformDefaults`, `workspaceOverride`, `effective`. |
| `PATCH /api/groups/{group_id}/preferences` | Workspace ADMIN/OWNER | Set `submissionProtectionJson`; a `null` field inherits the platform default. |

Event payload `form_submission_received` (`EventFormSubmissionData`): `form_id`, `form_name`, `submission_id`, `submission_data`, `workspace_id`, `workspace_name`, `status`, `flagged`, `review_reasons`, `ip_address`, `user_agent` (the last two only when client capture is on), `duplicate`, `existing_entry_id`, `previous_status` (see [One entry per person](#one-entry-per-person)). `submission_surge_detected` carries `form_id`, `form_name`, `submission_count`, `threshold`, `window_minutes`. See [API reference](../api/index.md).

## Settings

`capabilities.submission` on the entry type (camelCase keys in `capabilities_json`):

| Key | Default | Purpose |
|---|---|---|
| `successMessage`, `redirectUrl` | none | Returned to the site after a submission. |
| `enableHoneypot`, `honeypotField` | `false`, `_website` | Hidden trap field; a filled value is dropped silently. |
| `enableCaptcha`, `captchaProvider`, `captchaSiteKey`, `captchaSecretRef` | `false`, `hcaptcha`, none, none | Providers offered: `hcaptcha`, `turnstile`, `recaptcha`. The site key is the widget's public key: with the CAPTCHA on, the published form carries `metadata.captcha` (`provider`, `siteKey`) so the site can show the widget (marvin-astro's `FormRenderer` does), and the widget's answer is submitted as `captchaToken`. The secret is a `{{SLUG}}` workspace-secret ref, never plaintext. With the CAPTCHA on, a submission without a valid token is refused (400), so switch it on only once the site shows the widget. |
| `rateLimitMax`, `rateLimitWindowSeconds` | off, `3600` | Per-IP limit for this type; the window is rounded down to whole minutes (minimum 1). |
| `notify` | `true` | Emit `form_submission_received`. |
| `titleTemplate` | none | Jinja title for the created entry, e.g. `Contact from {{ name }}`. |
| `matchField` | none | The field that identifies a submitter (e.g. `email`); a repeat updates their entry. See [One entry per person](#one-entry-per-person). |
| `destination` | `audience` | `audience` or `entries`: where the submissions go. See [Where a form's submissions go](#where-submissions-go). |
| `kind` | `message` | `message` or `signup`: what a submission is (Submissions or Subscribers). |

A setting's name is accepted and stored in either spelling (`enableCaptcha` or `enable_captcha`; a package or an API call often sends the second). The entry type page shows a form stored either way and saves it with one copy of each setting; before 2026-11-23 it showed a form stored with underscores as if nothing was set, and saving it wrote a second, contradicting copy.

Submission protection (platform defaults; every field overridable per workspace): `mode` (`review`), `blocked_domains`, `allowed_domains` (when non-empty, any other domain is flagged), `block_disposable_domains` (`true`), `block_personal_domains` (`false`), `capture_client_info` (`true`), `blocked_ips`, `exempt_ips`, `surge_threshold` (off), `surge_window_minutes` (`10`). Domains are lower-cased and a leading `@` is stripped.

## The old Forms system is retired {#retired-forms}

Before entry types could take submissions, a form was its own object. That system is gone: the `/api/platform/forms` routes (create, edit, delete, list submissions), the public fallback that served a form by its slug when no submittable entry type had it, the `form_created`, `form_updated`, `form_published`, `form_archived` and `form_deleted` events, the `read:forms`, `write:forms` and `read:form_submissions` permission keys, and the CLI's `platform forms` management commands. The public URLs above are unchanged for submittable entry types; a slug that only an old form had answers `404 Form not found`.

**To bring an old form back**, create a submittable entry type with the same slug and fields. The site keeps posting to the same URL.

**Nothing was deleted.** The `forms`, `form_submissions` and `form_rate_limits` tables stay, a full database backup includes them, and their rows are deleted with their workspace. A workspace export carries the old form definitions but never carried their submissions. No screen or route shows old submissions: an operator reads them from the database (the same query works on PostgreSQL and SQLite).

```sql
SELECT g.slug AS workspace, f.slug AS form, s.submitted_at, s.status, s.data_json, s.ip_address, s.user_agent
FROM form_submissions s
JOIN forms f ON f.id = s.form_id
JOIN groups g ON g.id = s.group_id
ORDER BY s.submitted_at DESC;
```

## Since

Forms-as-entry-types landed in v1.0.0-rc.42 (`c192c6c1`), rate limit and CAPTCHA in rc.45 (`0fdc23e2`), submission protection in rc.67 (`050277b4`), and the editor fieldset in rc.68 (`9dac064b`).

## Related

- [Workflows](workflows.md) — react to `form_submission_received` and `submission_surge_detected`.
- [Outgoing webhooks](outgoing-webhooks.md) — forward submissions to another system.
- [Glossary](../glossary.md)
