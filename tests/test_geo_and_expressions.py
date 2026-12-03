import numpy as np
import pytest

from madhyast_sat.geo import check_boundary, offsets_to_lonlat
from madhyast_sat.processing.expressions import ExpressionError, bands_used, evaluate, validate

LON, LAT = 75.02, 14.23


def square(side_m=60, n_per_side=3, gap_m=0.0):
    pts = []
    for i in range(n_per_side):
        pts.append((i * side_m / n_per_side, 0))
    for i in range(n_per_side):
        pts.append((side_m, i * side_m / n_per_side))
    for i in range(n_per_side):
        pts.append((side_m - i * side_m / n_per_side, side_m))
    for i in range(n_per_side):
        pts.append((0, side_m - i * side_m / n_per_side))
    pts.append((gap_m, 0))
    return offsets_to_lonlat(LON, LAT, pts)


def test_valid_boundary_area():
    chk = check_boundary(square(), declared_ha=0.36)
    assert chk.status == "valid"
    assert abs(chk.area_ha - 0.36) < 0.002


def test_three_point_boundary_rejected():
    chk = check_boundary(offsets_to_lonlat(LON, LAT, [(0, 0), (50, 0), (0, 50), (0, 0)]))
    assert chk.status == "rejected" and "need at least 6" in chk.issues[0]


def test_small_gap_closed_large_gap_rejected():
    assert check_boundary(square(gap_m=8)).status == "valid"
    big = check_boundary(square(side_m=60, gap_m=40))
    assert big.status == "rejected" and "not closed" in big.issues[0]


def test_figure_eight_rejected():
    bow = offsets_to_lonlat(LON, LAT, [(0, 0), (40, 40), (80, 0), (80, 40), (40, 0), (0, 40), (0, 0)])
    assert check_boundary(bow).status == "rejected"


def test_expression_maths_and_bands():
    b = {"B08": np.array([0.4, 0.0]), "B04": np.array([0.1, 0.0])}
    out = evaluate("(B08 - B04) / (B08 + B04)", b)
    assert out[0] == pytest.approx(0.6) and np.isnan(out[1])
    assert bands_used("clip((B08-B04)/(B08+B04), 0, 1) ** 2") == {"B08", "B04"}


@pytest.mark.parametrize("expr", ["__import__('os')", "B08.real", "open('x')", "'text'", "[B08]", "lambda: 1"])
def test_unsafe_expressions_rejected(expr):
    with pytest.raises(ExpressionError):
        bands_used(expr)


def test_validate_reports_unknown_band():
    assert validate("(B08 - B99)", {"B08", "B04"}) == ["band 'B99' not in collection (available: ['B04', 'B08'])"]
