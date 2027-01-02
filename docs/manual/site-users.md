# Site users

A workspace's website can sign people in through Marvin without making them Marvin users, and keep what they save private to them. It is off until a workspace turns it on. Nothing here changes how a public site reads published content.

## Who can sign in to a site

- **A site account:** a person invited by email who chooses a password. Accounts belong to one workspace: the same email on two workspaces is two unrelated accounts.
- **A workspace member:** anyone with a role in that workspace (Viewer to Owner) signs in with their own Marvin login. Only a membership of *this* workspace counts: not a membership elsewhere, and not a platform super admin's reach. A super admin who wants to see a site adds themselves as a member.

Registration is by invitation only. A sign-in is a separate kind of session (`marvin_ap_…`) that the admin API, the platform API and MCP refuse.

## Allowing it, Marvin-wide (Admin > Site settings > Site users)

Site sign-in is **off in a fresh Marvin**. A platform administrator allows it in Admin > Site settings > Site users (or with `SITE_USERS_ENABLED`). Until then a workspace is not offered it at all: the Site users tab leaves the workspace's Settings, the pages say it is not turned on, a workspace cannot switch it on, no site's routes or sign-in pages answer, and anyone already signed in is signed out. Switching it off later keeps everything the workspaces set up and the people they have; allowing it again brings it back (sign-ins that ended are not restored if the workspace itself turned sign-in off, but ones paused by the platform switch work again).

The same card holds a switch for the hosted sign-in pages, the lifetimes (a sign-in, the longest a sign-in can be refreshed, an invitation, the hand-over code), and the most one person may keep (records of one kind, file space, one file): a package can ask for less but never for more than these. Each blank box uses the environment's value (`SITE_USERS_*`).

## Turning it on (Settings > Site users)

1. Turn **Let people sign in on this site** on. Turning it off signs everyone out at once; turning it on again does not bring those sign-ins back.
2. That is all a site needs to start with. Marvin hosts a **sign-in page** for the workspace (the address is on the Site users page, with a Copy button). Invitation and password-reset emails link to it. Link to it from the site, or send it to people; nothing shows on the site itself until the site has pages of its own.

A site that wants its own look builds its own sign-in pages (see below). Then set the **site address** (`https://…`, no path) so the emails link to the site's pages instead of Marvin's, and give the site's API client the **Site Sign-in** permission (Settings > Publishing > API Clients). Both are optional.

### The page Marvin hosts

`/site/{workspace-slug}/sign-in` is the address. It is for **site accounts**: a team member's Marvin password is not accepted there (a team member signs in on the site itself, through the site's own server). Nearby are pages to accept an invitation, to ask for and use a password reset, and **your account**: what the administrators can see, a download of everything the person saved, delete my account, and sign out. It shows the workspace's name. A workspace with sign-in off, or one that does not exist, gets the same "Sign-in is not available" page, so the pages say nothing about which workspaces exist. The session is kept in a cookie for that one site, readable only by Marvin's server.

## What an admin sees

Admins and Owners see accounts, not contents.

