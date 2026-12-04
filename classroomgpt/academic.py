import math
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from cryptography.fernet import InvalidToken
from sqlalchemy import select

from .db import AcademicWorkspace, GoogleAccount, SessionLocal
from .security import decrypt_secret, encrypt_secret

WorkspaceKind = Literal["institution", "course"]
MAX_WORKSPACE_CONTEXT_LENGTH = 8_000


class AcademicContextError(ValueError):
    """Invalid or unavailable academic workspace context."""


def _workspace_key(kind: WorkspaceKind, course_id: str | None) -> str:
    if kind == "institution":
        if course_id is not None:
            raise AcademicContextError(
                "Institution workspaces must not have a course ID."
            )
        return "institution"
    if kind != "course":
        raise AcademicContextError("Workspace type must be institution or course.")
    if (
        not isinstance(course_id, str)
        or not course_id
        or course_id.isspace()
        or any(char.isspace() for char in course_id)
    ):
        raise AcademicContextError("Course workspaces require a valid course ID.")
    return f"course:{course_id}"


def _serialize_workspace(workspace: AcademicWorkspace) -> dict[str, Any]:
    updated_at = workspace.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    try:
        context_text = decrypt_secret(workspace.context_encrypted)
    except InvalidToken:
        raise AcademicContextError(
            "Saved workspace context cannot be decrypted. Check the token encryption key."
        ) from None
    return {
        "workspace_id": workspace.id,
        "kind": workspace.kind,
        "course_id": workspace.course_id,
        "name": workspace.name,
        "context": context_text,
        "updated_at": updated_at.isoformat(),
    }


def save_workspace(
    account_id: str,
    kind: WorkspaceKind,
    name: str,
    context_text: str,
    course_id: str | None = None,
) -> dict[str, Any]:
    if not name.strip() or len(name) > 255:
        raise AcademicContextError("Workspace name must be 1 to 255 characters.")
    if len(context_text) > MAX_WORKSPACE_CONTEXT_LENGTH:
        raise AcademicContextError(
            f"Workspace context must be at most {MAX_WORKSPACE_CONTEXT_LENGTH} characters."
        )
    key = _workspace_key(kind, course_id)

    with SessionLocal() as db:
        if db.get(GoogleAccount, account_id) is None:
            raise AcademicContextError("Google account is not connected.")
        workspace = db.scalar(
            select(AcademicWorkspace).where(
                AcademicWorkspace.account_id == account_id,
                AcademicWorkspace.workspace_key == key,
            )
        )
        if workspace is None:
            workspace = AcademicWorkspace(
                id=str(uuid.uuid4()),
                account_id=account_id,
                workspace_key=key,
                kind=kind,
                course_id=course_id,
                name=name.strip(),
                context_encrypted=encrypt_secret(context_text.strip()),
            )
            db.add(workspace)
        else:
            workspace.name = name.strip()
            workspace.context_encrypted = encrypt_secret(context_text.strip())
        db.commit()
        db.refresh(workspace)
        return _serialize_workspace(workspace)


def get_workspace_context(
    account_id: str,
    course_id: str | None = None,
) -> dict[str, Any]:
    if course_id is not None:
        _workspace_key("course", course_id)

    keys = ["institution"]
    if course_id is not None:
        keys.append(f"course:{course_id}")

    with SessionLocal() as db:
        if db.get(GoogleAccount, account_id) is None:
            raise AcademicContextError("Google account is not connected.")
        workspaces = db.scalars(
            select(AcademicWorkspace).where(
                AcademicWorkspace.account_id == account_id,
                AcademicWorkspace.workspace_key.in_(keys),
            )
        ).all()
    by_key = {workspace.workspace_key: workspace for workspace in workspaces}
    return {
        "data_source": "cached",
        "institution": (
            _serialize_workspace(by_key["institution"])
            if "institution" in by_key
            else None
        ),
        "course": (
            _serialize_workspace(by_key[f"course:{course_id}"])
            if course_id is not None and f"course:{course_id}" in by_key
            else None
        ),
    }


def prioritize_deadlines(
    deadlines: list[dict[str, Any]],
    now: datetime | None = None,
) -> dict[str, Any]:
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        raise AcademicContextError(
            "Priority calculation requires a timezone-aware time."
        )

    ranked: list[tuple[int, datetime, dict[str, Any]]] = []
    for deadline in deadlines:
        try:
            due_at = datetime.fromisoformat(deadline["dueAt"])
        except (KeyError, TypeError, ValueError):
            raise AcademicContextError(
                "A deadline is missing a valid dueAt timestamp."
            ) from None
        if due_at.tzinfo is None:
            raise AcademicContextError(
                "A deadline dueAt timestamp must include a timezone."
            )
        hours_remaining = max(
            0,
            math.ceil((due_at - current_time).total_seconds() / 3600),
        )

        if hours_remaining <= 24:
            score, priority, reason = 90, "urgent", "Due within 24 hours."
        elif hours_remaining <= 72:
            score, priority, reason = 75, "high", "Due within 3 days."
        elif hours_remaining <= 168:
            score, priority, reason = 55, "normal", "Due within 7 days."
        else:
            score, priority, reason = (
                35,
                "upcoming",
                "Due later in the selected window.",
            )

        ranked.append(
            (
                score,
                due_at,
                {
                    **deadline,
                    "priority": priority,
                    "priority_score": score,
                    "priority_reason": reason,
                },
            )
        )

    ranked.sort(key=lambda item: (-item[0], item[1]))
    return {
        "data_source": "live",
        "prioritized_deadlines": [item[2] for item in ranked],
    }


def study_suggestion(priority: str) -> str:
    if priority == "urgent":
        return "Start today: identify the required deliverables and reserve a final review block."
    if priority == "high":
        return (
            "Schedule focused work within two days and reserve time for a final review."
        )
    if priority == "normal":
        return "Break the work into milestones and schedule them before the deadline."
    return "Add an initial work session to your schedule before this deadline becomes urgent."
