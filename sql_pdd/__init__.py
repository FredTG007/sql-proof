"""sql-proof: proof-driven verification of SQL / dbt refactors.

Bounded adversarial verification: generate many small edge-case databases,
run the old and the new query on each, check six semantic invariants and
shrink any failing database to a minimal, human-readable counterexample.
"""

__version__ = "0.1.0"

from .verifier import VerificationResult, verify  # noqa: E402,F401
