"""Read-only Garmin Personal API sync into Neon PostgreSQL.

Run with GARMIN_PERSONAL_API_KEY and DATABASE_URL set.
Uses the same official Garmin Personal API client as garmin-personal-mcp.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from garmin_personal_mcp import activities, day, garmin_client

LOG = logging.getLogger("garmin_sync")
ACTIVITY_DAYS = max(1, int(os.getenv("GARMIN_SYNC_DAYS", "90")))
WELLNESS_DAYS = max(1, int(os.getenv("GARMIN_WELLNESS_DAYS", "7")))
PAGE_SIZE = 100


DDL = """
CREATE TABLE IF NOT EXISTS garmin_activities (
    activity_id BIGINT PRIMARY KEY,
    activity_date DATE,
    activity_type TEXT,
    activity_name TEXT,
    start_time_local TEXT,
    distance_m DOUBLE PRECISION,
    duration_s DOUBLE PRECISION,
    elapsed_duration_s DOUBLE PRECISION,
    average_hr DOUBLE PRECISION,
    max_hr DOUBLE PRECISION,
    average_speed_m_s DOUBLE PRECISION,
    average_cadence DOUBLE PRECISION,
    average_swolf DOUBLE PRECISION,
    summary JSONB NOT NULL,
    details JSONB,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_garmin_activities_date
    ON garmin_activities(activity_date DESC);
CREATE TABLE IF NOT EXISTS garmin_daily_metrics (
    metric_date DATE PRIMARY KEY,
    payload JSONB NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _activity_fields(item: dict[str, Any]) -> dict[str, Any]:
    start_local = item.get("startTimeLocal") or item.get("startTimeGMT")
    activity_date = None
    if isinstance(start_local, str) and len(start_local) >= 10:
        try:
            activity_date = date.fromisoformat(start_local[:10])
        except ValueError:
            pass
    type_dto = item.get("activityTypeDTO") or {}
    if not isinstance(type_dto, dict):
        type_dto = {}
    return {
        "activity_id": int(item.get("activityId") or item.get("activity_id") or item["id"]),
        "activity_date": activity_date,
        "activity_type": type_dto.get("typeKey") or type_dto.get("typeName"),
        "activity_name": item.get("activityName") or item.get("name"),
        "start_time_local": start_local,
        "distance_m": _number(item.get("distance")),
        "duration_s": _number(item.get("duration")),
        "elapsed_duration_s": _number(item.get("elapsedDuration")),
        "average_hr": _number(item.get("averageHR")),
        "max_hr": _number(item.get("maxHR")),
        "average_speed_m_s": _number(item.get("averageSpeed")),
        "average_cadence": _number(
            item.get("averageRunningCadenceInStepsPerMinute")
            or item.get("averageSwimCadenceInStrokesPerMinute")
            or item.get("averageBikingCadenceInRevPerMinute")
        ),
        "average_swolf": _number(item.get("averageSwolf")),
    }


def _connect():
    url = os.environ["DATABASE_URL"]
    url = url.replace("postgresql+psycopg://", "postgresql://", 1)
    url = url.replace("postgres://", "postgresql://", 1)
    return psycopg.connect(url, connect_timeout=20)


def sync_activities(conn, today: date) -> int:
    start = today - timedelta(days=ACTIVITY_DAYS)
    known = {
        row[0]
        for row in conn.execute(
            "SELECT activity_id FROM garmin_activities WHERE activity_date >= %s",
            (start,),
        ).fetchall()
    }
    count = 0
    offset = 0
    while True:
        filters = activities.ActivitySearch(start=start, end=today + timedelta(days=1))
        page = garmin_client.call(
            lambda client: activities.search_activities(
                client, filters, limit=PAGE_SIZE, offset=offset
            )
        ) or []
        if not page:
            break
        for item in page:
            if not isinstance(item, dict):
                continue
            try:
                fields = _activity_fields(item)
            except (KeyError, TypeError, ValueError):
                LOG.warning("Skipping activity with no usable ID")
                continue
            activity_id = fields["activity_id"]
            details = None
            if activity_id not in known:
                try:
                    details = garmin_client.call(
                        lambda client, aid=activity_id: activities.get_activity(client, aid)
                    )
                except Exception as exc:  # one broken activity must not block the rest
                    LOG.warning(
                        "Details unavailable for activity %s (%s)",
                        activity_id,
                        type(exc).__name__,
                    )
            conn.execute(
                """
                INSERT INTO garmin_activities (
                    activity_id, activity_date, activity_type, activity_name,
                    start_time_local, distance_m, duration_s, elapsed_duration_s,
                    average_hr, max_hr, average_speed_m_s, average_cadence,
                    average_swolf, summary, details
                ) VALUES (
                    %(activity_id)s, %(activity_date)s, %(activity_type)s,
                    %(activity_name)s, %(start_time_local)s, %(distance_m)s,
                    %(duration_s)s, %(elapsed_duration_s)s, %(average_hr)s,
                    %(max_hr)s, %(average_speed_m_s)s, %(average_cadence)s,
                    %(average_swolf)s, %(summary)s, %(details)s
                )
                ON CONFLICT (activity_id) DO UPDATE SET
                    activity_date = EXCLUDED.activity_date,
                    activity_type = EXCLUDED.activity_type,
                    activity_name = EXCLUDED.activity_name,
                    start_time_local = EXCLUDED.start_time_local,
                    distance_m = EXCLUDED.distance_m,
                    duration_s = EXCLUDED.duration_s,
                    elapsed_duration_s = EXCLUDED.elapsed_duration_s,
                    average_hr = EXCLUDED.average_hr,
                    max_hr = EXCLUDED.max_hr,
                    average_speed_m_s = EXCLUDED.average_speed_m_s,
                    average_cadence = EXCLUDED.average_cadence,
                    average_swolf = EXCLUDED.average_swolf,
                    summary = EXCLUDED.summary,
                    details = COALESCE(garmin_activities.details, EXCLUDED.details),
                    updated_at = now()
                """,
                {
                    **fields,
                    "summary": Jsonb(item),
                    "details": Jsonb(details) if details is not None else None,
                },
            )
            count += 1
        if len(page) < PAGE_SIZE:
            break
        offset += len(page)
    conn.commit()
    return count


def sync_daily_metrics(conn, today: date) -> int:
    start = today - timedelta(days=WELLNESS_DAYS - 1)
    count = 0
    for day_date in (start + timedelta(days=i) for i in range(WELLNESS_DAYS)):
        try:
            payload = garmin_client.call(
                lambda client, d=day_date: day.get_day(client, d)
            )
        except Exception as exc:
            LOG.warning(
                "Daily metrics unavailable for %s (%s)",
                day_date.isoformat(),
                type(exc).__name__,
            )
            continue
        conn.execute(
            """
            INSERT INTO garmin_daily_metrics (metric_date, payload)
            VALUES (%s, %s)
            ON CONFLICT (metric_date) DO UPDATE SET
                payload = EXCLUDED.payload,
                fetched_at = now()
            """,
            (day_date, Jsonb(payload)),
        )
        count += 1
    conn.commit()
    return count


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if not os.getenv("GARMIN_PERSONAL_API_KEY"):
        raise RuntimeError("GARMIN_PERSONAL_API_KEY is not configured")
    if not os.getenv("DATABASE_URL"):
        raise RuntimeError("DATABASE_URL is not configured")
    today = date.today()  # GitHub Actions runner uses UTC; overlap window handles local offsets.
    with _connect() as conn:
        for statement in DDL.split(\";\"):
            if statement.strip():
                conn.execute(statement)
        conn.commit()
        activities_count = sync_activities(conn, today)
        metrics_count = sync_daily_metrics(conn, today)
    LOG.info(
        "Garmin sync completed: activities_seen=%d daily_records=%d at=%s",
        activities_count,
        metrics_count,
        datetime.now(timezone.utc).isoformat(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
