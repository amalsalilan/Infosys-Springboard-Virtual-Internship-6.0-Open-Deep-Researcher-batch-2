"""Demo identities and server-side permission checks.

Demo tokens exist only when SIHV_DEMO_MODE is on. They are NOT a production authentication scheme;
a deployment would put this behind the organisation's identity provider.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, HTTPException

from .config import settings

DEMO_USERS = {
    "demo-viewer-token": ("viewer.demo", "viewer"),
    "demo-reviewer-token": ("reviewer.demo", "reviewer"),
    "demo-reviewer2-token": ("reviewer2.demo", "reviewer"),
    "demo-admin-token": ("admin.demo", "admin"),
}

PERMISSIONS = {
    "viewer": {"read"},
    "reviewer": {"read", "create_case", "upload", "run_checks", "verify", "review", "correct_field"},
    "admin": {"read", "create_case", "upload", "run_checks", "verify", "review", "correct_field",
              "resolve_critical", "reset_demo", "delete_case", "assign"},
}


@dataclass(frozen=True)
class User:
    name: str
    role: str

    def can(self, perm: str) -> bool:
        return perm in PERMISSIONS.get(self.role, set())


def current_user(x_demo_token: str | None = Header(default=None)) -> User:
    if not settings.demo_mode:
        raise HTTPException(503, "No identity provider configured (demo identities are disabled).")
    if not x_demo_token or x_demo_token not in DEMO_USERS:
        raise HTTPException(401, "Missing or unknown X-Demo-Token")
    name, role = DEMO_USERS[x_demo_token]
    return User(name, role)


def require(user: User, perm: str) -> None:
    if not user.can(perm):
        raise HTTPException(403, f"Role '{user.role}' is not permitted to {perm.replace('_', ' ')}")
