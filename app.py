from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "fitness_tracker.db"
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="VitalPulse — Health & Fitness Telemetry API")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                name TEXT NOT NULL,
                goal_type TEXT NOT NULL,
                daily_calorie_target INTEGER NOT NULL,
                daily_step_target INTEGER NOT NULL,
                starting_weight_kg REAL NOT NULL,
                target_weight_kg REAL NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_date TEXT NOT NULL UNIQUE,
                calories INTEGER NOT NULL,
                steps INTEGER NOT NULL,
                weight_kg REAL,
                mood_score INTEGER DEFAULT 4
            );

            CREATE TABLE IF NOT EXISTS workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_date TEXT NOT NULL,
                exercise_name TEXT NOT NULL,
                category TEXT NOT NULL,
                duration_mins INTEGER NOT NULL,
                calories_burned INTEGER NOT NULL,
                notes TEXT DEFAULT ''
            );
            """
        )


@app.on_event("startup")
def on_startup() -> None:
    init_db()


class ProfilePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    goal_type: str = Field(..., min_length=1, max_length=40)
    daily_calorie_target: int = Field(..., ge=800, le=6000)
    daily_step_target: int = Field(..., ge=1000, le=50000)
    starting_weight_kg: float = Field(..., ge=30.0, le=300.0)
    target_weight_kg: float = Field(..., ge=30.0, le=300.0)


class DailyMetricPayload(BaseModel):
    log_date: str
    calories: int = Field(..., ge=0, le=10000)
    steps: int = Field(..., ge=0, le=100000)
    weight_kg: Optional[float] = Field(default=None, ge=30.0, le=300.0)
    mood_score: int = Field(default=4, ge=1, le=5)


class WorkoutPayload(BaseModel):
    log_date: str
    exercise_name: str = Field(..., min_length=1, max_length=80)
    category: str = Field(..., min_length=1, max_length=40)
    duration_mins: int = Field(..., ge=1, le=600)
    calories_burned: int = Field(..., ge=0, le=5000)
    notes: str = Field(default="", max_length=300)


def build_motivation_engine(
    profile: Optional[sqlite3.Row],
    metrics: list[sqlite3.Row],
    workouts: list[sqlite3.Row],
) -> dict:
    """Generates data-driven encouragement and actionable health nudges."""
    if not profile:
        return {
            "headline": "Set your baseline to unlock personalised coaching.",
            "message": "Enter your daily calorie and step targets above so your progress and reminders adapt to your goals.",
            "streak_days": 0,
            "reminders": [
                "Consistency beats intensity—start by logging today’s steps and meals.",
            ],
        }

    name = profile["name"]
    step_target = profile["daily_step_target"]
    cal_target = profile["daily_calorie_target"]

    # Calculate consecutive logging streak
    logged_dates = {row["log_date"] for row in metrics}
    streak = 0
    cursor = datetime.now().date()
    while cursor.strftime("%Y-%m-%d") in logged_dates:
        streak += 1
        cursor -= timedelta(days=1)

    reminders: list[str] = []
    today_str = datetime.now().strftime("%Y-%m-%d")
    today_entry = next((m for m in metrics if m["log_date"] == today_str), None)

    if today_entry:
        remaining_steps = step_target - today_entry["steps"]
        if remaining_steps <= 0:
            reminders.append(
                f"Step goal crushed today ({today_entry['steps']:,} / {step_target:,} steps). Great momentum, {name}!"
            )
        elif remaining_steps <= 2500:
            reminders.append(
                f"Only {remaining_steps:,} steps left to hit today’s target—a brisk 15-minute walk will seal it."
            )
        else:
            reminders.append(
                f"You’re at {today_entry['steps']:,} steps so far today. Keep building steadily toward {step_target:,}."
            )

        cal_diff = cal_target - today_entry["calories"]
        if abs(cal_diff) <= 150:
            reminders.append("Your calorie intake is right on target today—steady nutrition drives long-term results.")
        elif cal_diff > 150:
            reminders.append(f"You have ~{cal_diff:,} kcal remaining in today’s target budget—fuel well.")
    else:
        reminders.append(f"Reminder for {name}: Log today’s steps, calories, or workout to keep your streak alive.")

    if len(workouts) >= 3:
        reminders.append(f"You’ve logged {len(workouts)} workouts recently—your cardiovascular and strength consistency is paying off.")
    else:
        reminders.append("Schedule a 20–30 minute movement session today to boost energy and recovery.")

    if streak >= 3:
        headline = f"{streak}-Day Streak — Unstoppable Consistency, {name}"
        summary = "Your daily check-ins show measurable commitment. Small daily habits compound into lasting health improvements."
    elif metrics:
        headline = f"Building Momentum, {name}"
        summary = "Every logged session gives clearer insight into your energy, movement, and recovery trends."
    else:
        headline = f"Welcome, {name} — Day One Starts Now"
        summary = "Log your first day of steps, calories, and exercise below to begin tracking your health improvements."

    return {
        "headline": headline,
        "message": summary,
        "streak_days": streak,
        "reminders": reminders,
    }


@app.get("/")
def serve_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/profile")
def save_profile(payload: ProfilePayload):
    now = datetime.now().isoformat(timespec="seconds")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO user_profile (
                id, name, goal_type, daily_calorie_target, daily_step_target,
                starting_weight_kg, target_weight_kg, updated_at
            )
            VALUES (1, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                goal_type = excluded.goal_type,
                daily_calorie_target = excluded.daily_calorie_target,
                daily_step_target = excluded.daily_step_target,
                starting_weight_kg = excluded.starting_weight_kg,
                target_weight_kg = excluded.target_weight_kg,
                updated_at = excluded.updated_at
            """,
            (
                payload.name.strip(),
                payload.goal_type.strip(),
                payload.daily_calorie_target,
                payload.daily_step_target,
                payload.starting_weight_kg,
                payload.target_weight_kg,
                now,
            ),
        )
    return {"status": "saved"}


