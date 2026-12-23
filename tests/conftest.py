import pytest


@pytest.fixture
def gated_answers(monkeypatch):
    """State what the gates accept.

    A catalogue of one or two tables has no second path to agree with, and the
    default abstention rule withholds every figure that only one path reached.
    The rule itself is tested in test_abstain_rule.py.
    """
    monkeypatch.setenv("GRUND_ABSTAIN_RULE", "off")
