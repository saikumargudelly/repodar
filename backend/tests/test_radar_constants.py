from app.services.radar_constants import (
    DEFAULT_VELOCITY_FLOOR,
    EARLY_VELOCITY_FLOOR,
    VERTICALS,
    compute_trailing_3d_vel_series,
    compute_winsorized_scores,
    evaluate_sustained_and_spike,
    normalize_vertical,
)


def test_sustained_growth_and_floor():
    # Sustained upward 7-day curve above early floor (20/d)
    sustained_res = evaluate_sustained_and_spike([10, 15, 20, 26, 32, 40, 48], EARLY_VELOCITY_FLOOR)
    assert sustained_res["eligible"] is True
    assert sustained_res["sustained"] is True
    assert sustained_res["is_spike"] is False
    assert sustained_res["slope"] > 0

    # Below floor must not be eligible
    below_floor = evaluate_sustained_and_spike([5, 6, 7, 8, 9, 10, 11], EARLY_VELOCITY_FLOOR)
    assert below_floor["eligible"] is False
    assert below_floor["sustained"] is False


def test_spike_detection_and_exclusion():
    # One-day jump > 4x prior median with < 3 rising days
    spike_res = evaluate_sustained_and_spike([10, 10, 10, 10, 10, 10, 300], DEFAULT_VELOCITY_FLOOR)
    assert spike_res["is_spike"] is True
    assert spike_res["sustained"] is False


def test_trailing_3d_vel_no_zero_padding():
    vel = compute_trailing_3d_vel_series([None, None, 10, 20, 30, 40, 50])
    assert vel[0] is None
    assert vel[1] is None
    assert vel[2] == 10.0
    assert vel[3] == 15.0
    assert vel[4] == 20.0
    assert vel[5] == 30.0
    assert vel[6] == 40.0


def test_winsorized_scores_non_saturating_top5():
    raw = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 150, 200, 300, 500, 1000]
    scores = compute_winsorized_scores(raw)
    top5 = scores[-5:]
    assert len(set(top5)) == 5
    assert top5 == sorted(top5)


def test_canonical_verticals_and_overrides():
    assert len(VERTICALS) == 6
    assert normalize_vertical(full_name="ducklelabs/duckle", raw_category="AI / ML") == "Data & Infra"
    assert normalize_vertical(full_name="weifuwan/seatunnel-web", raw_category="OSS Tools") == "Data & Infra"
    assert normalize_vertical(full_name="ZhangJinHaHaHa/AgentLens", raw_category="DevTools") == "AI / ML"
    assert normalize_vertical(raw_category="Data Engineering") == "Data & Infra"
