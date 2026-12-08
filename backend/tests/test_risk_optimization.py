from app.risk_engine import engine


def test_repeated_risk_explanation_is_cached_without_changing_semantics():
    multi = engine()
    first = multi.point_risk(12.9716, 77.5946, None, "evening", "weekday")
    before = multi.primary._explain_cached.cache_info().hits
    second = multi.point_risk(12.9716, 77.5946, None, "evening", "weekday")
    after = multi.primary._explain_cached.cache_info().hits

    assert first["prediction"] == second["prediction"]
    assert first["explanation"] == second["explanation"]
    assert after >= before + 1
