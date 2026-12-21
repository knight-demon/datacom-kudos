"""Fictional employee profiles and posts for the isolated local demo."""

import sqlite3
import time


PEOPLE = [
    ("Alex Morgan", "Product"),
    ("Priya Shah", "People & Culture"),
    ("Maya Chen", "Design"),
    ("Noah Williams", "Engineering"),
    ("Sofia Rivera", "Customer Success"),
    ("Jordan Brooks", "Operations"),
    ("Aisha Khan", "Engineering"),
    ("Luca Rossi", "Marketing"),
    ("Ellie Walker", "Design"),
    ("Leo Martins", "Product"),
    ("Hannah Kim", "Data"),
    ("Daniel Okafor", "Engineering"),
]

# Sender, recipient, badge, age in minutes, hearts, message.
POSTS = [
    (4, 3, "star", 8, 7,
     "Maya, the new onboarding flow is so thoughtful. You made a tricky first step feel effortless for our customers!"),
    (7, 12, "bolt", 24, 5,
     "Thanks for jumping in to debug that release with me. Your calm under pressure made all the difference."),
    (1, 5, "heart", 52, 12,
     "You turned a tough customer call into a real partnership. I learned so much just listening to you, Sofia."),
    (11, 1, "flower", 98, 4,
     "Thank you for making space for everyone's ideas in the roadmap session. That little change got the whole room talking."),
    (3, 8, "rocket", 170, 6,
     "That launch video! You captured the story behind the product in just 45 seconds. The whole team loved it."),
    (6, 7, "trophy", 242, 9,
     "Our build is six minutes faster thanks to your work on the test suite. That's a lot of time back for everyone."),
    (5, 9, "heart", 362, 3,
     "Thanks for joining our support rotation and turning feedback into fixes the very next day."),
    (2, 6, "star", 611, 5,
     "You made the new starters feel right at home. The buddy guide is already getting plenty of use."),
    (10, 11, "bolt", 810, 4,
     "That dashboard answered three questions in our planning session before anyone had to ask. Brilliant work."),
    (8, 2, "flower", 1060, 8,
     "Our team day was a joy, Priya. Thanks for thinking of the remote crew, right down to the snack boxes."),
    (1, 4, "trophy", 1340, 6,
     "Appreciate the clear handover notes while you were away. We shipped the update on time and without a hitch."),
    (12, 10, "rocket", 1510, 2,
     "Thanks for clearing the last blocker on our pilot. We have our first three teams on board!"),
    (9, 1, "star", 1720, 4,
     "Your sketch on the whiteboard was the missing piece. The prototype finally clicked for everyone."),
    (6, 3, "flower", 2125, 2,
     "I loved the way you walked us through the accessibility review. The checklist is going straight into our next sprint."),
    (7, 11, "heart", 2370, 3,
     "Thanks for showing me how to interpret the retention chart. I'm much more confident presenting it now."),
]


def seed(db: sqlite3.Connection) -> None:
    """Run once inside the database initializer's transaction."""
    for uid, (name, team) in enumerate(PEOPLE, 1):
        db.execute(
            """INSERT INTO users (id, name, team, email, avatar, role, password_hash)
               VALUES (?, ?, ?, ?, ?, ?, '!')""",
            (uid, name, team, f"person{uid}@example.invalid", str(uid),
             "admin" if uid == 2 else "employee"),
        )
    now = int(time.time())
    for sender, recipient, badge, age, count, message in reversed(POSTS):
        post = db.execute(
            """INSERT INTO kudos (sender_id, recipient_id, badge, created_at, message)
               VALUES (?, ?, ?, ?, ?)""",
            (sender, recipient, badge, now - 60 * age, message),
        ).lastrowid
        db.executemany(
            "INSERT INTO hearts (kudos_id, user_id) VALUES (?, ?)",
            ((post, uid) for uid in range(len(PEOPLE), len(PEOPLE) - count, -1)),
        )
