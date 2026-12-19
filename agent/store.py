"""One connection per worker. Public gateway helpers take its own transaction cursor."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .contracts import Incoming, now, uid


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)


def sql(c, query, args=()):
    c.execute(query if isinstance(c, sqlite3.Cursor) else query.replace("?", "%s"), args)
    return c


def reserve(c, e):
    sql(
        c,
        "INSERT INTO m2_threads(conversation,farmer,farm,incident) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
        (e.conversation_id, e.farmer_id, e.farm_id, e.incident_id),
    )
    authorize(c, e)


def authorize(c, e):
    owner = sql(
        c, "SELECT farmer,farm,incident FROM m2_threads WHERE conversation=?", (e.conversation_id,)
    ).fetchone()
    if owner != (e.farmer_id, e.farm_id, e.incident_id):
        raise PermissionError("wrong conversation")


def append(c, e, frame):
    authorize(c, e)
    if frame["conversation_id"] != e.conversation_id:
        raise PermissionError("wrong thread")
    seq = sql(
        c,
        "UPDATE m2_threads SET last_seq=last_seq+1 WHERE conversation=? RETURNING last_seq",
        (e.conversation_id,),
    ).fetchone()[0]
    frame = dict(frame, seq=seq)
    sql(
        c,
        "INSERT INTO m2_messages VALUES (?,?,?,?,?)",
        (e.conversation_id, seq, frame["message_id"], frame["type"], encode(frame)),
    )
    return frame


def lookup(c, e, mid):
    authorize(c, e)
    row = sql(
        c, "SELECT body FROM m2_messages WHERE conversation=? AND id=?", (e.conversation_id, mid)
    ).fetchone()
    return json.loads(row[0]) if row else None


def accept(c, e, raw):
    """S1 calls with a server-derived event, inside the queue outbox transaction."""
    msg = Incoming.model_validate(raw)
    if (msg.incident_id, msg.conversation_id, msg.message_id) != (
        e.incident_id,
        e.conversation_id,
        e.payload["message_id"],
    ):
        raise PermissionError("message mismatch")
    frame = msg.model_dump(exclude_none=True)
    if msg.type == "CONFIRMATION_RESPONSE":
        frame.pop("attachments", None)  # Absent on the strict S1 decision wire shape.
    existing = lookup(c, e, msg.message_id)
    if existing:
        if existing != dict(frame, seq=existing["seq"]):
            raise ValueError("message ID conflict")
        return existing, False
    return append(c, e, frame), True


def history(c, e, after=0):
    authorize(c, e)
    rows = sql(
        c,
        "SELECT body FROM m2_messages WHERE conversation=? AND seq>? ORDER BY seq LIMIT 51",
        (e.conversation_id, after),
    ).fetchall()
    items = [json.loads(row[0]) for row in rows[:50]]
    return dict(items=items, next_seq=items[-1]["seq"] if items else after, has_more=len(rows) > 50)


class Store:
    def __init__(self, dsn=":memory:", *, initialized=False):
        self.pg = dsn.startswith(("postgresql://", "postgres://"))
        if self.pg:
            import psycopg2

            self.db = psycopg2.connect(dsn, connect_timeout=5)
            self.row_write("SET statement_timeout = 10000")
        else:
            self.db = sqlite3.connect(dsn, timeout=10)
        self.shared = initialized
        if not initialized:
            self.init()
        elif self.row("SELECT version FROM shared_revision") != ("phase1-001",):
            raise RuntimeError("Unexpected shared schema")

    def init(self):
        with self.tx() as c:
            if self.pg:
                sql(c, "SELECT pg_advisory_xact_lock(8872026)")
            for stmt in Path(__file__).with_name("schema.sql").read_text().split(";"):
                if stmt.strip():
                    sql(c, stmt)

    @contextmanager
    def tx(self):
        with self.db:
            c = self.db.cursor()
            try:
                yield c
            finally:
                c.close()

    @contextmanager
    def lock(self, farmer):
        if self.pg:
            with self.tx() as c:
                if not sql(
                    c, "SELECT pg_try_advisory_lock(hashtextextended(?,0))", (farmer,)
                ).fetchone()[0]:
                    raise RuntimeError("busy")
        try:
            yield
        finally:
            if self.pg:
                with self.tx() as c:
                    sql(c, "SELECT pg_advisory_unlock(hashtextextended(?,0))", (farmer,))

    def row(self, q, *args):
        with self.tx() as c:
            return sql(c, q, args).fetchone()

    def review(self, e, reason):
        self.row_write(
            "INSERT INTO m2_review VALUES(?,?,?) ON CONFLICT DO NOTHING",
            e.event_id,
            e.incident_id,
            reason,
        )

    def row_write(self, q, *args):
        with self.tx() as c:
            return sql(c, q, args).rowcount

    def context(self, e):
        with self.tx() as c:
            authorize(c, e)
            msg = None
            if e.event_type == "USER_MESSAGE":
                msg = lookup(c, e, e.payload["message_id"])
                if not msg or msg["type"] not in ("USER_MESSAGE", "CONFIRMATION_RESPONSE"):
                    raise PermissionError("missing inbound turn")
            rows = sql(
                c,
                """SELECT body FROM m2_messages WHERE conversation=? AND seq<?
                          ORDER BY seq DESC LIMIT 8""",
                (e.conversation_id, msg["seq"] if msg else 2**63 - 1),
            ).fetchall()
            return msg, [json.loads(r[0]) for r in reversed(rows)]

    def effect(self, key, body, run):
        digest = hashlib.sha256(encode(body).encode()).hexdigest()
        prior = self.row("SELECT fingerprint,outcome FROM m2_effects WHERE id=?", key)
        if prior:
            if prior[0] != digest:
                raise ValueError("operation changed")
            return json.loads(prior[1])
        result = run()
        self.row_write("INSERT INTO m2_effects VALUES(?,?,?)", key, digest, encode(result))
        return result

    def limits(self, e, confirmation=None):
        with self.tx() as c:
            authorize(c, e)
            if confirmation:
                row = sql(
                    c,
                    "SELECT body FROM m2_pending_limits WHERE conversation=? AND confirmation=?",
                    (e.conversation_id, confirmation),
                ).fetchone()
            else:
                row = sql(
                    c, "SELECT body FROM m2_limits WHERE conversation=?", (e.conversation_id,)
                ).fetchone()
            return json.loads(row[0]) if row else {}

    def commit(
        self,
        e,
        work,
        frame,
        lang,
        follow=None,
        close=False,
        limits=None,
        pending=None,
        *,
        clock=None,
    ):
        with self.tx() as c:
            if limits is not None or close:
                sql(
                    c,
                    """INSERT INTO m2_limits VALUES(?,?) ON CONFLICT(conversation)
                         DO UPDATE SET body=excluded.body""",
                    (e.conversation_id, encode({} if close else limits)),
                )
            if pending is not None:
                sql(
                    c,
                    "INSERT INTO m2_pending_limits VALUES(?,?,?)",
                    (frame["confirmation_id"], e.conversation_id, encode(pending)),
                )
            if frame:
                if self.shared:
                    # S1 grants only the event-bound append function to this login.
                    seq = sql(
                        c,
                        "SELECT append_worker(?,?,?::jsonb,?)",
                        (e.event_id, e.conversation_id, encode(frame), clock() if clock else None),
                    ).fetchone()[0]
                    frame = dict(frame, seq=seq)
                else:
                    frame = append(c, e, frame)
                sql(
                    c,
                    "INSERT INTO m2_outbox VALUES(?,?,?,?,0)",
                    (uid(e.event_id, "delivery"), e.farmer_id, encode(frame), now().isoformat()),
                )
            if lang:
                sql(
                    c,
                    """INSERT INTO m2_memory VALUES(?,?) ON CONFLICT(farmer)
                          DO UPDATE SET language=excluded.language""",
                    (e.farmer_id, lang),
                )
            if close or follow:
                sql(
                    c, "UPDATE m2_followups SET active=0 WHERE conversation=?", (e.conversation_id,)
                )
            if follow:
                sql(
                    c,
                    "INSERT INTO m2_followups VALUES(?,?,?,?,1) ON CONFLICT DO NOTHING",
                    (follow[0], e.conversation_id, frame["seq"], follow[1]),
                )
            if e.event_type == "FOLLOWUP_DUE":
                sql(
                    c,
                    "UPDATE m2_followups SET active=0 WHERE id=? AND conversation=?",
                    (e.payload["followup_id"], e.conversation_id),
                )
            sql(
                c,
                "INSERT INTO m2_receipts VALUES(?,?,?,?)",
                (e.event_id, e.farmer_id, e.sequence, work),
            )
        return frame
