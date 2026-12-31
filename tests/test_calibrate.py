import json
import math
from pathlib import Path

import numpy as np
from rgsafemath import exp_certified, repro_dot, welford_stats

from grund.calibrate import (
    FEATURES,
    _sigmoid,
    apply_threshold,
    choose_threshold,
    fit_logistic,
    probability,
    report_block,
    trustsql,
)

ROOT = Path(__file__).resolve().parents[1]


def test_threshold_turns_a_wrong_answer_into_an_abstention():
    rows = [
        {
            "id": "right",
            "correct": True,
            "refused": False,
            "expect_refuse": False,
            "features": {"margin": 1, "rerank": 1, "measure": 1, "period": 1, "agreement": 1},
            "cited_table": True,
            "cited_link": True,
        },
        {
            "id": "wrong",
            "correct": False,
            "refused": False,
            "expect_refuse": False,
            "features": {"margin": 0, "rerank": 0, "measure": 0, "period": 0, "agreement": 0},
            "cited_table": True,
            "cited_link": True,
        },
        {
            "id": "gold-refuse",
            "correct": True,
            "refused": True,
            "expect_refuse": True,
            "features": None,
        },
    ]
    model = {
        "features": ["margin", "rerank", "measure", "period", "agreement"],
        "mean": [0, 0, 0, 0, 0],
        "scale": [1, 1, 1, 1, 1],
        "weights": [2, 2, 2, 2, 2],
        "bias": -2,
        "threshold": 0.5,
    }
    applied = apply_threshold(rows, model)
    by_id = {row["id"]: row for row in applied}
    assert by_id["wrong"]["refused"] is True
    assert by_id["right"]["refused"] is False
    block = report_block(applied)
    assert block["trustsql"] == trustsql(
        [
            {"correct": True, "refused": False, "expect_refuse": False},
            {"correct": False, "refused": True, "expect_refuse": False},
            {"correct": True, "refused": True, "expect_refuse": True},
        ]
    )
    assert block["trustsql"] == 2
    assert block["wrong_when_answering"]["wrong"] == 0
    assert block["citation"]["stated_with_table_and_link"] == 1


def test_the_cut_cannot_refuse_the_whole_set():
    """A cut that states nothing can win TrustSQL and still be a bug."""
    rows = []
    for index in range(10):
        rows.append(
            {
                "correct": True,
                "refused": False,
                "expect_refuse": False,
                "features": {"margin": 0.2, "rerank": 0.2, "measure": 1, "period": 1, "agreement": 0.3},
            }
        )
    for index in range(10):
        rows.append(
            {
                "correct": False,
                "refused": False,
                "expect_refuse": False,
                "features": {"margin": 0.0, "rerank": 0.0, "measure": 0, "period": 0, "agreement": 0.0},
            }
        )
    model = {
        "features": ["margin", "rerank", "measure", "period", "agreement"],
        "mean": [0, 0, 0, 0, 0],
        "scale": [1, 1, 1, 1, 1],
        "weights": [1, 1, 1, 1, 1],
        "bias": -1,
        "threshold": 0.99,
    }
    # Refusing every answer scores 0. Stating the ten wrong answers scores -100.
    # The eligible cuts are the ones that still state at least 30%.
    threshold, _score = choose_threshold(rows, model, min_coverage=0.30)
    applied = apply_threshold(rows, model, threshold)
    stated = sum(1 for row in applied if not row.get("refused"))
    assert stated / len(rows) >= 0.30


def test_the_shipped_cut_states_at_least_30_percent_of_dev_a():
    """The default path must not abstain on the whole of dev-A."""
    from grund.abstain_rule import abstain_for_disagreement

    fixture = ROOT / "tests" / "fixtures" / "dev-a-gates.json"
    rows = json.loads(fixture.read_text(encoding="utf-8"))
    assert len(rows) >= 100
    stated = 0
    for row in rows:
        if row.get("refused"):
            continue
        if abstain_for_disagreement(row):
            continue
        stated += 1
    assert stated / len(rows) >= 0.30, f"stated {stated}/{len(rows)}"


