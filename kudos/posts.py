"""Create and page kudos, set hearts and perform audited moderation."""

import hashlib
import logging
import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, field_validator

from .auth import Admin, Database, Member, Payload, person, require_admin

router = APIRouter(prefix="/api/kudos")
logger = logging.getLogger("uvicorn.error")
PAGE_SIZE = 12


def _decimal_id(value):
    # Path and query parameters arrive as text. Reject decimal fractions.
    if isinstance(value, str) and not value.isdecimal():
        raise ValueError("Expected an integer ID")
    return value


ID = Annotated[int, Field(gt=0, le=2**63 - 1), BeforeValidator(_decimal_id)]


class FeedQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["all", "sent", "received", "hidden"] = "all"
    before: ID | None = None


class NewPost(Payload):
    recipient_id: ID
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    badge: Literal["star", "heart", "flower", "bolt", "trophy", "rocket"] = "star"

    @field_validator("message")
    @classmethod
    def valid_text(cls, text: str) -> str:
        if "\0" in text:
            raise ValueError("Invalid character")
        return text


class Heart(Payload):
    liked: bool


class Moderation(Payload):
    is_visible: bool
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=200)
    ] | None = None


@router.get("")
def feed(query: Annotated[FeedQuery, Query()], user: Member, db: Database):
    hidden = query.scope == "hidden"
    if hidden:
        require_admin(user)
    # Only constant SQL fragments go into the query. Values always use bindings.
    where = ["k.is_visible = :visible"]
    if query.scope == "sent":
        where.append("k.sender_id = :viewer")
    if query.scope == "received":
        where.append("k.recipient_id = :viewer")
    if query.before is not None:
        where.append("k.id < :before")
    notes = ", k.reason_for_moderation, k.moderated_at" if hidden else ""
    rows = db.execute(
        f"""SELECT k.id, k.message, k.badge, k.created_at {notes},
                   s.id sender_id, s.name sender_name,
                   s.team sender_team, s.avatar sender_avatar,
                   r.id recipient_id, r.name recipient_name,
                   r.team recipient_team, r.avatar recipient_avatar,
                   (SELECT COUNT(*) FROM hearts WHERE kudos_id = k.id) like_count,
                   EXISTS(SELECT 1 FROM hearts WHERE kudos_id = k.id AND user_id = :viewer) liked
            FROM kudos k
            JOIN users s ON s.id = k.sender_id
            JOIN users r ON r.id = k.recipient_id
            WHERE {' AND '.join(where)}
            ORDER BY k.id DESC LIMIT :limit""",
        {
            "viewer": user["id"],
            "visible": not hidden,
            "before": query.before,
            "limit": PAGE_SIZE + 1,
        },
    ).fetchall()
    items = []
    for row in rows[:PAGE_SIZE]:
        item = {
            "id": row["id"],
            "sender": person(row, "sender_"),
            "recipient": person(row, "recipient_"),
            "message": row["message"],
            "badge": row["badge"],
            "created_at": row["created_at"],
            "like_count": row["like_count"],
            "liked": bool(row["liked"]),
        }
        if hidden:
            item["reason_for_moderation"] = row["reason_for_moderation"]
            item["moderated_at"] = row["moderated_at"]
        items.append(item)
    return {"items": items, "next_before": items[-1]["id"] if len(rows) > PAGE_SIZE else None}


@router.post("", status_code=201)
def create_post(data: NewPost, user: Member, db: Database):
    uid = user["id"]
    if data.recipient_id == uid or not db.execute(
        "SELECT 1 FROM users WHERE id = ? AND active = 1", (data.recipient_id,)
    ).fetchone():
        raise HTTPException(422, "Choose another active colleague.")
    now = int(time.time())
    # BEGIN IMMEDIATE in current_user serializes this check with the insert.
    db.execute("DELETE FROM submission_window WHERE expires_at <= ?", (now,))
    fingerprint = hashlib.sha256(f"{data.recipient_id}:{data.message}".encode()).digest()
    recent = db.execute(
        """SELECT COUNT(*) AS total, MAX(fingerprint = ?) AS duplicate
           FROM submission_window WHERE sender_id = ?""",
        (fingerprint, uid),
    ).fetchone()
    if recent["duplicate"]:
        raise HTTPException(409, "You already sent this message in the past minute.")
    if recent["total"] >= 5:
        raise HTTPException(429, "You can send five kudos per minute. Please try again shortly.")
    post = db.execute(
        """INSERT INTO kudos (sender_id, recipient_id, message, badge, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (uid, data.recipient_id, data.message, data.badge, now),
    )
    db.execute(
        "INSERT INTO submission_window (sender_id, fingerprint, expires_at) VALUES (?, ?, ?)",
        (uid, fingerprint, now + 60),
    )
    return {"id": post.lastrowid}


@router.put("/{post_id}/heart")
def set_heart(post_id: ID, data: Heart, user: Member, db: Database):
    visible = db.execute(
        "SELECT 1 FROM kudos WHERE id = ? AND is_visible = 1", (post_id,)
    ).fetchone()
    if not visible:
        raise HTTPException(404, "This post is unavailable. Refresh the feed.")
    key = (post_id, user["id"])
    if data.liked:
        db.execute(
            "INSERT INTO hearts (kudos_id, user_id) VALUES (?, ?) ON CONFLICT DO NOTHING", key
        )
    else:
        db.execute("DELETE FROM hearts WHERE kudos_id = ? AND user_id = ?", key)
    count = db.execute("SELECT COUNT(*) FROM hearts WHERE kudos_id = ?", (post_id,)).fetchone()[0]
    return {"liked": data.liked, "like_count": count}


def _audit(db: Database, post_id: int, actor: int, action: str, now: int):
    db.execute(
        "INSERT INTO moderation_log (kudos_id, actor_id, action, created_at) VALUES (?, ?, ?, ?)",
        (post_id, actor, action, now),
    )
    db.commit()
    logger.info("Moderation action=%s post=%d actor=%d", action, post_id, actor)


@router.patch("/{post_id}", status_code=204)
def moderate(post_id: ID, data: Moderation, admin: Admin, db: Database):
    if not data.is_visible and (not data.reason or "\0" in data.reason):
        raise HTTPException(422, "Enter a private reason of 1 to 200 characters.")
    row = db.execute("SELECT is_visible FROM kudos WHERE id = ?", (post_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "This post is unavailable.")
    if row["is_visible"] == data.is_visible:
        raise HTTPException(409, "Visibility has already changed. Refresh the feed.")
    now = int(time.time())
    if data.is_visible:
        db.execute(
            """UPDATE kudos SET is_visible = 1, moderated_by = NULL,
               moderated_at = NULL, reason_for_moderation = NULL WHERE id = ?""",
            (post_id,),
        )
    else:
        db.execute(
            """UPDATE kudos SET is_visible = 0, moderated_by = ?, moderated_at = ?,
               reason_for_moderation = ? WHERE id = ?""",
            (admin["id"], now, data.reason, post_id),
        )
    _audit(db, post_id, admin["id"], "restore" if data.is_visible else "hide", now)


@router.delete("/{post_id}", status_code=204)
def delete_post(post_id: ID, admin: Admin, db: Database, data: Payload | None = None):
    if not db.execute("DELETE FROM kudos WHERE id = ?", (post_id,)).rowcount:
        raise HTTPException(404, "This post is unavailable.")
    _audit(db, post_id, admin["id"], "delete", int(time.time()))
