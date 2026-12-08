import math

import pytest

from core.mathutils import norm_cdf, norm_ppf, realized_vol, sma


@pytest.mark.parametrize("p", [0.01, 0.1, 0.25, 0.5, 0.9])
def test_ppf_roundtrip(p):
    assert norm_cdf(norm_ppf(p)) == pytest.approx(p)


def test_norm_known():
    assert norm_cdf(0) == 0.5
    assert norm_cdf(1.96) == pytest.approx(0.975, abs=1e-4)


def test_realized_vol_alternating():
    # rendimientos log ±a alternos → desviación ≈ a; anualizada × √252
    a = 0.01
    closes = [100.0]
    for i in range(200):
        closes.append(closes[-1] * math.exp(a if i % 2 == 0 else -a))
    vol = realized_vol(closes)
    assert vol == pytest.approx(a * math.sqrt(252), rel=0.01)


def test_realized_vol_window_and_constant_growth():
    closes = [100 * 1.001 ** i for i in range(50)]
    assert realized_vol(closes, window=30) == pytest.approx(0.0, abs=1e-9)


def test_sma():
    assert sma([1, 2, 3, 4], 2) == 3.5
    with pytest.raises(ValueError):
        sma([1], 2)
