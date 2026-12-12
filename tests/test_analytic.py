"""The exact formulas themselves, checked against known values and each other."""

import math

import pytest

from openline import analytic as A
from openline.model import Line


def test_mm1_textbook_values():
    q = A.mm1(0.8, 1.0)
    assert (q.L, q.W, q.Wq, q.Lq) == pytest.approx((4.0, 5.0, 4.0, 3.2))


def test_mmc_reduces_to_mm1():
    assert A.mmc(0.7, 1.0, 1).W == pytest.approx(A.mm1(0.7, 1.0).W)


def test_erlang_c_known_value():
    # c = 2, a = 1.6 (rho = 0.8): P(wait) = 0.7111 (standard tables)
    assert A.erlang_c(2, 1.6) == pytest.approx(0.71111, abs=1e-4)


def test_mm1k_rho_one_uniform():
    q = A.mm1k(1.0, 1.0, 3)
    assert q.loss_probability == pytest.approx(0.25)
    assert q.L == pytest.approx(1.5)


def test_mm1k_large_K_tends_to_mm1():
    assert A.mm1k(0.5, 1.0, 200).L == pytest.approx(A.mm1(0.5, 1.0).L, rel=1e-9)


@pytest.mark.parametrize("b", [0, 1, 3, 7])
def test_two_station_equal_rates_closed_form(b):
    assert A.two_station_bas(1.0, 1.0, b) == pytest.approx((b + 2) / (b + 3))


def test_two_station_large_buffer_tends_to_slower_station():
    assert A.two_station_bas(1.0, 0.7, 200) == pytest.approx(0.7, rel=1e-6)


def test_mva_balanced_line_is_practical_worst_case():
    fp = A.factory_physics([1.0] * 5, [1] * 5)
    for w, (x, ct) in enumerate(A.mva_closed_line([1.0] * 5, [1] * 5, 12), start=1):
        assert x == pytest.approx(fp.pwc(w)[0])
        assert ct == pytest.approx(fp.pwc(w)[1])


def test_mva_between_best_and_worst_case():
    t, c = [120.0, 300.0, 600.0, 180.0], [1, 2, 6, 2]
    fp = A.factory_physics(t, c)
    assert fp.rb * 60 == pytest.approx(0.4) and fp.W0 == pytest.approx(8)
    for w, (x, _) in enumerate(A.mva_closed_line(t, c, 20), start=1):
        assert fp.worst(w)[0] - 1e-12 <= x <= fp.best(w)[0] + 1e-12


def test_kingman_exact_for_mm1():
    assert A.kingman_wait(1, 1, 0.8, 1.0) == pytest.approx(A.mm1(0.8, 1.0).Wq)


def test_linking_equation_identities():
    # Poisson in, exponential service: departures are Poisson (Burke)
    assert A.departure_scv(1, 1, 0.7) == pytest.approx(1)
    # Deterministic everything stays deterministic
    assert A.departure_scv(0, 0, 0.5) == pytest.approx(0.0)


def test_kingman_line_only_for_open_unblocked_lines():
    st = [{"id": "a", "process_time": {"type": "exponential", "mean": 1}}]
    arr = {"type": "arrivals", "interarrival": {"type": "exponential", "mean": 2}}
    assert A.kingman_line(Line.model_validate({"stations": st, "source": arr})) == [
        pytest.approx(1.0)
    ]
    assert A.kingman_line(Line.model_validate({"stations": st})) is None
    st[0]["buffer"] = 3
    assert A.kingman_line(Line.model_validate({"stations": st, "source": arr})) is None
    assert not math.isnan(A.kingman_wait(0.5, 0.5, 0.5, 1.0, 3))
