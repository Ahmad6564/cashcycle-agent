"""UAE PINT AE validation rules.

The Python fallback checker lives in :mod:`app.rules.pint_ae.rules`. If the
official Schematron files are present in this directory, the validator's
Schematron runner prefers them (blueprint 5.1).
"""

from app.rules.pint_ae.rules import RULES_VERSION, check

__all__ = ["RULES_VERSION", "check"]
