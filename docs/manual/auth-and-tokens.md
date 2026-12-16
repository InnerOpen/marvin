# Auth and tokens

Marvin has three credentials: a session for people using the admin, personal API tokens that act as a user, and API clients that a site or MCP client uses against one workspace. Secrets and variables cover the credentials your automations send to other systems.

## Signing in

`POST /api/auth/token` takes a username/password form, returns `{"access_token": …}` and also sets it as an HttpOnly cookie named by `AUTH_COOKIE_NAME` (default `marvin.access_token`). The admin frontend uses the cookie; `get_current_user` accepts either the cookie or `Authorization: Bearer <jwt>`. A session JWT lives `TOKEN_TIME` hours (default 48) and is signed with the server secret from `DATA_DIR/.secret` (generated on first production start). The admin's sign-in page also sends the visitor's address on to the API (Cloudflare's `CF-Connecting-IP`, else the connection's), and after a session expires the next page sends you back to sign in.

**Repeated failures are refused for a while.** After `SECURITY_MAX_LOGIN_ATTEMPTS` failed sign-ins (default 5) an account is refused for `SECURITY_LOGIN_LOCKOUT_MINUTES` (15), and from twice that many on for `SECURITY_LOGIN_LONG_LOCKOUT_MINUTES` (60) each time; it then clears by itself, and a successful sign-in clears the count. One client IP is refused the same way after `SECURITY_LOGIN_IP_MAX_FAILURES` failures (20) across any accounts. Failures are counted over `SECURITY_LOGIN_FAILURE_WINDOW_HOURS` (24), in the database, so a restart doesn't reset them. A refused sign-in answers `429 Too many sign-in attempts. Try again in N minutes.` with `Retry-After`, before any password is checked, and an account that doesn't exist is refused exactly like one that does (an account is counted by its user, so its username and email share one count). When an account starts being refused, the platform event **Repeated Login Failures** (`login_failed_multiple_times`) is sent: Admin → Platform alerts can email or push it. A platform admin can end every refusal at once with `POST /api/admin/users/unlock?force=true`. The client IP is Cloudflare's `CF-Connecting-IP` when present (Cloudflare overwrites it; a caller can't choose it), else the first `X-Forwarded-For` entry. A faked address can only dodge the per-IP count, never the per-account one.

**Password-reset emails are capped:** `SECURITY_PASSWORD_RESET_MAX_PER_HOUR` per address (3) and `SECURITY_PASSWORD_RESET_IP_MAX_PER_HOUR` per client IP (10). Past the cap the request gets the same answer but no email is sent, so the form can't flood someone's inbox.

**Reset links expire.** A link works for `SECURITY_PASSWORD_RESET_TOKEN_MINUTES` (60); after that it is refused ("This reset link has expired. Ask for a new one.") and deleted. Asking again replaces the earlier link, and the daily *Prune Revoked Tokens* task deletes expired ones. Every password set — registration, a reset, a change — must be at least `SECURITY_PASSWORD_MIN_LENGTH` characters (8).

Two external providers can replace the password check:

