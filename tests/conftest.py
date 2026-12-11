import pytest

from openline.model import Line


def make_line(times, *, source=None, buffers=None, machines=None, run=None):
    """Build a line from a list of process-time distributions (dicts) or constants."""
    stations = []
    for i, t in enumerate(times):
        pt = {"type": "deterministic", "value": t} if isinstance(t, (int, float)) else t
        st = {"id": f"s{i + 1}", "process_time": pt}
        if buffers is not None:
            st["buffer"] = buffers[i]
        if machines is not None:
            st["machines"] = machines[i]
        stations.append(st)
    data = {"stations": stations, "run": run or {"horizon": 2000, "warmup": 200, "replications": 3}}
    if source is not None:
        data["source"] = source
    return Line.model_validate(data)


@pytest.fixture
def line_factory():
    return make_line
