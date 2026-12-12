"""Spec §6: the validation suite must pass (quick profile in CI).

The full profile, with longer runs and the strict 2% criterion, produces
VALIDATION.md: ``openline validate``.
"""

import pytest

from openline.validation import run_suite


@pytest.fixture(scope="module")
def rows():
    return run_suite("quick")


def test_every_spec_check_is_present(rows):
    assert {r.id for r in rows} == {"V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9", "V10"}


def test_all_checks_pass(rows):
    failed = [
        f"{r.id} {r.case} / {r.metric}: exact {r.exact}, sim {r.mean} ± {r.half_width}"
        for r in rows
        if not r.passed("quick")
    ]
    assert not failed, "\n".join(failed)


def test_deterministic_checks_are_exact(rows):
    for r in rows:
        if r.deterministic:
            assert r.rel_error < 1e-6, (r.case, r.metric)


def test_readme_validation_table_matches_report():
    """The README's summary must agree with VALIDATION.md, group by group."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    report = (root / "VALIDATION.md").read_text(encoding="utf-8")
    readme = (root / "README.md").read_text(encoding="utf-8")
    want = {
        m[1]: (int(m[3]), int(m[2]))
        for m in re.finditer(r"^\| (V\d+) [^|]+\| (\d+) \| (\d+) \|$", report, re.MULTILINE)
    }
    got = {
        m[1]: (int(m[2]), int(m[3]))
        for m in re.finditer(r"^\| (V\d+) [^|]+\|[^|]+\| (\d+) / (\d+) \|$", readme, re.MULTILINE)
    }
    assert len(want) == 10
    assert got == want
    total = sum(n for _, n in want.values())
    assert f"{total} of {total} checks pass" in readme
