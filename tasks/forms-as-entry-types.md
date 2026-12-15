# Forms → submittable entry types

Fold "forms" into entry_types: a form **is** a submittable entry type; a submission **is** an
entry of that type (`status="inbox"`, `created_by=null`). Reuse the field schema, the visual
schema builder, entry storage, the Entries list/detail, validation, and the event bus. The only
net-new piece is a public schema→form renderer (ported from the admin's `SchemaForm`).

Decisions (locked): renderer lives in **MarvinRenderersCore**; keep the submit URL
`/api/publish/{ws}/forms/{slug}/submit`; **no new field kinds** — infer `email`/`tel` input from a
`text` field's pattern/constraints in the renderer.

Notifications: keep emitting the scoped **`form_submission_received`** event from the submit path
(NOT `entry_created`, which fires for every entry and would over-notify). The existing template +
subscription keep working unchanged. `entry_created` still fires from `EntryService.create` for
other reactors.

A submission is an entry in the **inbox** (`status="inbox"`) — indistinguishable from any other
entry. No `FormSubmissions` row, no `Forms` row. Target end-state: **the `forms`, `form_submissions`,
and `form_rate_limits` tables are gone**; everything is `entry_types` + `entries`.

## Phase 1 — Backend: the collapse (forms become inbox entries) — DONE
- [x] `schemas/platform/entry_type_rendering.py`: added `SubmissionConfig` (success_message,
      redirect_url, enable_honeypot/honeypot_field, enable_captcha/captcha_provider/captcha_secret_ref,
      rate_limit_*, notify, title_template); hung off `CapabilitiesDefinition.submission`.
- [x] `core/permissions.py`: added `WRITE_PUBLIC_ENTRIES = "write:public_entries"`.
- [x] Public submit path (`routes/publish/forms_controller.py`): resolves `{slug}` against a
      **submittable entry type** first → honeypot → validate `data_json` against the type schema →
      `EntryService.create` (`status="inbox"`, `created_by=None`) → emit scoped `form_submission_received`.
      Legacy `Forms` fallback kept as a TRANSITIONAL bridge (removed in Phase 3).
- [x] Title derivation (`_derive_submission_title`: config template → first text value → type + time).
- [ ] Tests: submittable-type submit creates an inbox entry; validation rejects bad data (400);
      honeypot → silent success, no entry; `form_submission_received` fires.
- [ ] DEFERRED to Phase 1b: rate-limiting (needs `form_rate_limits.form_id` generalized to a
      subject_id, since it FK's to `forms.id`) + CAPTCHA (needs secret-ref resolution). Honeypot is
      the current bot gate.

## Phase 2 — Frontend: packaged schema→form renderer (MarvinRenderersCore)
- [x] `FormRenderer.astro` in MarvinRenderersCore — unstyled, plain field names, honeypot, built-in
      progressive-enhancement submit; text/textarea/select/number/boolean/date, infers email/tel.
      Typecheck + `astro check` + 38 tests green. **Published: `@inneropen/marvin-renderers-core@1.1.0-next.10`.**
- [x] Backend: publishing `GET /forms/{slug}` serves a submittable type's `formSchema` + metadata
      (successMessage, honeypotField). Pushed (`f189cced`), image built — **needs backend rollout**.
- [x] `mashandburnco`: added the dep; `lib/forms.ts` build-time schema fetch (MARVIN_* env, static
      fallback); **newsletter** panel now renders via `<FormRenderer>` (schema-driven, no hand-coded
      markup), styled back to the compact inline look via `:global`. Build green (26 pages), pushed.
- [ ] Contact form stays bespoke for now (project prefill + labeled/dynamic subject/project selects
      the generic renderer can't yet do). Swap it once FormRenderer learns labeled/dynamic `select`
      options + URL prefill. THEN it's lossless.

## Phase 3 — Retire the legacy Forms system (the data stays)
- [x] Public fallback removed: `/forms/{slug}` serves submittable entry types only (the live site's slugs
      `newsletter` and `inquiry` both are). `tests/test_public_form_url.py` pins that URL.
- [x] Deleted the platform forms controller, `FormRead`/`FormCreate`/`FormUpdate`/`FormSchemaDefinition`,
      the submission schema and both repos, `validate_form_submission`, `RateLimitService.check_limit`, the
      `form_*` management events' senders (the enum members stay for old Event Log rows).
- [x] Kept: the `Forms`, `FormSubmissions`, `FormRateLimits` models and tables (now registered in
      `db/models/platform/__init__.py`), workspace export/import of the definitions, the rate-limit sweep,
      the admin statistics count. **No drop migration**: supersedes the "tables are gone" end-state above.
- [ ] Not decided: dropping the tables, which would discard the old submissions.

## Review
(to be filled in as phases land)