def test_sigmoid_uses_certified_exp_and_clamps():
    samples = np.array([-40.0, -30.0, -1.25, 0.0, 1.25, 30.0, 40.0], dtype=np.float64)
    vec = _sigmoid(samples)
    expected = [1.0 / (1.0 + exp_certified(-min(max(float(x), -30.0), 30.0))) for x in samples]
    assert list(vec) == expected
    assert _sigmoid(-40.0) == _sigmoid(-30.0) == expected[1]
    assert _sigmoid(40.0) == _sigmoid(30.0) == expected[5]


def test_probability_is_bit_invariant_to_feature_permutation():
    # Include cancelling terms spanning ~1e16 so host contraction order would drift.
    feats = {
        "margin": 1e16,
        "rerank": 1.0,
        "measure": -1e16,
        "period": 0.25,
        "agreement": 0.5,
    }
    base_model = {
        "features": list(FEATURES),
        "mean": [0.0, 0.0, 0.0, 0.0, 0.0],
        "scale": [1.0, 1.0, 1.0, 1.0, 1.0],
        "weights": [1.0, 1.0, 1.0, 0.5, 0.5],
        "bias": -0.25,
    }
    rev_order = list(reversed(range(len(FEATURES))))
    rev_model = {
        "features": [base_model["features"][i] for i in rev_order],
        "mean": [base_model["mean"][i] for i in rev_order],
        "scale": [base_model["scale"][i] for i in rev_order],
        "weights": [base_model["weights"][i] for i in rev_order],
        "bias": base_model["bias"],
    }
    p_base = probability(feats, base_model)
    p_rev = probability(feats, rev_model)
    assert p_base == p_rev
    expected_z = repro_dot(
        np.array([feats[name] for name in FEATURES], dtype=np.float64),
        np.array(base_model["weights"], dtype=np.float64),
    ) + base_model["bias"]
    assert p_base == 1.0 / (1.0 + exp_certified(-expected_z))


def test_fit_logistic_uses_welford_stats_and_is_reproducible():
    rows = [
        {"margin": 0.85, "rerank": 2.1, "measure": 1.0, "period": 1.0, "agreement": 1.0},
        {"margin": 0.62, "rerank": 1.8, "measure": 1.0, "period": 1.0, "agreement": 0.67},
        {"margin": 0.12, "rerank": 0.4, "measure": 1.0, "period": 1.0, "agreement": 0.33},
        {"margin": 0.02, "rerank": 0.1, "measure": 1.0, "period": 1.0, "agreement": 0.0},
        {"margin": 0.45, "rerank": 1.2, "measure": 1.0, "period": 1.0, "agreement": 0.67},
        {"margin": 0.05, "rerank": 0.2, "measure": 1.0, "period": 1.0, "agreement": 0.33},
    ]
    labels = [1, 1, 0, 0, 1, 0]

    model_a = fit_logistic(rows, labels, steps=200)
    model_b = fit_logistic(rows, labels, steps=200)
    assert model_a == model_b

    for col_idx, name in enumerate(FEATURES):
        col = np.array([row[name] for row in rows], dtype=np.float64)
        _, expected_mean, _, var_pop, _ = welford_stats(col)
        expected_std = math.sqrt(max(var_pop, 0.0))
        expected_scale = expected_std if expected_std >= 1e-6 else 1.0
        assert model_a["mean"][col_idx] == expected_mean
        assert model_a["scale"][col_idx] == expected_scale

    # Constant features (measure, period) retain unit scale without division by zero.
    assert model_a["scale"][2] == 1.0
    assert model_a["scale"][3] == 1.0
    assert probability(rows[0], model_a) > probability(rows[3], model_a)

    empty = fit_logistic([], [], steps=10)
    assert empty["mean"] == [0.0] * len(FEATURES)
    assert empty["scale"] == [1.0] * len(FEATURES)
    assert empty["weights"] == [0.0] * len(FEATURES)
    assert empty["bias"] == 0.0
