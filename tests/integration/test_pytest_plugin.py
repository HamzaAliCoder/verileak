"""The opt-in pytest plugin (verileak.pytest_plugin)."""

from __future__ import annotations

import pytest

# A fictional value used only inside the generated test files below.
VALUE = "Morwen Tallisker"

CONFTEST = 'pytest_plugins = ["verileak.pytest_plugin"]\n'


def _write_tests(pytester: pytest.Pytester, body: str) -> None:
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile(test_generated=body)


def test_clean_file_passes(pytester: pytest.Pytester) -> None:
    _write_tests(
        pytester,
        f"""
def test_ok(tmp_path, verileak):
    p = tmp_path / "out.txt"
    p.write_text("Invoice for [REDACTED]", encoding="utf-8")
    report = verileak.assert_absent(p, values=["{VALUE}"])
    assert report.status.value == "NO_FINDINGS_WITHIN_SCOPE"
""",
    )
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(passed=1)


def test_leak_fails_without_printing_the_value(pytester: pytest.Pytester) -> None:
    _write_tests(
        pytester,
        f"""
SECRET = "{VALUE}"

def test_leak(tmp_path, verileak):
    p = tmp_path / "out.txt"
    p.write_text("Invoice for " + SECRET, encoding="utf-8")
    verileak.assert_absent(p, values=[SECRET])
""",
    )
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider", "-l")  # -l: show locals
    result.assert_outcomes(failed=1)
    out = result.stdout.str()
    assert "VeriLeak status: LEAK_DETECTED" in out
    assert "expected:list1:1" in out
    assert "text.body" in out
    assert VALUE not in out
    assert VALUE.split()[1] not in out


def test_unsupported_content_fails_unless_accepted(pytester: pytest.Pytester) -> None:
    _write_tests(
        pytester,
        f"""
import pdf_fixtures as fx

def test_strict(tmp_path, verileak):
    p = tmp_path / "img.pdf"
    p.write_bytes(fx.with_image())
    verileak.assert_absent(p, values=["{VALUE}"])

def test_accepted(tmp_path, verileak):
    p = tmp_path / "img.pdf"
    p.write_bytes(fx.with_image())
    verileak.assert_absent(p, values=["{VALUE}"], accept_incomplete=["pdf.rev.page.image"])
""",
    )
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(passed=1, failed=1)
    assert "not inspected (NOT_INSPECTED_UNSUPPORTED)" in result.stdout.str()
    assert "pdf.rev.page.image" in result.stdout.str()


def test_empty_values_are_refused(pytester: pytest.Pytester) -> None:
    _write_tests(
        pytester,
        """
def test_empty(tmp_path, verileak):
    verileak.assert_absent(tmp_path, values=[])
""",
    )
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(failed=1)
    assert "needs at least one value" in result.stdout.str()


def test_isolation_option(pytester: pytest.Pytester) -> None:
    pytester.makeini("[pytest]\nverileak_isolation = process\n")
    _write_tests(
        pytester,
        f"""
def test_iso(tmp_path, verileak):
    assert verileak.isolation == "process"
    p = tmp_path / "out.txt"
    p.write_text("nothing", encoding="utf-8")
    verileak.assert_absent(p, values=["{VALUE}"])
""",
    )
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(passed=1)


def test_bad_isolation_option(pytester: pytest.Pytester) -> None:
    pytester.makeini("[pytest]\nverileak_isolation = threads\n")
    _write_tests(pytester, "def test_x(verileak):\n    pass\n")
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    assert result.ret != 0
    assert "verileak_isolation must be" in result.stdout.str() + result.stderr.str()
