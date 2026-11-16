"""Demo access levels. This is not authentication.

The sidebar selector is the only access check. Directory roles stored on
people are labels, not grants. The same rules apply to the UI and to chat
retrieval.
"""

from __future__ import annotations

from src.ops.errors import PermissionDenied

ROLES = ("public", "officer", "team_lead", "recruitment", "admin")

ROLE_LABELS = {
    "public": "Public / member",
    "officer": "Officer",
    "team_lead": "Team leadership",
    "recruitment": "Recruitment-sensitive",
    "admin": "Admin",
}

# Domains are not a ladder. Recruitment is not implied by team leadership.
_READ = {
    "public_docs": set(ROLES),
    "operations": {"officer", "team_lead", "recruitment", "admin"},
    "leadership": {"team_lead", "admin"},
    "recruitment": {"recruitment", "admin"},
    "admin": {"admin"},
}


def normalize_role(role: str | None) -> str:
    role = (role or "public").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "member": "public",
        "public/member": "public",
        "team_leadership": "team_lead",
        "leadership": "team_lead",
        "recruitment_sensitive": "recruitment",
    }
    role = aliases.get(role, role)
    if role not in ROLES:
        raise PermissionDenied(f"Unknown demo role '{role}'.")
    return role


def can(role: str, domain: str) -> bool:
    role = normalize_role(role)
    allowed = _READ.get(domain)
    if allowed is None:
        raise PermissionDenied(f"Unknown permission domain '{domain}'.")
    return role in allowed


def require(role: str, domain: str) -> str:
    role = normalize_role(role)
    if not can(role, domain):
        raise PermissionDenied(
            f"The demo role '{ROLE_LABELS.get(role, role)}' cannot access "
            f"{domain.replace('_', ' ')} records."
        )
    return role


def can_write_operations(role: str) -> bool:
    return can(role, "operations") and normalize_role(role) != "public"


def assert_team_write(role: str, acting_team_id: str | None, record_team_id: str | None) -> None:
    """Officers edit their selected team. Admin edits every team.

    Reads of non-recruitment operational records stay cross-team so a blocked
    dependency is visible. Writes do not.
    """
    role = require(role, "operations")
    if role == "admin":
        return
    if not acting_team_id or not record_team_id or acting_team_id != record_team_id:
        raise PermissionDenied(
            "This demo role can change records only for the team selected in "
            "the sidebar. Nothing was written."
        )
