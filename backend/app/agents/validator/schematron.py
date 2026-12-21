"""Schematron runner with Python fallback (blueprint 5.1 step 2).

If official PINT AE Schematron/XSLT files are present in ``app/rules/pint_ae``
and Saxon is importable, they are used (authoritative). Otherwise the
deterministic Python rules in :mod:`app.rules.pint_ae.rules` run and the result
is flagged as the fallback. Either way the caller gets ``(findings, version)``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import get_settings
from app.core.schemas.validation import RuleFinding
from app.rules.pint_ae import rules as fallback_rules

_RULES_DIR = Path(__file__).resolve().parents[2] / "rules" / "pint_ae"


def _official_schematron_available() -> Path | None:
    if get_settings().schematron_fallback:
        return None
    for pattern in ("*.xslt", "*.sch.xslt", "*.sch"):
        for path in _RULES_DIR.glob(pattern):
            return path
    return None


def run(xml: str, invoice: dict[str, Any]) -> tuple[list[RuleFinding], str]:
    """Return ``(findings, rules_version)`` for the invoice.

    ``invoice`` is the canonical dict; ``xml`` is its UBL serialisation (used
    only by the official Schematron path).
    """
    sch = _official_schematron_available()
    if sch is not None:
        try:
            return _run_saxon(sch, xml), _read_version()
        except Exception:
            pass
    return fallback_rules.check(invoice), fallback_rules.RULES_VERSION


def _read_version() -> str:
    version_file = _RULES_DIR / "VERSION"
    if version_file.exists():
        for line in version_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("rules_version:"):
                return line.split(":", 1)[1].strip()
    return "official"


def _run_saxon(xslt_path: Path, xml: str) -> list[RuleFinding]:  # pragma: no cover
    """Execute compiled Schematron (SVRL) via Saxon and parse failed asserts."""
    from saxonche import PySaxonProcessor

    findings: list[RuleFinding] = []
    with PySaxonProcessor(license=False) as proc:
        xslt = proc.new_xslt30_processor()
        executable = xslt.compile_stylesheet(stylesheet_file=str(xslt_path))
        svrl = executable.transform_to_string(source_text=xml)
        findings.extend(_parse_svrl(svrl or ""))
    return findings


def _parse_svrl(svrl: str) -> list[RuleFinding]:  # pragma: no cover
    from lxml import etree

    ns = {"svrl": "http://purl.oclc.org/dsdl/svrl"}
    findings: list[RuleFinding] = []
    try:
        doc = etree.fromstring(svrl.encode("utf-8"))
    except Exception:
        return findings
    for failed in doc.findall(".//svrl:failed-assert", ns):
        flag = failed.get("flag") or "error"
        text_el = failed.find("svrl:text", ns)
        findings.append(
            RuleFinding(
                rule_id=failed.get("id") or "unknown",
                severity="error" if flag in {"fatal", "error"} else "warning",
                message=(text_el.text or "").strip() if text_el is not None else "",
                location=failed.get("location"),
            )
        )
    return findings


__all__ = ["run"]