| Provider | Routes | Settings |
|---|---|---|
| OIDC | `GET /api/auth/oauth` starts the login, `GET /api/auth/oauth/callback` finishes it | `OIDC_AUTH_ENABLED`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_CONFIGURATION_URL`, `OIDC_SIGNUP_ENABLED`, `OIDC_USER_GROUP`, `OIDC_ADMIN_GROUP`, `OIDC_AUTO_REDIRECT`, `OIDC_PROVIDER_NAME`, `OIDC_REMEMBER_ME`, `OIDC_USER_CLAIM`, `OIDC_NAME_CLAIM`, `OIDC_GROUPS_CLAIM`, `OIDC_SCOPES_OVERRIDE`, `OIDC_TLS_CACERTFILE` |
| LDAP | the same `POST /api/auth/token` form, handled by the LDAP provider | `LDAP_AUTH_ENABLED`, `LDAP_SERVER_URL`, `LDAP_TLS_INSECURE`, `LDAP_TLS_CACERTFILE`, `LDAP_ENABLE_STARTTLS`, `LDAP_BASE_DN`, `LDAP_QUERY_BIND`, `LDAP_QUERY_PASSWORD`, `LDAP_USER_FILTER`, `LDAP_ADMIN_FILTER`, `LDAP_ID_ATTRIBUTE`, `LDAP_MAIL_ATTRIBUTE`, `LDAP_NAME_ATTRIBUTE` |

Self-registration is off unless `ALLOW_SIGNUP=true` (OIDC has its own `OIDC_SIGNUP_ENABLED`, default on).

**Admin groups.** With `OIDC_ADMIN_GROUP` or `LDAP_ADMIN_FILTER` set, membership decides the platform role at every sign-in through that provider: members become `SUPER_ADMIN`, everyone else becomes `NONE`, including an account that was made a super admin by hand. The last super admin is never demoted. With neither set, signing in changes no one's role. OIDC signs in only accounts whose sign-in method is OIDC: a matching username or email on any other account is refused.

## Roles

A user has one platform role, `NONE` or `SUPER_ADMIN`, and one workspace role per membership. Super admins pass every workspace-role check by default (`require_workspace_role(…, allow_platform_admin=True)`), The legacy `admin` and `is_superuser` flags grant nothing.

| Workspace role | Rank | Can (from `roles.py` helpers) |
|---|---|---|
| `OWNER` | 5 | everything an admin can |
| `ADMIN` | 4 | manage workspace settings, members, publishing (API clients), entry types and forms; AI tools that read or run settings; everything an editor can |
| `EDITOR` | 3 | create, edit, approve, publish and delete (move to the Trash, restore, delete forever) any entry; manage assets, resources (deleting moves them to the Trash too), collections and tags; read form submissions; AI write tools |
| `AUTHOR` | 2 | create entries and edit or delete their own until approved or published (never approve, publish or schedule one), upload assets, add tags |
| `VIEWER` | 1 | read; every content write answers 403 |

Managing members follows rank, as invitations do: nobody gives, changes or removes a role above their own, so an `ADMIN` cannot make someone `OWNER`, or demote or remove one. Owners and super admins can, and the last owner can never be removed or demoted.

The content routes enforce these with the helpers in `marvin.routes._base.checks` (`require_workspace_role`, `require_workspace_editor`, `require_workspace_admin`, `require_can_create_entry`, `require_can_edit_entry`), before anything is looked up, so a member below the gate gets 403 rather than a 404 that confirms an id exists. Reads of content (lists, gets, counts, collection members) are open to every member. The admin hides the create, edit and delete controls a role can't use and shows a read-only note instead. The full route table is in [Roles and permissions](reference/admin-model.md) (Content route gates).

**Workspace settings are admin-only.** Integrations (including running an action, a health check or an option list), outgoing and incoming webhooks, workflows, scheduled tasks, SMTP profiles, email event subscriptions and test sends, variables and secrets, AI providers and MCP servers, export and backups, and the invitation list need OWNER or ADMIN, for reads as well as writes; other members get 403 and the admin page shows an admins-only note. Member pages still read the integration provider catalog, webhook and task-type lists, secret slugs, email templates, workspace preferences and AI settings. Scheduling a platform maintenance task type (the `admin_only` ones) needs a platform super admin. Before rc.197 several of these settings routes and every content write had no role check.

**AI and MCP tools** follow the same roles: every write tool (`attach_*`, `detach_*`, `add_to_collection`, `remove_from_collection`, `import_asset`, `revise_entry`, `compose_entry`, `archive_entries`, `trash_entries`, `restore_entries`) needs EDITOR, and `list_scheduled_tasks`, `get_scheduled_task_history`, `list_workflows`, `get_workflow`, `workflow_authoring_guide`, `run_workflow`, `describe_event` and `get_ai_settings` need ADMIN, as do the workflow writes `draft_workflow` and `update_workflow_draft` (like creating a workflow in the editor). An AUTHOR's AI operation on an entry they can't edit returns its output without applying or staging it (`writeback: "not_permitted"`). See [Agents and Ask](whats-new/agents-and-ask.md).

The route dependencies are `require_workspace_owner`, `require_workspace_admin`, `require_workspace_editor`, `require_workspace_author`, `require_workspace_viewer` and `require_workspace_member`.

## Personal API tokens (`marvin_tk_`)

Create them from **Profile → Manage Tokens** (`/user/api-tokens`) or with `POST /api/users/self/api-tokens`; the same prefix offers list, get, `PATCH`, `DELETE` and `POST …/{token_id}/revoke`. Send it in the `Authorization: Bearer <token>` header. `get_current_user` detects the `SECURITY_TOKEN_PREFIX_USER` prefix, finds the token by a SHA-256 lookup of it (so a wrong token costs one query, not a bcrypt check per stored token; site-client tokens are found the same way), verifies its bcrypt hash (once: the process remembers a confirmed token for up to 5 minutes (`SECURITY_TOKEN_VERIFY_CACHE_TTL`, `SECURITY_TOKEN_VERIFY_CACHE_SIZE`; `0` TTL turns it off), keyed by its lookup and stored hash, so later requests skip bcrypt while the row query still refuses a revoked, disabled, rotated or deleted token at once) and updates `last_used_at`; the token then **is the user**. There are no scopes: a personal token can do exactly what its owner can do in each workspace, as decided by the workspace role above. Only the hash is stored, so the plaintext is available once: creating or rotating a token shows it in a dialog with a copy button and a warning that it won't be shown again, and wipes it from the page however the dialog is closed. Since rc.183 the token never goes into the page URL, where it used to end up in browser history and in the access logs of every proxy in between.

**Profile → Set up the CLI & MCP** (`/user/cli-and-mcp`, also linked from API Tokens) has the commands to install `@inneropen/marvin-cli`, sign it in with a personal token and a site client token, and add `@inneropen/marvin-mcp` to Claude Code or any MCP client, with this installation's public API address and the current workspace filled in. Tokens appear only as placeholders there.

## API clients (`marvin_sk_`)

An API client is a per-workspace credential for sites, `marvin-astro`, `marvin-mcp` and other readers of the publishing API. Manage them at **Settings → Publishing → Site Clients** (the **API Clients** page, `/publishing/clients`; the old `/site-clients` page redirects there) or with `/api/platform/api-clients` (`GET`, `POST`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`, `POST /{id}/rotate-token`, `GET /{id}/preview`). The token is returned by create and rotate only, and the admin shows it once in the same kind of dialog (never in the URL or the browser console). Each client's card offers **Edit** (name, description and permissions, saved with `PATCH`, so changing what a site may read no longer means a new token), **Preview**, **Rotate Token**, **Disable** / **Enable** and, on a disabled client only, **Delete**, which confirms with the client's last-used date. The API refuses to delete an enabled client (409 "Disable the client before deleting it."), so a live site's token can't vanish in one step. Every one of these routes, reads included, is for workspace `OWNER`s and `ADMIN`s and platform super admins (the shared `require_workspace_admin` gate, as for incoming webhooks); other members get 403, and the admin pages say so instead of listing clients. A platform-wide admin controller exists at `src/marvin/routes/admin/platform/site_clients_controller.py`, but the admin router does not mount it, so it is not reachable.

