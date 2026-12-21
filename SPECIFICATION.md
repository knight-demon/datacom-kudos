# Kudos System Specification

**Version 1.1 · Approved for implementation**

Datacom graduate developer simulation · Internal employee portal

**Public repository** · <https://github.com/knight-demon/datacom-kudos>

## Scope and design review

> Create a feature for our internal web app that allows users to give 'kudos' to their colleagues. A user should be able to select another user from a list, write a short message of appreciation, and submit it. There should also be a public feed on the main dashboard where all recently submitted kudos are visible.

Here, *public* means visible to every signed-in employee. Only the project source and fictional demo data belong in the public repository.

The initial draft covered choosing a colleague, composing a message and reading recent posts. Reviewing the feed exposed a gap. An inappropriate post would remain visible unless someone edited the database. Version 1.0 adds an administrator story, a visibility flag, private moderation notes, a way to reverse a mistaken hide and a separate confirmation for permanent deletion. The server must apply visibility to every feed, including a user's own posts.

Version 1.1 clarifies R4. Hiding or deleting a post must preserve both posting limits for the remainder of the minute.

**Approval decision.** The architecture review accepted R1–R8 and the implementation plan below. The revised visibility rules, recovery path and administrator-only deletion are release requirements.

## Functional requirements

### User stories and acceptance criteria

| ID | User story | Acceptance criteria |
| --- | --- | --- |
| R1 | As an employee, I can sign in and out of the portal. | Active employees sign in with email and password. An invalid login gives a generic error. Anonymous, inactive and expired sessions cannot read the directory or any feed. Sign-out revokes the session. |
| R2 | As a sender, I can choose a colleague. | A searchable selector displays names and teams. It excludes inactive accounts and the sender. The server rejects an invalid recipient even if the client skips the selector. |
| R3 | As a sender, I can write a short thank-you and choose a sticker. | A live counter measures up to 500 Unicode code points after trimming outer whitespace. Reject empty, whitespace-only and overlong messages. Preserve interior line breaks. Treat all text as plain text. A star is the default sticker. |
| R4 | As a sender, I can submit once and see my kudos. | Disable submission while saving. On success, acknowledge the post and show it first on the team feed. On error, keep the draft and explain how to retry. The server rejects a repeat of the same trimmed text from the same sender to the same recipient within 60 seconds, even with a different sticker. Allow at most five successful posts per sender in a rolling minute. |
| R5 | As an employee, I can read recent kudos and find those I sent or received. | The dashboard shows recipient, sender, text, sticker and time in descending creation order. Show 12 posts at a time. A control loads older posts. Changing filters or refreshing starts a fresh page. Include empty, loading and recoverable error states. |
| R6 | As an employee, I can acknowledge a visible post with a heart. | The count reflects distinct employees. Setting the same state twice has no extra effect. Employees can remove their own hearts. Hidden or deleted posts cannot receive hearts. |
| R7 | As an administrator, I can hide or delete inappropriate kudos and undo an accidental hide. | Require a private reason of 1–200 trimmed characters to hide. Hidden posts disappear from all regular queries immediately and from clients on refresh. Administrators can inspect hidden posts and restore them to their original position. Confirm permanent deletion separately. Deleting removes the message and hearts. Keep an audit record without message text. Reject employee moderation requests on the server. |
| R8 | As a keyboard or mobile user, I can complete the same actions as a desktop user. | Support a single column at 360 px and a wider grid on desktop. Controls have accessible names and visible focus. Dialogs support Escape and return focus. Announce save and error feedback. |

### Boundaries

The standalone exercise uses provisioned accounts. Corporate single sign-on, email notifications, automatic language classification and private messaging are outside this release. The demo uses a separate, explicitly enabled database of fictional colleagues.

## Technical design

### Architecture and database schema

A same-origin FastAPI application serves HTML, CSS, JavaScript and a JSON API. SQLite stores persistent state. Use foreign keys on every connection, parameterized SQL and short transactions. Store times as UTC Unix seconds. The API exposes integer IDs and timestamps.

| Table | Columns and relationships |
| --- | --- |
| `users` | `id INTEGER PRIMARY KEY`, unique case-insensitive `email TEXT`, salted `password_hash TEXT`, `name TEXT`, `team TEXT`, `avatar TEXT`, `role TEXT` (employee or admin), `active BOOLEAN DEFAULT TRUE`. |
| `sessions` | `token_hash TEXT PRIMARY KEY`, `user_id INTEGER` → users, `expires_at INTEGER`. Only the browser receives the random session token. |
| `kudos` | `id INTEGER PRIMARY KEY AUTOINCREMENT`, `sender_id INTEGER` and `recipient_id INTEGER` → users, `message TEXT`, `badge TEXT`, `created_at INTEGER`, **`is_visible BOOLEAN NOT NULL DEFAULT TRUE`**, nullable `moderated_by INTEGER` → users, `moderated_at INTEGER`, `reason_for_moderation TEXT`. Constrain the message length and prohibit self-recognition. |
| `hearts` | Composite primary key `(kudos_id, user_id)`. Both columns reference their parent rows. Deleting a post cascades to its hearts. |
| `submission_window` | `sender_id INTEGER` → users and `fingerprint BLOB` form the primary key. The fingerprint identifies a recipient and trimmed message without storing the text. `expires_at INTEGER` ends the limit after 60 seconds. Remove expired entries on the next successful submission. |
| `moderation_log` | `id INTEGER PRIMARY KEY`, `kudos_id INTEGER`, `actor_id INTEGER` → users, `action TEXT` (hide, restore or delete), `created_at INTEGER`. The numeric post reference survives deletion and cannot be reused. Exclude the message and free-text reason. |