@app.post("/api/metrics", status_code=201)
def log_daily_metric(payload: DailyMetricPayload):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO daily_metrics (log_date, calories, steps, weight_kg, mood_score)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(log_date) DO UPDATE SET
                calories = excluded.calories,
                steps = excluded.steps,
                weight_kg = COALESCE(excluded.weight_kg, daily_metrics.weight_kg),
                mood_score = excluded.mood_score
            """,
            (payload.log_date, payload.calories, payload.steps, payload.weight_kg, payload.mood_score),
        )
    return {"status": "logged", "date": payload.log_date}


@app.post("/api/workouts", status_code=201)
def log_workout(payload: WorkoutPayload):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO workouts (log_date, exercise_name, category, duration_mins, calories_burned, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.log_date,
                payload.exercise_name.strip(),
                payload.category.strip(),
                payload.duration_mins,
                payload.calories_burned,
                payload.notes.strip(),
            ),
        )
    return {"status": "workout_added"}


@app.delete("/api/workouts/{workout_id}")
def delete_workout(workout_id: int):
    with get_db() as conn:
        cur = conn.execute("DELETE FROM workouts WHERE id = ?", (workout_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Workout not found")
    return {"deleted": workout_id}


@app.get("/api/dashboard")
def get_dashboard():
    with get_db() as conn:
        profile = conn.execute("SELECT * FROM user_profile WHERE id = 1").fetchone()
        metrics = conn.execute(
            "SELECT * FROM daily_metrics ORDER BY log_date ASC LIMIT 30"
        ).fetchall()
        workouts = conn.execute(
            "SELECT * FROM workouts ORDER BY log_date DESC, id DESC LIMIT 20"
        ).fetchall()

    # Compute health improvement deltas
    avg_steps = round(sum(m["steps"] for m in metrics) / len(metrics)) if metrics else 0
    avg_calories = round(sum(m["calories"] for m in metrics) / len(metrics)) if metrics else 0
    total_workout_mins = sum(w["duration_mins"] for w in workouts)
    total_burned = sum(w["calories_burned"] for w in workouts)

    step_improvement_pct = 0.0
    if len(metrics) >= 2 and metrics[0]["steps"] > 0:
        step_improvement_pct = round(
            ((metrics[-1]["steps"] - metrics[0]["steps"]) / metrics[0]["steps"]) * 100, 1
        )

    weight_entries = [m["weight_kg"] for m in metrics if m["weight_kg"] is not None]
    weight_delta = None
    if profile and weight_entries:
        weight_delta = round(weight_entries[-1] - profile["starting_weight_kg"], 1)

    coaching = build_motivation_engine(profile, metrics, workouts)

    return {
        "profile": dict(profile) if profile else None,
        "metrics": [dict(m) for m in metrics],
        "workouts": [dict(w) for w in workouts],
        "improvements": {
            "avg_steps": avg_steps,
            "avg_calories": avg_calories,
            "step_improvement_pct": step_improvement_pct,
            "weight_delta_kg": weight_delta,
            "total_workout_mins": total_workout_mins,
            "total_calories_burned": total_burned,
        },
        "coaching": coaching,
    }
