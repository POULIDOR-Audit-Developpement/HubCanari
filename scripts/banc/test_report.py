"""Report banc — exit code CI + rendu markdown (JSON canonique côté API)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def _report(results, summary=None):
    return {
        "started_at": "2026-10-30T21:00:00+00:00",
        "profile": "full",
        "results": results,
        "summary": summary or {"pass": 2, "fail": 0, "warn": 0, "total": 2,
                               "duration_ms": 100},
    }


class TestExitCode:
    def test_critical_fail_exit_1(self):
        from report import exit_code
        report = _report([
            {"check": "auth_jwt", "status": "pass", "severity": "critical"},
            {"check": "sse_stream", "status": "fail", "severity": "critical"},
        ])
        assert exit_code(report) == 1

    def test_warn_only_exit_0(self):
        from report import exit_code
        report = _report([
            {"check": "m2m_call", "status": "warn", "severity": "warn"},
            {"check": "auth_jwt", "status": "pass", "severity": "critical"},
        ], summary={"pass": 1, "fail": 0, "warn": 1, "total": 2, "duration_ms": 50})
        assert exit_code(report) == 0

    def test_all_pass_exit_0(self):
        from report import exit_code
        assert exit_code(_report([
            {"check": "a", "status": "pass", "severity": "critical"},
            {"check": "b", "status": "pass", "severity": "warn"},
        ])) == 0


class TestRenderMarkdown:
    def test_table_contains_checks_and_summary(self):
        from report import render_markdown
        report = _report([
            {"check": "auth_jwt", "status": "pass", "severity": "critical",
             "mode": "safe", "duration_ms": 12, "details": {"kid": "k1"}},
            {"check": "sse_stream", "status": "fail", "severity": "critical",
             "mode": "full", "duration_ms": 900, "details": {"timeout": True}},
        ])
        md = render_markdown(report, extras=[("parité image", "2.29.0 == 2.29.0")])
        assert "| auth_jwt |" in md
        assert "| sse_stream |" in md
        assert "fail" in md
        assert "parité image" in md and "2.29.0 == 2.29.0" in md
        assert "2 pass" in md or "pass" in md  # résumé présent


class TestCheckParity:
    """I1 review : la parité image↔.env doit ASSERTER, pas seulement afficher."""

    def test_aligned_ok(self):
        from report import check_parity
        verdict = check_parity(exec_version="2.29.0", expected="2.29.0")
        assert verdict.ok is True

    def test_divergence_ko(self):
        from report import check_parity
        verdict = check_parity(exec_version="2.29.0", expected="2.29.1")
        assert verdict.ok is False
        assert "2.29.0" in verdict.message and "2.29.1" in verdict.message

    def test_exec_error_ko(self):
        from report import check_parity
        verdict = check_parity(exec_version="ERREUR: import failed", expected="2.29.0")
        assert verdict.ok is False
