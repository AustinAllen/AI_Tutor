"""Lightweight SQLite logging for learning analytics.

Records every Q&A interaction and quiz attempt so the dashboard page can show
score trends, struggle topics, and time-on-task. Pure stdlib (sqlite3); each call
opens and closes its own connection, which is fine for Streamlit's usage pattern.
"""
import os
import sqlite3
from contextlib import closing
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "analytics.db")


def _connect(path=DB_PATH):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path=DB_PATH):
    """Create the tables if they don't exist. Safe to call on every run."""
    with closing(_connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS qa_events (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                ts              TEXT NOT NULL,
                question        TEXT,
                answer          TEXT,
                latency_seconds REAL
            );
            CREATE TABLE IF NOT EXISTS quiz_attempts (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                ts               TEXT NOT NULL,
                quiz_type        TEXT,
                correct          INTEGER,
                total            INTEGER,
                percent          REAL,
                duration_seconds REAL
            );
            CREATE TABLE IF NOT EXISTS quiz_results (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                attempt_id INTEGER,
                ts         TEXT NOT NULL,
                question   TEXT,
                topic      TEXT,
                is_correct INTEGER,
                FOREIGN KEY(attempt_id) REFERENCES quiz_attempts(id)
            );
            """
        )


def _now():
    return datetime.now().isoformat(timespec="seconds")


def log_qa(question, answer, latency_seconds, path=DB_PATH):
    """Record one tutor Q&A interaction (latency doubles as time-on-task)."""
    with closing(_connect(path)) as conn, conn:
        conn.execute(
            "INSERT INTO qa_events (ts, question, answer, latency_seconds) VALUES (?,?,?,?)",
            (_now(), question, answer, float(latency_seconds)),
        )


def clear_all(path=DB_PATH):
    """Delete all logged analytics (Q&A, attempts, per-question results)."""
    with closing(_connect(path)) as conn, conn:
        conn.executescript(
            "DELETE FROM qa_events; DELETE FROM quiz_attempts; DELETE FROM quiz_results;"
        )


def log_quiz_attempt(quiz_type, grading, quiz_data, duration_seconds, path=DB_PATH):
    """Record a graded quiz attempt plus a per-question row for topic analysis.

    The "topic" of each question is its source citation from the materials, so the
    dashboard can surface which materials the student gets wrong most often.
    """
    ts = _now()
    by_number = {q["number"]: q for q in quiz_data}
    with closing(_connect(path)) as conn, conn:
        cur = conn.execute(
            "INSERT INTO quiz_attempts (ts, quiz_type, correct, total, percent, "
            "duration_seconds) VALUES (?,?,?,?,?,?)",
            (ts, quiz_type, int(grading.get("correct", 0)), int(grading.get("total", 0)),
             float(grading.get("percent", 0)), float(duration_seconds)),
        )
        attempt_id = cur.lastrowid
        for r in grading.get("results", []):
            q = by_number.get(r.get("number"), {})
            topic = (q.get("source") or "Unspecified").strip() or "Unspecified"
            conn.execute(
                "INSERT INTO quiz_results (attempt_id, ts, question, topic, is_correct) "
                "VALUES (?,?,?,?,?)",
                (attempt_id, ts, q.get("question", ""), topic, 1 if r.get("correct") else 0),
            )
    return attempt_id