Hide sets visibility to false and records the actor, time and reason. Restore sets it to true and clears the private fields. Each change and its audit event commit together. Serialize write checks and inserts so concurrent retries cannot bypass duplicate protection.

### API endpoints

Responses use JSON. A public person contains `id`, `name`, `team` and an `avatar` key. Only the session adds the signed-in person's `role`. A post contains `id`, `sender`, `recipient`, `message`, `badge`, `created_at`, `like_count` and `liked`. Hidden results additionally include `reason_for_moderation` and `moderated_at`. Never include email, credential material or moderation notes in ordinary posts.

| Method and path | Request | Success |
| --- | --- | --- |
| GET `/api/session` | Optional cookie | 200 with `{user, demo}`. User is null when signed out. |
| POST `/api/login` | `{email, password}` | 200 with `{user, demo}` and a fresh session cookie. |
| POST `/api/demo` | `{role}` for a demo employee or admin | Same response as login. Disabled outside demo mode. |
| POST `/api/logout` | Current cookie | 204, revoke session and clear cookie. |
| GET `/api/colleagues` | Active session | 200 with `{items}` sorted by name. |
| GET `/api/kudos` | Optional `scope` (all, received, sent or admin-only hidden) and exclusive positive `before` ID | 200 with `{items, next_before}`. A null cursor marks the end. |
| POST `/api/kudos` | `{recipient_id, message, badge?}`. Badge is star, heart, flower, bolt, trophy or rocket. | 201 with `{id}`. Sender comes exclusively from the session. |
| PUT `/api/kudos/{id}/heart` | `{liked: boolean}` | 200 with `{liked, like_count}`. |
| PATCH `/api/kudos/{id}` | Admin sends `{is_visible: boolean, reason?}`. Require reason for hide. | 204 after hide or restore. |
| DELETE `/api/kudos/{id}` | Admin only | 204 after permanent deletion. |

Return a readable `detail` string for errors. Use 401 for expired or invalid credentials, 403 for insufficient permissions or missing request header, 404 for unavailable resources, 409 for duplicates or stale moderation state, 422 for invalid input and 429 for throttling. Unanticipated failures return a generic error.

### Frontend components

- The sign-in screen restores an existing session or offers credentials. Only demo mode displays shortcuts for the two roles.
- The dashboard header holds the account menu and sign-out control. A prominent **Give kudos** button opens the composer. The feed switches between everyone, received and sent. Administrators also have a hidden-posts view.
- The composer loads colleagues, filters the list, tracks recipient, text and sticker, then sends one request. The feed reloads after success.
- Each card has a heart control. Administrators get an action menu for hide, restore or delete. Moderation dialogs collect a private reason or request confirmation. Refresh the current view after a change.

### Security, operations and performance

- Use salted password hashing and opaque, revocable eight-hour sessions. Cookies are HTTP-only and SameSite. Use Secure cookies over HTTPS. Recheck the active account and role on each request.
- Require `X-Kudos-Request: 1` for every state change. Keep cross-origin API access disabled. Reject unexpected input fields. Render untrusted values with DOM text APIs and restrict scripts to the same origin.
- Send `Cache-Control: no-store` on JSON responses. Use indexed visibility and ID queries, a cursor and a one-row lookahead for pagination. Fetch people with the posts and index recent sender activity. Keep the small employee directory in the composer only while needed.
- Log operational failures and moderation actions without credentials, cookies, message text or private reasons. Return safe errors. A client can retry a failed load or refresh a stale view.

## Implementation plan

| Stage | Depends on | Deliverable and verification |
| --- | --- | --- |
| 1. Data foundation | Approved design | Schema, indexes, database initialization and isolated fictional seed data. Check persistence and constraints. |
| 2. Identity | 1 | Account provisioning, login, cookie sessions, role checks, logout. Verify unauthenticated requests, expiry and revocation. |
| 3. Core feature | 2 | Directory, creation, filtered pagination and hearts. Test 0, 1, 500 and 501 characters, invalid recipients, repeat submissions and throttling. |
| 4. Moderation | 3 | Admin-only transitions, private fields and audit trail. Check every employee feed, restoration, deletion and forbidden actions. |
| 5. Interface | API contracts from 2–4 | Sign-in, responsive dashboard, composer, feedback and moderation. Exercise employee and administrator flows with keyboard and mobile layouts. |
| 6. Release | 1–5 | Run automated tests and browser checks. Publish source, this specification and setup instructions. Exclude databases, credentials and generated caches. |

**Deployment.** Run the demo locally with fictional data. For a real installation, use a separate persistent database, provision accounts, disable demo mode, terminate TLS and enable secure cookies. Back up SQLite and test restore procedures. Check login, post visibility and moderation after deployment. A multi-instance rollout would require shared storage and coordinated rate limiting.