- **Overview:** the switch, the numbers (accounts, signed up this week, locked now, disabled, invitations waiting, signed in now), last sign-up and last sign-in, and a table of everything the installed packages let people keep: how many records, how many people, how much space, how many files.
- **People:** each account with when it signed up, when it last signed in, its status (active, disabled, locked until…), how many sign-ins are open and what it has saved. Actions: disable or enable, sign out everywhere, unlock, make a team member, delete the account and everything it owns. Invitations waiting can be resent or withdrawn.
- **What's saved:** per kind of record, the count, the space, and, only where the package names a **display name** field (`ownership.adminLabel`), that name for each record. Nothing else inside a record and none of the files can be opened on these screens. (A workflow an Admin or Owner writes can read a person's record when that person saves it: see [What a workflow can do with a person's records](#what-a-workflow-can-do-with-a-persons-records).) A person can see exactly what admins can see (`GET /my/privacy`).
- **Locking:** five wrong passwords lock an email on that site for 15 minutes, ten for an hour (the security settings in Admin). This never counts against the Marvin admin sign-in. Unlock ends it now.

## Events, who acted, and what a person costs

- **Events.** A site's people cause events like any other: `app_account_signed_up`, `app_account_locked`, `app_account_status_changed`, `app_account_deleted`, `app_account_promoted`, `app_record_saved`, `app_record_deleted`, `app_file_uploaded` and `app_usage_cap_reached`. They appear in the event catalog under **Site users** and a workflow can start on any of them. They carry ids, kinds and sizes only: never an email, a name or anything inside a record or file, because the Event Log is open to every member of the workspace and events reach webhooks and email subscriptions. Record and file events are not written to the Event Log unless you turn that on for them in the audit settings.
- **Who acted.** Events, workflow runs and AI runs done for a site person carry that person (`app_account_id`). It follows the whole chain: an event a person's action sets off, the workflow it starts, and the AI runs that workflow makes all stay theirs. A workflow condition can test it: `event.actor_kind` is `account` (a site person), `member` (a Marvin user) or `system`, and `event.app_account_id` holds the account. "Only for site people" is `event.actor_kind eq account`.
- **What a person costs.** The People screen shows each person's AI runs and estimated cost this month; **Download** gives the same as a spreadsheet, and `GET /api/groups/app-users/usage?month=2026-12` returns it. The cost counts the AI and the integration calls (an image or speech service) done for that person, completed runs only.
- **A monthly cap per person.** Set it on the Site users page (empty means no cap). A run for a person who has reached it is refused before it starts, alongside the workspace's own monthly limit, and one `app_usage_cap_reached` event is sent that month.
- Deleting an account takes the attribution off its runs, so a deleted person's past spend drops out of these numbers.

## What a workflow can do with a person's records {#what-a-workflow-can-do-with-a-persons-records}

A workflow can work on a person's own records and files with a [Read or change a person's record](whats-new/workflows.md#a-persons-own-records)
step (`kind: "record"`). The step only ever acts **for the person whose action started the run**, on a run started by their own
`app_record_saved`, `app_record_deleted` or `app_file_uploaded`: the site account the event names, or the member whose record or file it is.
It can read one of that person's records, change its fields (checked as the website checks them), or keep a picture the workflow made as one
of their private files on a record. Another person's record is "not found", as on the website. A run with no person is refused, and so is
one for an account that is disabled or deleted. The person stays the same when the run waits for an approval.

Everything stays owner-only. An attached picture is a copy in `DATA_DIR/app_private` that only the person can download
(`GET /my/files/{id}`). The asset the workflow made stays in the workspace's assets, public as before. Nothing makes a record or a file
public. The picture copied must be one an earlier step of the same run made. The workflow's author must be an Admin or Owner.

What a read or an update returns is kept in the run's details, like any step's output; only Admins and Owners can open them. A later step
can pass it on: an approval's message (seen by the Editors who decide), an AI prompt, an email, a webhook or an integration. **Deleting an
account or "Delete my account and everything I own" does not remove the copies that workflow step outputs, parked runs and AI run logs
already hold.** An admin's dry run against a logged event previews as that event's person, with field names and refusals only, never values.

## Where things are kept, and the backups

Accounts and records are in Marvin's database, so database backups include them. **People's files are on the server's own disk** in `DATA_DIR/app_private`, never under the public `/assets` root.

The backup job copies them with the rest. Each file is mirrored to the backup target under `private/<workspace id>/<file id>` (never to the workspace's asset storage, which is public), once; a file whose row Marvin no longer has (a deleted file, account or workspace) is removed from the target on the next run, so a deleted person's file does not outlive the deletion there. Database backups still keep their own copies of rows until their retention ends. Restoring brings the files back with `python -m marvin.scripts.backup restore --into DIR` (`--skip-private-files` leaves them out). Set `BACKUP_PRIVATE_FILES=false` on the backup job to leave them out of backups: then back that folder up yourself, because after a restore without it every file's download is a 404. Backups are not encrypted, so the target holds these files as plain bytes like it holds the database.

The Site users screen says whether a backup target is set up. With none, the files are not backed up at all.

## What a package declares

A package can carry a `record_type` blueprint: what people own here. A record type has entry-style fields and an `ownership` block:

| Key | Meaning |
|---|---|
| `visibility` | `private` (only the owner). Nothing else is accepted yet. |
| `route` | the friendly path: `projects` serves `/my/projects` |
| `adminLabel` | one text field whose value admins may see as the record's name |
| `files` | `types` (for example `application/pdf`, `image/*`) and `maxSizeMb`; needed for `asset` / `asset-list` fields |
| `limits` | `maxRecordsPerAccount`, `maxRecordBytes`, `maxStorageMbPerAccount` |

A record type can also carry a `display` block (beside `ownership`, in the blueprint payload), which is how a site shows it: `title` (the tab or page heading, for example "Fabric shelf"), `intro`, `emptyText`, `icon` and `order` (a whole number, lowest first). It is presentation only, so an update may change it. A site reads it, with the route and the fields, from `GET /my/types` after a person signs in, and builds its pages from the answer instead of assuming what the workspace offers.

A package cannot declare a type that is public or publishable, cannot ask for `sharing` or `showcase` yet, and an update only adds: fields; more kinds of file for a type that already takes files (never fewer, never a bigger size); and file support itself for a type installed without it, when the newer package declares `ownership.files` (its `types` and `maxSizeMb`, and its `maxStorageMbPerAccount` if the type has no storage cap yet). Turning files on changes no record, field, limit or visibility a person already has, and every file stays private to its owner (`/my/files`). A package update says it ("now takes files (...)"), and an update preview reports it without changing anything. A type's other limits, its route and its visibility stay as installed. Removing a package keeps the record types and everyone's records.

## Signing in from the site's own pages (the hand-over)

A site with pages of its own can still use the sign-in Marvin hosts, and take the person's sign-in over once they are in. Set the **site address** first: it is the only place Marvin will ever send a sign-in back to.

1. Send the visitor to `https://<marvin>/site/<workspace-slug>/sign-in?redirect=<a page of the site>&state=<anything of the site's own>`. The redirect must be on the site address (same scheme, host and port, no credentials or fragment); anything else is ignored and the visitor stays on Marvin's page.
2. They sign in (or are already signed in) and come back to the redirect with `?code=…&state=…`. The `state` is yours, untouched: check it against what you sent.
3. The site's **server** spends the code, with its API client: `POST /api/app-users/{slug}/exchange` with `{"code": "…", "redirectUri": "<the same redirect>"}`. The answer is a session like a sign-in's (`sessionToken`, `expiresAt`, `me`). Keep the token in a cookie on the site's own domain.

A code works once, for a minute, for the address it was sent to; a wrong attempt spends it too. It dies with the hosted sign-in it came from, and spending it ends that hosted sign-in too (the site cannot sign someone out of Marvin's page, so it is not left open for the next person at a shared computer: signing in through the site again asks for the password). The redirect may not already carry a `code` or `state` of its own. The new session is the site's own, and the 30-day limit counts from the original sign-in. A person disabled, or a team member removed, in the meantime gets nothing.

### Passing a signed-in person on to another app of the workspace

A workspace can have a second tool with its own server and its own address (Pattern Studio's cutter next to its site). Give that tool its **own API client** with `app:signin` and `app:origin` (its address, e.g. `https://cutter.example`) in its permissions. The person signs in once, to the site, and the tool takes them from there:

1. The tool sends the visitor to the site with a `state` of its own (kept in a cookie on the tool's domain) and the page of the tool to come back to.
2. The site's **server**, which holds the person's session, calls `POST /api/app-users/{slug}/pass-on` with `{"redirectUri": "<a page at the tool's address>", "state": "…"}`. The redirect must be at the `app:origin` of an enabled client that can sign people in (same scheme, host and port, no credentials, fragment, `code` or `state`); the site's own address is not one. The answer is `{"location": …}`: the redirect with `?code=…&state=…`.
3. The visitor comes back to the tool, which checks the `state` and spends the code with **its own client**: `POST /exchange`, as above. The tool gets a separate session for the same person, with the same original sign-in date.

The person's sign-in to the site stays as it is (nothing ends), and the code dies with it. A code is for the kind of caller it was made for: an app's client cannot spend a hosted-page code, and the site's client cannot spend a code made for an app.

## For the site's developer (a site with its own pages)

All calls go to `/api/app-users/{workspace_slug}` from the site's **server** (never from a browser), with the API client in `Authorization: Bearer marvin_sk_…`, the person's session in `X-App-Session`, and the visitor's address in `X-App-Visitor-IP` (without it, failures are counted per email only). The browser keeps the session in a cookie on the site's own domain.

| Call | What it does |
|---|---|
| `POST /accept-invite` | token + password (+ `fullName`) makes the account |
| `POST /pass-on` | with the person's session: a one-time code for another app of the workspace (see above) |
| `POST /sign-in`, `/sign-out`, `/refresh` | sign-in returns `sessionToken`; a sign-in lasts at most 30 days |
| `GET /me`, `DELETE /me` | who is signed in; delete my account and everything I saved |
| `PATCH /me`, `POST /me/password` | change my name (blank clears it); change my password with the current one (my other sign-ins end; a wrong current password counts toward a lock). A team member signed in with their own login gets a 409: their name and password are their Marvin profile's. The email is not changed here |
| `POST /forgot-password`, `/reset-password` | the emailed link |
| `GET/POST /my/{route}`, `GET/PATCH/DELETE /my/{route}/{id}` | my records of one kind (`/my/records?type=` works for any) |
| `POST /my/files?type=…`, `GET/DELETE /my/files/{id}`, `GET /my/files` | my private files (send `Content-Length`; not chunked) |
| `GET /my/types` | what this site lets me keep: each kind's title, route, order and fields |
| `GET /my/export`, `GET /my/privacy`, `POST /claim` | everything I saved; what admins can see; a member brings an old site account's records across |

Another person's record or file answers 404, the same as one that does not exist.

## For whoever runs Marvin

- The hosted pages' server (Marvin's frontend) passes the visitor's address on, and the API counts wrong passwords per visitor from it, the way Marvin's own login does. That only works when the hop from the frontend to the API is in `TRUSTED_PROXIES` (the Helm values list the pod network). If it is not, every visitor looks like one address and twenty wrong passwords from anyone lock a workspace's hosted sign-in for a while. Check once after turning it on: a hosted sign-in should be counted against the visitor's own address, not the frontend's.
- Only the routes the hosted pages need exist on `/api/app-users-hosted/...` (sign in and out, who am I, name and password, hand-over, accept an invitation, reset, what the site keeps, the data download, delete my data). Records, files, refresh and claim are for a site's own server only.
- The migration that adds `app_account_id` to `event_log`, `ai_executions` and `automation_executions` is built for a big `event_log`: a `lock_timeout` of 15 seconds (it stops rather than queues behind a long query), the foreign keys added `NOT VALID` then validated, and the indexes partial and built `CONCURRENTLY`. It can be run again if it was interrupted. Take a backup first, as for any migration.
