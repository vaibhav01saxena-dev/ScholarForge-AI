from app.db.pg_compat import CompatRow, translate_sql


def test_translate_sql_idioms():
    assert translate_sql("PRAGMA foreign_keys = ON;") is None
    assert translate_sql("BEGIN IMMEDIATE") == "SELECT pg_advisory_xact_lock(7842109)"
    assert (
        translate_sql("SELECT * FROM projects WHERE id = ? AND note = 'what?'")
        == "SELECT * FROM projects WHERE id = %s AND note = 'what?'"
    )
    assert (
        translate_sql("INSERT OR IGNORE INTO usage_daily (user_id, date_utc) VALUES (?, ?)")
        == "INSERT INTO usage_daily (user_id, date_utc) VALUES (%s, %s) ON CONFLICT DO NOTHING"
    )
    assert "ON CONFLICT (cache_key) DO UPDATE SET" in (
        translate_sql(
            "INSERT OR REPLACE INTO research_search_cache (cache_key, results_json, created_at) VALUES (?, ?, ?)"
        )
        or ""
    )


def test_compat_row_dict_and_index_access():
    r = CompatRow(["id", "count"], ["prj_1", 3])
    assert r["id"] == "prj_1"
    assert r[0] == "prj_1"
    assert r[1] == 3
    assert dict(r) == {"id": "prj_1", "count": 3}
