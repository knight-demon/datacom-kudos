# Kudos

An employee recognition wall built for the Datacom graduate developer simulation. Colleagues send short thank-you notes, add stickers and react with hearts. Administrators can hide, restore or permanently delete a post.

[Public repository](https://github.com/knight-demon/datacom-kudos) · [Approved requirements and technical design](SPECIFICATION.md)

![The team wall with six illustrated employee thank-you cards](docs/dashboard.png)

## Run the local demo

Use Python 3.11 or newer. The frontend is plain HTML, CSS and JavaScript served by FastAPI. SQLite, illustrations and fonts are local. No Node build or external services are required.

**macOS or Linux**

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
KUDOS_DEMO=1 python -m uvicorn kudos.app:app --port 3000
```

**Windows PowerShell**

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:KUDOS_DEMO = '1'
.\.venv\Scripts\python.exe -m uvicorn kudos.app:app --port 3000
```

Open [localhost on port 3000](http://127.0.0.1:3000). Demo mode uses fictional people in `data/kudos-demo.sqlite3`. Anyone who can reach a demo server can choose either role. Keep it on localhost and use fictional data only.

### Try both roles

1. Choose **Continue as employee** to sign in as Alex. Click **Give kudos**, search for Priya Shah, write a message, select a sticker and send. The new card appears on the wall and under **Sent**.
2. Open the account menu, sign out and choose **Continue as administrator** to sign in as Priya. Check **Received**.
3. Open the card's three-dot menu. Select **Hide post**, enter a private reason and confirm. Refresh Alex's wall in a separate browser session to verify that the post is gone.
4. Open **Moderation** to inspect the hidden post. Restore it or confirm permanent deletion. The audit table retains the action, actor, post ID and time.

## Use individual accounts

Start a fresh terminal with demo mode off, activate the virtual environment and run the commands below from the project root. On Windows you can substitute `.\.venv\Scripts\python.exe` for `python`.

```sh
python -m kudos.create_user --name "Sam Lee" --email sam@example.org --team Product --avatar 4
python -m kudos.create_user --name "Jo Taylor" --email jo@example.org --team People --role admin --avatar 9
python -m uvicorn kudos.app:app --port 3000
```

The provisioning command prompts for each password twice. Use at least 12 characters. The employee database defaults to `data/kudos.sqlite3`. Set `KUDOS_DB` to the same persistent path for provisioning and serving if needed. The application stores salted scrypt password hashes and expires sessions after eight hours.

## Verification

With the virtual environment active, run the API and database tests from the repository root.

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -v
```

Tests create temporary databases. They cover account access, permissions, Unicode limits, duplicate submissions under concurrency, rate limits, cursor pagination, reactions, visibility in every feed, audit rollback, deletion and persistence. The walkthrough above also checks the browser experience. In the recipient selector, use the arrow keys and Enter to choose a person. Escape closes the list or dialog.

## Deployment notes

For an internal deployment, keep demo mode disabled, enforce HTTPS and set `KUDOS_SECURE=1`. Restrict database permissions, protect backups and throttle sign-in attempts at the gateway. Review authentication, retention and moderation policy with the portal owner before connecting real employee accounts. This standalone exercise uses local credentials and a single SQLite database.

### Project map

| Location | Purpose |
| --- | --- |
| [SPECIFICATION.md](SPECIFICATION.md) | Approved user stories, API, schema, security decisions and implementation plan |
| [kudos/app.py](kudos/app.py) | Application setup, security headers and error handling |
| [kudos/auth.py](kudos/auth.py) | Sessions, sign-in and the employee directory |
| [kudos/posts.py](kudos/posts.py) | Feed queries, posting, hearts and moderation |
| [kudos/schema.sql](kudos/schema.sql) | Tables, constraints and indexes |
| [kudos/static](kudos/static) | Responsive interface, original illustrations and local fonts |
| [tests/test_api.py](tests/test_api.py) | Automated acceptance and regression tests |

DM Sans and Bricolage Grotesque are distributed under the SIL Open Font License. Their [license files](kudos/static/fonts) accompany the fonts.
