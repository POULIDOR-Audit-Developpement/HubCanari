"""Rapport banc — exit code CI + rendu markdown."""
from typing import Optional


def exit_code(report: dict) -> int:
    """1 si au moins un check critical en fail, sinon 0 (warn toléré)."""
    for result in report.get("results", []):
        if result.get("status") == "fail" and result.get("severity") == "critical":
            return 1
    return 0


def render_markdown(report: dict, extras: Optional[list[tuple[str, str]]] = None) -> str:
    summary = report.get("summary", {})
    lines = [
        "# Banc canary-socle — rapport",
        "",
        f"- Démarré : {report.get('started_at')}",
        f"- Profil : **{report.get('profile')}**",
        f"- Résumé : **{summary.get('pass', 0)} pass · {summary.get('fail', 0)} fail · "
        f"{summary.get('warn', 0)} warn** / {summary.get('total', 0)} "
        f"({summary.get('duration_ms', 0)} ms)",
        "",
        "| Check | Statut | Sévérité | Mode | Durée | Détails |",
        "|---|---|---|---|---|---|",
    ]
    for r in report.get("results", []):
        details = str(r.get("details", {})).replace("|", "\\|")
        lines.append(
            f"| {r.get('check')} | **{r.get('status')}** | {r.get('severity')} "
            f"| {r.get('mode')} | {r.get('duration_ms')} ms | {details[:120]} |"
        )
    if extras:
        lines.append("")
        lines.append("## Vérifications banc")
        lines.append("")
        for key, value in extras:
            lines.append(f"- **{key}** : {value}")
    lines.append("")
    return "\n".join(lines)
