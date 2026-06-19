"""Learning-analytics dashboard for academyEX Copilot.

A second Streamlit page (auto-listed in the sidebar) that reads the SQLite log and
visualises score trends, struggle topics, and time-on-task. Needs no API key.
"""
import pandas as pd
import streamlit as st

import analytics

st.set_page_config(page_title="academyEX Copilot — Analytics", page_icon="📊", layout="wide")

# academyEX brand accents (mirrors the main app's theme).
ORANGE, GOLD, VIOLET = "#ff6100", "#e2b104", "#6341b1"

analytics.init_db()

st.title("📊 Learning Analytics")
st.caption("How the learner is tracking — questions, quiz scores, and time on task.")

# Reset control — clearing is destructive, so require a confirmation tick first.
st.sidebar.subheader("Manage data")
confirm_clear = st.sidebar.checkbox("Confirm: permanently delete all analytics")
if st.sidebar.button("🗑️ Clear my analytics", disabled=not confirm_clear):
    analytics.clear_all()
    st.toast("Analytics cleared.")
    st.rerun()

with analytics._connect() as conn:
    qa = pd.read_sql_query("SELECT * FROM qa_events ORDER BY ts", conn, parse_dates=["ts"])
    attempts = pd.read_sql_query("SELECT * FROM quiz_attempts ORDER BY ts", conn, parse_dates=["ts"])
    results = pd.read_sql_query("SELECT * FROM quiz_results", conn, parse_dates=["ts"])

if qa.empty and attempts.empty:
    st.info(
        "No activity logged yet. Head back to **academyEX Copilot**, ask a few "
        "questions and take a quiz — then this dashboard will fill in."
    )
    st.stop()

# --- Summary metrics ----------------------------------------------------------
total_minutes = round((qa["latency_seconds"].sum() + attempts["duration_seconds"].sum()) / 60, 1)
avg_score = round(attempts["percent"].mean()) if not attempts.empty else 0

c1, c2, c3, c4 = st.columns(4)
c1.metric("Questions asked", len(qa))
c2.metric("Quizzes taken", len(attempts))
c3.metric("Average score", f"{avg_score}%")
c4.metric("Time on task", f"{total_minutes} min")

st.divider()

# --- Score trend --------------------------------------------------------------
st.subheader("📈 Score trend")
if not attempts.empty:
    trend = attempts.reset_index(drop=True)
    trend["attempt"] = range(1, len(trend) + 1)
    st.line_chart(trend, x="attempt", y="percent", color=VIOLET, height=280)
    st.caption("Quiz score (%) by attempt over time.")
else:
    st.caption("No quiz attempts yet.")

# --- Topics the student struggles with ----------------------------------------
st.subheader("🎯 Topics to focus on")
if not results.empty:
    topic = (
        results.groupby("topic")["is_correct"]
        .agg(accuracy="mean", attempts="count")
        .reset_index()
    )
    topic["accuracy"] = (topic["accuracy"] * 100).round()
    topic = topic.sort_values("accuracy")
    st.bar_chart(topic, x="topic", y="accuracy", color=ORANGE, height=300)
    st.caption("Accuracy (%) per source topic — the shortest bars are the weakest areas.")
    weakest = topic.head(3)["topic"].tolist()
    if weakest:
        st.markdown("**Suggested review:** " + ", ".join(f"`{t}`" for t in weakest))
else:
    st.caption("No graded quiz questions yet.")

# --- Time on task -------------------------------------------------------------
st.subheader("⏱️ Time on task")
spans = []
if not qa.empty:
    spans.append(pd.DataFrame({"ts": qa["ts"], "minutes": qa["latency_seconds"] / 60, "activity": "Q&A"}))
if not attempts.empty:
    spans.append(pd.DataFrame({"ts": attempts["ts"], "minutes": attempts["duration_seconds"] / 60, "activity": "Quiz"}))
time_df = pd.concat(spans, ignore_index=True)
time_df["day"] = time_df["ts"].dt.date
by_day = time_df.groupby(["day", "activity"])["minutes"].sum().reset_index()
st.bar_chart(by_day, x="day", y="minutes", color="activity", height=280)
st.caption("Minutes spent per day, split by activity.")
