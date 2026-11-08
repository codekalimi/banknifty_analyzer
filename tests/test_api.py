from datetime import date

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from bna.api.server import app, clean


def test_jobs_need_the_header_and_our_origin():
    c = TestClient(app)
    assert c.post("/api/jobs", json={"kind": "plan", "day": "2026-11-06"}).status_code == 403
    r = c.post(
        "/api/jobs",
        json={"kind": "plan", "day": "2026-11-06"},
        headers={"X-BNA": "1", "Origin": "https://example.com"},
    )
    assert r.status_code == 403


def test_unknown_job_and_bad_day_are_refused():
    c = TestClient(app)
    h = {"X-BNA": "1"}
    assert c.post("/api/jobs", json={"kind": "trade"}, headers=h).status_code == 400
    assert c.post("/api/jobs", json={"kind": "plan", "day": "tomorrow"}, headers=h).status_code == 400


def test_clean_makes_json_safe_values():
    df = pd.DataFrame({"a": [1.0, np.nan], "d": [date(2026, 11, 6), date(2026, 11, 9)]})
    out = clean({"x": np.float64("nan"), "b": np.bool_(True), "n": np.int64(3), "df": df})
    assert out == {
        "x": None,
        "b": True,
        "n": 3,
        "df": [{"a": 1.0, "d": "2026-11-06"}, {"a": None, "d": "2026-11-09"}],
    }
