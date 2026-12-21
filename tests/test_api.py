"""Run with python -m unittest discover -v. Every test gets its own SQLite file."""

import hashlib
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient

from kudos.app import create_app
from kudos.db import connect, create_user


PASSWORD = "test-only password"
PERSON = {"id", "name", "team", "avatar"}
POST = {"id", "sender", "recipient", "message", "badge", "created_at", "like_count", "liked"}


class KudosAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Hash passwords once. Copy only the provisioned users, never a live database.
        cls.template = Path(cls.enterClassContext(TemporaryDirectory())) / "template.db"
        create_app(db_path=cls.template, demo=False, secure=False)
        with closing(connect(cls.template)) as db, db:
            cls.ada = create_user(db, "ada@example.org", PASSWORD, "Ada", "Support")
            cls.ben = create_user(db, "ben@example.org", PASSWORD, "Ben", "Platform")
            cls.admin = create_user(db, "cam@example.org", PASSWORD, "Cam", "People", "admin")
            cls.inactive = create_user(db, "dan@example.org", PASSWORD, "Dan", "Platform")
            db.execute("UPDATE users SET active = 0 WHERE id = ?", (cls.inactive,))

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / "test.db"
        with closing(connect(self.template)) as source, closing(connect(self.path)) as target:
            source.backup(target)
        self.app = create_app(db_path=self.path, demo=False, secure=False)
        self.db = self.enterContext(closing(connect(self.path)))

    def client(self, name=None, *, app=None, **options):
        client = self.enterContext(
            TestClient(app or self.app, headers={"X-Kudos-Request": "1"}, **options)
        )
        if name:
            self.api(client, "POST", "/api/login", email=f"{name}@example.org", password=PASSWORD)
        return client

    def api(self, client, method, path, status=200, **data):
        response = client.request(method, path, json=data or None)
        self.assertEqual(response.status_code, status, f"{method} {path}: {response.text}")
        if status == 204:
            self.assertEqual(response.content, b"")
            return
        self.assertIn("no-store", response.headers.get("cache-control", ""))
        payload = response.json()
        if status >= 400:
            self.assertIsInstance(payload["detail"], str)
            self.assertTrue(payload["detail"].strip())
        return payload

    def post(self, client, message="Thanks", **extra):
        data = {"recipient_id": self.ben, "message": message, **extra}
        return self.api(client, "POST", "/api/kudos", 201, **data)["id"]

    def feed(self, client, scope="all"):
        return self.api(client, "GET", f"/api/kudos?scope={scope}")["items"]

    def test_anonymous_and_invalid_credentials(self):
        visitor = self.client()
        self.assertEqual(self.api(visitor, "GET", "/api/session"), {"user": None, "demo": False})
        for path in ("colleagues", "kudos", "kudos?scope=hidden"):
            self.api(visitor, "GET", f"/api/{path}", 401)
        self.api(visitor, "POST", "/api/demo", 404, role="admin")
        errors = [
            self.api(visitor, "POST", "/api/login", 401, email=email, password=password)["detail"]
            for email, password in (
                ("ada@example.org", "incorrect password"),
                ("absent@example.org", PASSWORD),
                ("dan@example.org", PASSWORD),
            )
        ]
        self.assertEqual(len(set(errors)), 1)

    def test_session_storage_cookie_and_logout(self):
        client = self.client(base_url="https://testserver")
        start = int(time.time())
        credentials = {"email": "ADA@example.org", "password": PASSWORD}
        response = client.post("/api/login", json=credentials)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["set-cookie"].lower()
        for flag in ("httponly", "samesite=", "secure"):
            self.assertIn(flag, cookie)
        user = self.api(client, "GET", "/api/session")["user"]
        self.assertEqual(user.keys(), PERSON | {"role"})
        self.assertEqual((user["id"], user["role"]), (self.ada, "employee"))
        token = client.cookies["kudos_session"]
        session = self.db.execute("SELECT * FROM sessions").fetchone()
        self.assertEqual(session["token_hash"], hashlib.sha256(token.encode()).hexdigest())
        self.assertGreaterEqual(session["expires_at"], start + 8 * 3600)
        self.assertLessEqual(session["expires_at"], int(time.time()) + 8 * 3600)
        self.api(client, "POST", "/api/logout", 204)
        self.assertNotIn("kudos_session", client.cookies)
        client.cookies.set("kudos_session", token)
        self.api(client, "GET", "/api/kudos", 401)

    def test_expired_session_and_deactivated_account_lose_access(self):
        ada, ben = self.client("ada"), self.client("ben")
        with self.db:
            self.db.execute("UPDATE sessions SET expires_at = 0 WHERE user_id = ?", (self.ada,))
            self.db.execute("UPDATE users SET active = 0 WHERE id = ?", (self.ben,))
        for client in (ada, ben):
            self.assertIsNone(self.api(client, "GET", "/api/session")["user"])
            self.api(client, "GET", "/api/colleagues", 401)
            self.api(client, "GET", "/api/kudos", 401)

    def test_write_header_is_required_on_every_route(self):
        admin = self.client("cam")
        post_id = self.post(admin)
        path = f"/api/kudos/{post_id}"
        del admin.headers["X-Kudos-Request"]
        for method, endpoint, data in (
            ("POST", "/api/login", {"email": "ada@example.org", "password": PASSWORD}),
            ("POST", "/api/demo", {"role": "admin"}),
            ("POST", "/api/kudos", {"recipient_id": self.ben, "message": "Thanks again"}),
            ("PUT", f"{path}/heart", {"liked": True}),
            ("PATCH", path, {"is_visible": False, "reason": "Review"}),
            ("DELETE", path, {}),
            ("POST", "/api/logout", {}),
        ):
            with self.subTest(endpoint=endpoint, method=method):
                self.api(admin, method, endpoint, 403, **data)
        self.assertEqual(len(self.feed(admin)), 1)

    def test_cross_origin_writes_are_not_enabled(self):
        client = self.client()
        headers = {
            "Origin": "https://another.example.org",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "X-Kudos-Request, Content-Type",
        }
        preflight = client.options("/api/kudos", headers=headers)
        self.assertNotIn("access-control-allow-origin", preflight.headers)
        client.headers["X-Kudos-Request"] = "0"
        self.api(client, "POST", "/api/login", 403, email="ada@example.org", password=PASSWORD)

    def test_directory_and_recipient_validation(self):
        ada = self.client("ada")
        people = self.api(ada, "GET", "/api/colleagues")["items"]
        self.assertEqual([p["name"] for p in people], ["Ben", "Cam"])
        for person in people:
            self.assertEqual(person.keys(), PERSON)
        for recipient in (self.ada, self.inactive, 999999, 0, True):
            with self.subTest(recipient=recipient):
                self.api(ada, "POST", "/api/kudos", 422, recipient_id=recipient, message="Thanks")
        self.assertEqual(self.feed(ada), [])

    def test_trimmed_unicode_boundaries_and_plain_text(self):
        ada = self.client("ada")
        for message in ("", " \n\t ", "🎉" * 501):
            self.api(ada, "POST", "/api/kudos", 422, recipient_id=self.ben, message=message)
        self.post(ada, "x")
        self.post(ada, "  " + "🎉" * 500 + "\n")
        text = "Cheers <b>Ben</b>\n  for helping!"
        post_id = self.post(ada, f"  {text}\t")
        newest, maximum, minimum = self.feed(ada)
        self.assertEqual(maximum["message"], "🎉" * 500)
        self.assertEqual(minimum["message"], "x")
        self.assertEqual(newest.keys(), POST)
        self.assertEqual(newest["sender"].keys(), PERSON)
        self.assertEqual(newest["recipient"].keys(), PERSON)
        self.assertEqual(newest["sender"]["id"], self.ada)
        self.assertEqual(newest["recipient"]["id"], self.ben)
        self.assertEqual(newest["id"], post_id)
        self.assertEqual(newest["message"], text)
        self.assertEqual(newest["badge"], "star")
        self.assertIsInstance(newest["created_at"], int)

    def test_unexpected_fields_and_invalid_badges_are_rejected(self):
        ada = self.client("ada")
        self.api(ada, "GET", "/api/kudos?not_a_filter=1", 422)
        self.api(
            ada, "POST", "/api/kudos?unexpected=1", 422, recipient_id=self.ben, message="Thanks"
        )
        for extra in ({"sender_id": self.admin}, {"is_visible": False}, {"badge": "unknown"}):
            data = {"recipient_id": self.ben, "message": "Thanks", **extra}
            self.api(ada, "POST", "/api/kudos", 422, **data)
        self.assertEqual(self.feed(ada), [])
        cam = self.client("cam")
        post_id = self.post(ada)
        self.api(cam, "DELETE", f"/api/kudos/{post_id}", 422, unexpected=True)
        self.api(cam, "POST", "/api/logout", 422, unexpected=True)
        self.assertEqual(self.feed(cam)[0]["id"], post_id)

    def test_duplicate_window_and_rolling_limit(self):
        ada, cam = self.client("ada"), self.client("cam")
        now = int(time.time())
        with patch("kudos.posts.time.time", return_value=now) as clock:
            self.post(ada, "Thanks")
            clock.return_value = now + 1
            self.api(
                ada, "POST", "/api/kudos", 409,
                recipient_id=self.ben, message=" Thanks ", badge="bolt",
            )
            self.post(ada, "Thanks", recipient_id=self.admin, badge="heart")
            for badge in ("rocket", "flower", "trophy"):
                self.post(ada, f"Great {badge}", badge=badge)
            self.post(cam, "Thanks")
            self.api(ada, "POST", "/api/kudos", 429, recipient_id=self.ben, message="Sixth")
            # Only the first submission has expired at this point.
            clock.return_value = now + 60
            self.post(ada, "Thanks")
            self.api(ada, "POST", "/api/kudos", 429, recipient_id=self.ben, message="Seventh")
            self.assertEqual(len(self.feed(ada, "sent")), 6)

    def test_deletion_does_not_reset_posting_limits(self):
        ada, admin = self.client("ada"), self.client("cam")
        now = int(time.time())
        with patch("kudos.posts.time.time", return_value=now) as clock:
            first = self.post(ada, "Original")
            for i in range(4):
                self.post(ada, f"Thanks {i}")
            self.api(admin, "DELETE", f"/api/kudos/{first}", 204)
            clock.return_value = now + 59
            self.api(ada, "POST", "/api/kudos", 429, recipient_id=self.ben, message="Sixth")
            self.api(ada, "POST", "/api/kudos", 409, recipient_id=self.ben, message="Original")
            clock.return_value = now + 60
            self.post(ada, "Original")

    def test_simultaneous_duplicate_submissions_create_one_post(self):
        ada, retry = self.client("ada"), self.client()
        retry.cookies.update(ada.cookies)
        barrier = Barrier(2, timeout=5)

        def send(client):
            barrier.wait()
            payload = {"recipient_id": self.ben, "message": "Thanks"}
            response = client.post("/api/kudos", json=payload)
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(send, [ada, retry])), [201, 409])
        self.assertEqual(len(self.feed(ada)), 1)

    def test_pagination_on_tied_timestamps_and_filter_boundaries(self):
        ada, ben = self.client("ada"), self.client("ben")
        self.assertEqual(self.api(ada, "GET", "/api/kudos"), {"items": [], "next_before": None})
        # Seed a full page in each direction plus a thirteenth sent item.
        now = int(time.time())
        with self.db:
            for i in range(25):
                sender, recipient = (self.ada, self.ben) if i % 2 == 0 else (self.ben, self.ada)
                self.db.execute(
                    "INSERT INTO kudos(sender_id, recipient_id, message, badge, created_at) "
                    "VALUES (?, ?, ?, 'star', ?)", (sender, recipient, f"Post {i}", now)
                )
        for client, scope, expected in (
            (ada, "all", list(range(25, 0, -1))),
            (ada, "sent", list(range(25, 0, -2))),
            (ben, "received", list(range(25, 0, -2))),
            (ada, "received", list(range(24, 0, -2))),
        ):
            url = f"/api/kudos?scope={scope}"
            cursor = ""
            for start in range(0, len(expected), 12):
                page = self.api(client, "GET", url + cursor)
                ids = [item["id"] for item in page["items"]]
                self.assertEqual(ids, expected[start:start + 12])
                next_id = ids[-1] if start + 12 < len(expected) else None
                self.assertEqual(page["next_before"], next_id)
                cursor = f"&before={ids[-1]}"
        for query in ("scope=unknown", "before=0", "before=-1", "before=abc"):
            self.api(ada, "GET", f"/api/kudos?{query}", 422)

    def test_hearts_count_distinct_employees_and_are_reversible(self):
        ada, ben = self.client("ada"), self.client("ben")
        path = f"/api/kudos/{self.post(ada)}/heart"
        for client, liked, count in (
            (ben, True, 1), (ben, True, 1), (ada, True, 2), (ben, False, 1), (ben, False, 1)
        ):
            result = self.api(client, "PUT", path, liked=liked)
            self.assertEqual(result, {"liked": liked, "like_count": count})
        self.assertTrue(self.feed(ada)[0]["liked"])
        self.assertFalse(self.feed(ben)[0]["liked"])
        self.api(ben, "PUT", path, 422, liked="false")

    def test_moderation_rechecks_current_role(self):
        ada, cam = self.client("ada"), self.client("cam")
        path = f"/api/kudos/{self.post(ada)}"
        with self.db:
            self.db.execute("UPDATE users SET role = 'employee' WHERE id = ?", (self.admin,))
        for client in (ada, cam):
            self.api(client, "GET", "/api/kudos?scope=hidden", 403)
            self.api(client, "PATCH", path, 403, is_visible=False, reason="Private")
            self.api(client, "DELETE", path, 403)
        self.assertEqual(len(self.feed(ada)), 1)

    def test_hide_and_restore_across_every_feed(self):
        ada, ben, cam = self.client("ada"), self.client("ben"), self.client("cam")
        older = self.post(ada, "First")
        newer = self.post(ada, "Second")
        path = f"/api/kudos/{older}"
        self.api(cam, "PATCH", path, 422, is_visible=False)
        for reason in (None, "", "  ", "x" * 201):
            self.api(cam, "PATCH", path, 422, is_visible=False, reason=reason)
        self.api(cam, "PATCH", path, 204, is_visible=False, reason=" " + "x" * 200 + " ")
        self.api(cam, "PATCH", path, 409, is_visible=False, reason="Again")
        self.api(ben, "PUT", f"{path}/heart", 404, liked=True)
        for client in (ada, ben, cam):
            for scope in ("all", "sent", "received"):
                self.assertNotIn(older, [item["id"] for item in self.feed(client, scope)])
        hidden, = self.feed(cam, "hidden")
        self.assertEqual(hidden["id"], older)
        self.assertEqual(hidden["reason_for_moderation"], "x" * 200)
        self.assertIsInstance(hidden["moderated_at"], int)
        self.api(cam, "PATCH", path, 204, is_visible=True)
        self.api(cam, "PATCH", path, 409, is_visible=True)
        self.assertEqual(self.feed(cam, "hidden"), [])
        for client, scope in ((ada, "all"), (ada, "sent"), (ben, "received")):
            items = self.feed(client, scope)
            self.assertEqual([item["id"] for item in items], [newer, older])
            self.assertEqual(items[1].keys(), POST)
        private = self.db.execute(
            "SELECT moderated_at, moderated_by, reason_for_moderation FROM kudos WHERE id = ?",
            (older,),
        ).fetchone()
        self.assertEqual(tuple(private), (None, None, None))
        audit = self.db.execute("SELECT action FROM moderation_log ORDER BY id")
        self.assertEqual([r["action"] for r in audit], ["hide", "restore"])

    def test_failed_audit_write_rolls_back_the_hide(self):
        # Simulate an unavailable audit log after the post has been updated.
        cam = self.client("cam", raise_server_exceptions=False)
        post_id = self.post(cam)
        self.db.execute("""
            CREATE TRIGGER audit_unavailable BEFORE INSERT ON moderation_log
            BEGIN SELECT RAISE(ABORT, 'private database failure'); END
        """)
        with self.assertLogs("uvicorn.error", level="ERROR") as logs:
            response = self.api(
                cam, "PATCH", f"/api/kudos/{post_id}", 500,
                is_visible=False, reason="Internal note",
            )
        for output in (response["detail"], "\n".join(logs.output)):
            self.assertNotIn("private database failure", output)
            self.assertNotIn("Internal note", output)
        self.assertEqual(self.feed(cam)[0]["id"], post_id)
        self.assertEqual(self.feed(cam, "hidden"), [])

    def test_permanent_deletion_cascades_and_retains_only_audit_metadata(self):
        ada, cam = self.client("ada"), self.client("cam")
        post_id = self.post(ada, "Confidential thank-you")
        path = f"/api/kudos/{post_id}"
        self.api(ada, "PUT", f"{path}/heart", liked=True)
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            self.api(cam, "PATCH", path, 204, is_visible=False, reason="Private reason")
            self.api(cam, "DELETE", path, 204)
        log = "\n".join(logs.output)
        self.assertNotIn("Private reason", log)
        self.assertNotIn("Confidential thank-you", log)
        self.api(cam, "DELETE", path, 404)
        self.api(ada, "PUT", f"{path}/heart", 404, liked=True)
        self.assertEqual(self.feed(cam, "hidden"), [])
        self.assertEqual(self.feed(ada), [])
        self.assertIsNone(self.db.execute("SELECT * FROM kudos").fetchone())
        self.assertIsNone(self.db.execute("SELECT * FROM hearts").fetchone())
        events = self.db.execute("SELECT * FROM moderation_log ORDER BY id").fetchall()
        self.assertEqual([event["action"] for event in events], ["hide", "delete"])
        fields = {"id", "actor_id", "kudos_id", "action", "created_at"}
        for event in events:
            self.assertEqual(set(event.keys()), fields)
            self.assertEqual((event["actor_id"], event["kudos_id"]), (self.admin, post_id))
        self.assertGreater(self.post(ada, "New thank-you"), post_id)

    def test_demo_accounts_are_opt_in_and_separate(self):
        demo = create_app(db_path=self.directory / "demo.db", demo=True, secure=False)
        client = self.client(app=demo)
        for role in ("employee", "admin"):
            session = self.api(client, "POST", "/api/demo", role=role)
            self.assertTrue(session["demo"])
            self.assertEqual(session["user"]["role"], role)
            self.assertTrue(self.feed(client))
            self.api(client, "POST", "/api/logout", 204)
        self.assertEqual(self.feed(self.client("ada")), [])

    def test_restart_preserves_posts_and_rejects_demo_mode_on_an_employee_db(self):
        post_id = self.post(self.client("ada"))
        with self.assertRaises(RuntimeError):
            create_app(db_path=self.path, demo=True, secure=False)
        restarted = create_app(db_path=self.path, demo=False, secure=False)
        self.assertEqual(self.feed(self.client("ben", app=restarted))[0]["id"], post_id)
