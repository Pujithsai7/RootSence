from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).parents[1] / "dashboard" / "app.py"


@pytest.mark.parametrize(
    ("incident_id", "category", "confidence", "metrics", "steps"),
    [("inc-76cb6eba", "db_pool_exhaustion", "85%", 3, 9), ("inc-ab74ed7a", "unknown", "50%", 4, 14)],
)
def test_every_recorded_incident_renders(incident_id, category, confidence, metrics, steps):
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    app.segmented_control[0].set_value(incident_id).run()
    assert not app.exception
    assert [m.value for m in app.metric] == [category, confidence, "Approved by Pujith", "Healthy"]
    assert [len(d.value) for d in app.dataframe] == [metrics, steps]
