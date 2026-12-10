from datetime import date

from app import garmin_sync


class FakeCursor:
    def __init__(self, rows=()):
        self.rows = rows

    def fetchall(self):
        return list(self.rows)


class FakeConnection:
    def __init__(self, known=()):
        self.known = [(value,) for value in known]
        self.executed = []
        self.commits = 0

    def execute(self, query, params=None):
        self.executed.append((query, params))
        if query.lstrip().startswith("SELECT activity_id"):
            return FakeCursor(self.known)
        return FakeCursor()

    def commit(self):
        self.commits += 1


def test_activity_fields_normalizes_garmin_summary():
    fields = garmin_sync._activity_fields(
        {
            "activityId": 123,
            "startTimeLocal": "2026-12-06 18:30:00",
            "activityTypeDTO": {"typeKey": "lap_swimming"},
            "activityName": "Pool swim",
            "distance": 1200,
            "duration": 2100,
            "elapsedDuration": 2400,
            "averageHR": 130,
            "maxHR": 151,
            "averageSpeed": 0.57,
            "averageSwimCadenceInStrokesPerMinute": 28,
            "averageSwolf": 90,
        }
    )

    assert fields == {
        "activity_id": 123,
        "activity_date": date(2026, 12, 6),
        "activity_type": "lap_swimming",
        "activity_name": "Pool swim",
        "start_time_local": "2026-12-06 18:30:00",
        "distance_m": 1200.0,
        "duration_s": 2100.0,
        "elapsed_duration_s": 2400.0,
        "average_hr": 130.0,
        "max_hr": 151.0,
        "average_speed_m_s": 0.57,
        "average_cadence": 28.0,
        "average_swolf": 90.0,
    }


def test_activity_fields_handles_missing_optional_values():
    fields = garmin_sync._activity_fields(
        {"activityId": 456, "startTimeGMT": "2026-12-05 10:00:00"}
    )

    assert fields["activity_id"] == 456
    assert fields["activity_date"] == date(2026, 12, 5)
    assert fields["distance_m"] is None
    assert fields["average_hr"] is None
    assert fields["average_swolf"] is None


def test_sync_activities_fetches_details_and_upserts(monkeypatch):
    conn = FakeConnection()
    summary = {
        "activityId": 789,
        "startTimeLocal": "2026-12-06 18:30:00",
        "activityTypeDTO": {"typeKey": "lap_swimming"},
        "distance": 1200,
        "duration": 2100,
    }
    calls = []

    def search(_client, filters, *, limit, offset):
        calls.append((filters.start, filters.end, limit, offset))
        return [summary] if offset == 0 else []

    def get_activity(_client, activity_id):
        assert activity_id == 789
        return {"activityId": 789, "lapDTOs": [{"distance": 50}]}

    monkeypatch.setattr(garmin_sync.activities, "search_activities", search)
    monkeypatch.setattr(garmin_sync.activities, "get_activity", get_activity)
    monkeypatch.setattr(
        garmin_sync.garmin_client,
        "call",
        lambda operation: operation(object()),
    )

    count = garmin_sync.sync_activities(conn, date(2026, 12, 7))

    assert count == 1
    assert calls[0][2:] == (100, 0)
    assert len(conn.executed) == 2  # existing-ID lookup + one upsert
    insert_sql, insert_params = conn.executed[1]
    assert "ON CONFLICT (activity_id) DO UPDATE" in insert_sql
    assert insert_params["activity_id"] == 789
    assert insert_params["details"].obj["lapDTOs"][0]["distance"] == 50
    assert conn.commits == 1


def test_sync_daily_metrics_persists_each_day(monkeypatch):
    conn = FakeConnection()
    requested = []

    def get_day(_client, day_value):
        requested.append(day_value)
        return {"date": day_value.isoformat(), "sleep": {"score": 80}}

    monkeypatch.setattr(garmin_sync.day, "get_day", get_day)
    monkeypatch.setattr(
        garmin_sync.garmin_client,
        "call",
        lambda operation: operation(object()),
    )
    monkeypatch.setattr(garmin_sync, "WELLNESS_DAYS", 3)

    count = garmin_sync.sync_daily_metrics(conn, date(2026, 12, 7))

    assert count == 3
    assert requested == [date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 7)]
    assert len(conn.executed) == 3
    assert conn.commits == 1
