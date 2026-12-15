# Marvin

Marvin is a headless CMS: a FastAPI backend with a per-workspace content model (entry types,
entries, collections, assets, resources), a public publishing API for sites, automation
(events, workflows, webhooks, scheduled tasks), installable integrations, and AI agents.
A TypeScript SDK (`@inneropen/marvin-sdk`), a CLI (`@inneropen/marvin-cli`), an MCP server
(`@inneropen/marvin-mcp`) and an Astro helper (`@inneropen/marvin-astro`) sit on top of it.

**Documentation:** https://inneropen.github.io/marvin/ — the manual, plus the
[SDK](https://inneropen.github.io/marvin/sdk/), [CLI](https://inneropen.github.io/marvin/cli/)
and [REST API](https://inneropen.github.io/marvin/api/) references.

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/); tasks run through [Task](https://taskfile.dev/).

    uv sync          # install, dev group included
    task --list      # everything else (dev services, frontend, tests, docs)
    task docs        # serve the manual at http://127.0.0.1:8000/marvin/

### Data access: repositories or the session

Two conventions exist today and new code should not add a third. A grep of `session.(query|execute|get|scalar|scalars|add|add_all|delete|merge)(`
(December 2026 audit, approximate) finds 177 of 363 files in `services/` and 45 of 113 in `routes/` using the session directly, against 39 service
files and 40 route files that call a repository. That is fine: most of the schema has no write rule worth a layer.

- **Use a repository (`src/marvin/repos/`, via `AllRepositories`) only for entities with real write invariants:** entries, entry types, collections,
  assets, resources, tags, users, groups, tokens and scheduled tasks. These repos own tenancy filtering and the checks a write must always pass
  (entry-type schema, rendering and capability validation; the `publish_at`/`published_at` rules). Create and update these rows through the repository, so the
  checks run. `services/entries/bulk_delete.py` writing `status` directly, and four places constructing `EntryTypes` rows by hand, are the
  cautionary examples: they skip or re-implement the repository's rules.
- **Everything else queries the session directly:** reporting and counts, sweeps and claims, logs and event rows, join and settings tables. Tenancy
  filtering is then yours: filter by workspace explicitly.
- **Dependencies point downward.** A repository must not import from `services/` or `routes/`, and a service must not import from `routes/`. If a
  repository needs a business rule, the rule belongs in the service that calls it (a function-local import to dodge a cycle is the symptom; several
  exist today and are being moved out).
- **When unsure,** ask whether a write to this table can leave data wrong if a caller forgets a check. If so, use or extend the repository. If not,
  use the session. Do not add a repository for a table without such a rule, and do not migrate existing session code into one without a reason.
  Commit policy differs (generic repositories commit, `RepositoryWorkspaceMembers` only flushes), so read a repository's write methods before
  batching several calls into one transaction.

A push to `main` releases. `develop` prereleases (`1.0.0-rc.N`) are cut on demand by semantic-release; see `CHANGELOG.md`.