Permissions are a JSON map of key to boolean checked by `PermissionChecker` (`src/marvin/core/permissions.py`):

| Key | Grants | Default on create |
|---|---|---|
| `read:published_entries` | published entries | `true` |
| `read:collections` | collections | `true` |
| `read:draft_entries` | nothing: no publishing route checks it; `read:all_entries` grants drafts. No longer offered in the admin form | `false` |
| `read:all_entries` | every entry regardless of status | `false` |
| `write:public_entries` | public submit to a submittable entry type (**Submit Public Entries** in the form) | `false` |
| `write:form_submissions` | public form submit, like `write:public_entries` (**Submit Forms** in the form) | `false` |

The create and edit forms group the keys the routes check under **Content** and **Forms**, and list any other key a client holds under **Other** so it can be removed (see [Publishing API → Permission keys](whats-new/publishing-api.md#permission-keys)).

## Secrets and variables

Workspace **secrets** (`/api/groups/secrets`) never come back in a list or a read; **variables** (`/api/groups/variables`) are readable plain text. Creating, changing, deleting and revealing a secret (`POST /api/groups/secrets/{id}/reveal`, API only) are for workspace OWNERs and ADMINs and platform super admins, and so is the secret list (`GET /api/groups/secrets`: names, descriptions, dates). Other members can still list the slugs (`GET /api/groups/secrets/slugs`), which workflow and webhook forms offer, but never the values or the full list. Before rc.182 any member could create, overwrite or delete a secret, and before rc.183 reveal checked the legacy platform admin flag instead of the workspace role. Both are managed under **Settings → General → Environment** (`/workspace/settings/environment`). Both are referenced as `{{SLUG}}` in outgoing-webhook headers and bodies, workflow webhook steps, incoming-webhook `signing_secret_ref`, CAPTCHA settings, an integration's credential field and email templates. `services/secrets/resolver.py` resolves a secret first, then a variable. An unresolved slug is left as `{{SLUG}}` when `PRODUCTION=false` and replaced with a sentinel that drops the containing header when `PRODUCTION=true`.

`SECRET_BACKEND` selects where secret values live: `database` (default), `disk` (`SECRETS_DIR`, default `DATA_DIR/secrets/`), `env`, `vault` (`VAULT_ADDR`, `VAULT_TOKEN`, `VAULT_MOUNT`, `VAULT_PATH_PREFIX`) or `bitwarden` (`BITWARDEN_ACCESS_TOKEN`, `BITWARDEN_PROJECT_ID`, `BITWARDEN_API_URL`, `BITWARDEN_IDENTITY_URL`). The name is not case-sensitive; any other value stops the server at startup.

With `SECRET_BACKEND=env`, a workspace's `{{SLUG}}` reads `MARVIN_SECRET_<first 8 hex of the workspace id>_SLUG`, then `MARVIN_SECRET_SLUG`. It never reads a variable named just `SLUG`: rename any a workspace relied on. Platform secrets still read the bare name.

## Token security settings

| Setting | Default | Meaning |
|---|---|---|
| `SECURITY_TOKEN_PREFIX_USER` | `marvin_tk_` | prefix of personal tokens; also how the server tells a token from a JWT |
| `SECURITY_TOKEN_PREFIX_CLIENT` | `marvin_sk_` | prefix of API client tokens |
| `SECURITY_TOKEN_RANDOM_BYTES` | `32` | entropy; 32 bytes is a 43-character base64url body |
| `SECURITY_BCRYPT_ROUNDS` | `12` | bcrypt cost for passwords, personal tokens and client tokens |
| `SECURITY_TOKEN_VERIFY_CACHE_TTL` | `300` | seconds the process remembers an API token bcrypt has confirmed; `0` switches this off, so every request does the bcrypt check (negative counts as `0`) |
| `SECURITY_TOKEN_VERIFY_CACHE_SIZE` | `1000` | most tokens remembered at once, least recently used first out; minimum `1` |
| `SECURITY_MAX_LOGIN_ATTEMPTS` | `5` | failed sign-ins before an account is refused |
| `SECURITY_LOGIN_LOCKOUT_MINUTES` | `15` | how long an account (or IP) is refused |
| `SECURITY_LOGIN_LONG_LOCKOUT_MINUTES` | `60` | how long from twice the limit on |
| `SECURITY_LOGIN_IP_MAX_FAILURES` | `20` | failed sign-ins from one IP, across accounts, before it is refused |
| `SECURITY_LOGIN_FAILURE_WINDOW_HOURS` | `24` | how long failures are counted |
| `SECURITY_PASSWORD_RESET_MAX_PER_HOUR` | `3` | reset emails per address per hour |
| `SECURITY_PASSWORD_RESET_TOKEN_MINUTES` | `60` | how long a reset link works |
| `SECURITY_PASSWORD_MIN_LENGTH` | `8` | shortest password accepted anywhere |
| `SECURITY_PASSWORD_RESET_IP_MAX_PER_HOUR` | `10` | reset requests per client IP per hour |
| `TOKEN_TIME` | `48` | session JWT lifetime in hours |
| `AUTH_COOKIE_NAME` | `marvin.access_token` | session cookie |
| `MARVIN_COOKIE_SECURE` | unset | frontend only. Whether the session cookie carries `Secure`. Unset, the frontend decides per request from how the browser reached it: an `https:` request, or `X-Forwarded-Proto: https` from a TLS-terminating proxy, is `Secure`; plain HTTP (a NodePort) is not, because browsers drop `Secure` cookies over HTTP. The API's URL does not matter. Set `true` or `false` to force it. Chart: `extraEnv` |

!!! warning "`/openapi.json` stays public"
    `API_DOCS=false` sets `DOCS_URL` and `REDOC_URL` to `None`, which removes Swagger UI and ReDoc. `app.py` does not pass `openapi_url`, so FastAPI keeps serving the schema at `/openapi.json`.

## MCP and OAuth

The local `marvin-mcp` package authenticates with `MARVIN_SITE_CLIENT_TOKEN`, an API client token, plus `MARVIN_API_URL` and `MARVIN_WORKSPACE_SLUG`; MCP clients that call the platform API as a person use a personal token. OIDC is only a way to sign people into the admin. See [Marvin as an MCP server](whats-new/marvin-as-mcp-server.md).

A remote MCP server with OAuth sign-in, so that claude.ai, ChatGPT and Claude Code can connect without a stored token, is being built behind a platform switch that is off by default (Admin → Site Settings → Remote MCP, or `MCP_REMOTE_ENABLED`). So far only its discovery metadata exists: switched on, `/.well-known/oauth-authorization-server` and `/.well-known/oauth-protected-resource[/mcp]` name `PUBLIC_API_URL` as the issuer and `PUBLIC_API_URL/mcp` as the resource; switched off, they answer 404. In production it can't be switched on without `PUBLIC_API_URL`. The same card sets the token lifetimes (`MCP_ACCESS_TOKEN_MINUTES` 60, `MCP_REFRESH_TOKEN_DAYS` 30, `MCP_GRANT_MAX_DAYS` 180), extra https redirect URIs and whether clients may register themselves. Its tokens are accepted only at `/mcp`, never by the REST API.

The authorization server behind it works (switched on, as on dev): an MCP client registers itself (`POST /oauth/register`, redirect URIs limited to Claude's and ChatGPT's callbacks, loopback addresses on any port, and the policy's extras; 10 a hour per address), sends the browser to `/oauth/authorize` (PKCE S256 required, the resource must be `PUBLIC_API_URL/mcp` or a workspace's own `PUBLIC_API_URL/mcp/w/<slug>`, which offers that workspace only at consent and binds the token to it: it works at that address, or the same workspace's renamed slug, and not at `/mcp` or another workspace's address), which hands over to the consent page on the UI host, `/oauth/consent` (behind Cloudflare Access where it is in front of the UI). The page signs you in if needed, says which app asks (its own, unverified name) and where the approval goes back to (the verified host), and lets you pick one of your workspaces (one where AI from external MCP hosts is allowed) and Read-only or, with the Editor role, Read & write. Approve sends a single-use, five-minute code back to the app; only a signed-in session can approve, never a personal token. `POST /oauth/token` swaps the code (client secret by Basic or form, or none for a public client) for an access token (`marvin_at_`, an hour) and a refresh token (`marvin_rt_`, 30 days, replaced on every use); a used refresh token presented again after 30 seconds revokes the connection (`mcp_token_reuse_detected`), as does a code used twice. `POST /oauth/revoke` and losing your membership of the workspace end it too. Every approval is a connected app: **Profile → API Tokens → Connected apps** lists yours with Disconnect, and **Admin → People & access → Connected apps** lists everyone's. `mcp_connection_authorized`, `mcp_connection_revoked` and `mcp_token_reuse_detected` are platform events, always audited, never carrying a token. Refreshing dev from production revokes the copied connections.

`/mcp` is the MCP server itself (streamable HTTP). A connection sees Marvin's registry tools as the local `marvin-mcp` does with a personal token, through the same gates (the tool's role floor, the workspace's "External MCP hosts" switch, Marvin's permission matrix for its main agent, the AI budget, the bulk-write gate), narrowed by what was approved: a Read-only connection lists and runs read tools only, checked again on every call. Role and membership are read on every request, so a demotion counts at once, and turning off "External MCP hosts" for the workspace stops its connections (403). Tool names are the registry's (`find_entries`, `get_entry`, …); input schemas are the real ones, with read-only and destructive hints. It adds `compose_entry` for Read & write connections (a new draft in the inbox), ChatGPT's `search` and `fetch`, and `show_image` (the picture itself), and offers the seven prompts of the local server and resources (`marvin://workspace`, `marvin://collections`, `marvin://resources`, `marvin://entry-types`, `marvin://entries/{slug}` and the like). A session belongs to the connection that opened it; it lives in the backend's memory, so a deploy ends it and the client starts a new one. A connection may make 120 requests a minute (429 beyond). When the switch is on, **Profile → Command line & MCP** shows the address to add and the steps for claude.ai, Claude Code and ChatGPT. `show_image` points MCP Apps hosts at a viewer resource (`ui://marvin/image-viewer`) so the picture shows in the conversation; see [Marvin as an MCP server](whats-new/marvin-as-mcp-server.md). `upload_link` and `check_upload` (Read & write, Editor or above) let a chat get a photo into the library: a one-use, 15-minute link to `/mcp/upload#<secret>` on the API host, bound to the connection, its user and workspace, the secret kept in the URL fragment and stored hashed, re-checked on use; photos only, sniffed from the bytes. Details in the same page.
