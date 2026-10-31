"""Scénario M2M croisé canary ↔ telephonie (--with-telephonie).

Trois preuves, toutes en conditions réelles :
1. le check `m2m_call` du rapport canari est pass (appel réel via discovery) ;
2. la découverte contient LES DEUX slugs -banc (jamais les slugs prod) ;
3. appel HTTP DIRECT canary → telephonie-banc `/api/m2m/stats` (docker exec
   dans le conteneur canari : token M2M réel + réseau réel).
"""
import subprocess


def _direct_cross_call(container: str, peer_slug: str, canary_slug: str) -> tuple[bool, str]:
    script = f"""
import asyncio
async def _m():
    from hub_socle.hub_client import hub_client
    tok = await hub_client.get_m2m_token()
    svc = await hub_client.get_service_by_slug("{peer_slug}")
    if not svc:
        print("STATUS 0")
        print("BODY peer absent de la découverte")
        return
    import httpx
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{{svc.api_url}}/api/m2m/stats",
                        headers={{"Authorization": f"Bearer {{tok}}",
                                  "X-Slug": "{canary_slug}"}})
        print(f"STATUS {{r.status_code}}")
        print(f"BODY {{r.text[:200]}}")
asyncio.run(_m())
"""
    result = subprocess.run(
        ["docker", "exec", "-w", "/app", container, "python", "-c", script],
        capture_output=True, text=True, check=False)
    output = (result.stdout + result.stderr).strip()
    ok = "STATUS 200" in output
    return ok, output[:300]


def run_cross_checks(report: dict, canary_container: str,
                     canary_slug: str, peer_slug: str) -> dict:
    """Exécute les 3 preuves et les ajoute au rapport (summary recalculé)."""
    results = report["results"]

    call_row = next((r for r in results if r.get("check") == "m2m_call"), {})
    call_ok = call_row.get("status") == "pass"
    results.append({"check": "m2m_cross_call", "status": "pass" if call_ok else "fail",
                    "severity": "critical", "mode": "full", "duration_ms": 0,
                    "details": {"m2m_call_status": call_row.get("status"),
                                "peer": peer_slug}})

    disc_row = next((r for r in results if r.get("check") == "m2m_discovery"), {})
    peers = (disc_row.get("details") or {}).get("peers", [])
    both = canary_slug in peers and peer_slug in peers
    results.append({"check": "m2m_cross_discovery", "status": "pass" if both else "fail",
                    "severity": "critical", "mode": "full", "duration_ms": 0,
                    "details": {"peers": peers}})

    ok, output = _direct_cross_call(canary_container, peer_slug, canary_slug)
    results.append({"check": "m2m_cross_direct_http", "status": "pass" if ok else "fail",
                    "severity": "critical", "mode": "full", "duration_ms": 0,
                    "details": {"peer": peer_slug, "output": output}})

    summary = report["summary"]
    summary["pass"] = sum(1 for r in results if r.get("status") == "pass")
    summary["fail"] = sum(1 for r in results if r.get("status") == "fail")
    summary["warn"] = sum(1 for r in results if r.get("status") == "warn")
    summary["total"] = len(results)
    return report
