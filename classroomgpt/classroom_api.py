from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from cryptography.fernet import InvalidToken
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy import select

from .config import settings
from .db import GoogleAccount, SessionLocal
from .oauth import SCOPES
from .security import decrypt_secret, encrypt_secret

Identifier = Annotated[
    str,
    Field(strict=True, min_length=1, max_length=255, pattern=r"^\S+$"),
]
Days = Annotated[int, Field(strict=True, ge=1, le=90)]

_IDENTIFIER_ADAPTER = TypeAdapter(Identifier)
_DAYS_ADAPTER = TypeAdapter(Days)


class ClassroomError(Exception):
    """A safe, user-facing Classroom tool failure."""


class ClassroomInputError(ClassroomError):
    """An invalid direct API argument."""


class ClassroomAPIError(ClassroomError):
    """A Google authentication, API, or response failure."""


def _validate_identifier(value: object, parameter: str) -> str:
    try:
        return _IDENTIFIER_ADAPTER.validate_python(value)
    except ValidationError:
        raise ClassroomInputError(
            f"{parameter} must be a non-empty ID without whitespace."
        ) from None


def _validate_days(value: object) -> int:
    try:
        return _DAYS_ADAPTER.validate_python(value)
    except ValidationError:
        raise ClassroomInputError("days must be an integer from 1 to 90.") from None


def _auth_error(error: GoogleAuthError) -> ClassroomAPIError:
    if isinstance(error, RefreshError):
        return ClassroomAPIError(
            "Google authorization expired or was revoked. Reconnect Google Classroom."
        )
    return ClassroomAPIError(
        "Google authentication failed. Reconnect Google Classroom."
    )


def service(account_id: Identifier) -> Any:
    account_id = _validate_identifier(account_id, "account_id")
    db = SessionLocal()
    try:
        account = db.scalar(select(GoogleAccount).where(GoogleAccount.id == account_id))
        if account is None:
            raise ClassroomAPIError("Google account is not connected.")

        try:
            stored_refresh_token = decrypt_secret(account.refresh_token_encrypted)
        except InvalidToken:
            raise ClassroomAPIError(
                "The stored Google credential cannot be decrypted. Check the token encryption key."
            ) from None
        credentials = Credentials(
            None,
            refresh_token=stored_refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            scopes=SCOPES,
        )
        try:
            credentials.refresh(GoogleRequest())
        except GoogleAuthError as exc:
            raise _auth_error(exc) from exc
        except (TimeoutError, OSError) as exc:
            raise ClassroomAPIError(
                "Could not reach Google authentication. Try again."
            ) from exc

        if (
            credentials.refresh_token
            and credentials.refresh_token != stored_refresh_token
        ):
            account.refresh_token_encrypted = encrypt_secret(credentials.refresh_token)
            db.commit()

        return build("classroom", "v1", credentials=credentials, cache_discovery=False)
    finally:
        db.close()


def _http_error(error: HttpError) -> ClassroomAPIError:
    try:
        status = int(error.resp.status)
    except (AttributeError, TypeError, ValueError):
        status = None

    if status == 401:
        return ClassroomAPIError(
            "Google authorization expired or was revoked. Reconnect Google Classroom."
        )
    if status == 403:
        return ClassroomAPIError(
            "Google denied this Classroom request. Check account access and granted scopes."
        )
    if status == 404:
        return ClassroomAPIError(
            "The requested Classroom course or coursework was not found or is inaccessible."
        )
    if status == 429 or (status is not None and status >= 500):
        return ClassroomAPIError(
            f"Google Classroom is temporarily unavailable (HTTP {status}). Try again."
        )
    if status is not None:
        return ClassroomAPIError(f"Google Classroom request failed (HTTP {status}).")
    return ClassroomAPIError("Google Classroom request failed.")


def _pages(
    request: Callable[..., Any],
    key: str,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    page_token: str | None = None
    seen_page_tokens: set[str] = set()

    while True:
        parameters: dict[str, Any] = {"pageSize": 100}
        if page_token is not None:
            parameters["pageToken"] = page_token

        try:
            response = request(**parameters).execute()
        except HttpError as exc:
            raise _http_error(exc) from exc
        except GoogleAuthError as exc:
            raise _auth_error(exc) from exc
        except (TimeoutError, OSError) as exc:
            raise ClassroomAPIError(
                "Could not reach Google Classroom. Try again."
            ) from exc

        if not isinstance(response, dict):
            raise ClassroomAPIError("Google Classroom returned a malformed response.")
        if key not in response:
            raise ClassroomAPIError(
                f"Google Classroom returned a malformed response: missing '{key}'."
            )

        page_results = response[key]
        if not isinstance(page_results, list) or any(
            not isinstance(item, dict) for item in page_results
        ):
            raise ClassroomAPIError(
                f"Google Classroom returned a malformed '{key}' response."
            )
        results.extend(page_results)

        next_page_token = response.get("nextPageToken")
        if next_page_token in (None, ""):
            return results
        if not isinstance(next_page_token, str):
            raise ClassroomAPIError(
                "Google Classroom returned a malformed pagination token."
            )
        if next_page_token in seen_page_tokens:
            raise ClassroomAPIError(
                "Google Classroom returned a repeated pagination token."
            )

        seen_page_tokens.add(next_page_token)
        page_token = next_page_token


def _courses(classroom: Any) -> list[dict[str, Any]]:
    return _pages(
        lambda **parameters: classroom.courses().list(
            courseStates=["ACTIVE"], **parameters
        ),
        "courses",
    )


def courses(account_id: Identifier) -> list[dict[str, Any]]:
    return _courses(service(account_id))


def _assignments(classroom: Any, course_id: str) -> list[dict[str, Any]]:
    return _pages(
        lambda **parameters: (
            classroom.courses().courseWork().list(courseId=course_id, **parameters)
        ),
        "courseWork",
    )


def assignments(account_id: Identifier, course_id: Identifier) -> list[dict[str, Any]]:
    course_id = _validate_identifier(course_id, "course_id")
    return _assignments(service(account_id), course_id)


def materials(account_id: Identifier, course_id: Identifier) -> list[dict[str, Any]]:
    course_id = _validate_identifier(course_id, "course_id")
    classroom = service(account_id)
    return _pages(
        lambda **parameters: (
            classroom.courses()
            .courseWorkMaterials()
            .list(courseId=course_id, **parameters)
        ),
        "courseWorkMaterial",
    )


def announcements(
    account_id: Identifier, course_id: Identifier
) -> list[dict[str, Any]]:
    course_id = _validate_identifier(course_id, "course_id")
    classroom = service(account_id)
    return _pages(
        lambda **parameters: (
            classroom.courses().announcements().list(courseId=course_id, **parameters)
        ),
        "announcements",
    )


def submissions(
    account_id: Identifier,
    course_id: Identifier,
    work_id: Identifier,
) -> list[dict[str, Any]]:
    course_id = _validate_identifier(course_id, "course_id")
    work_id = _validate_identifier(work_id, "work_id")
    classroom = service(account_id)
    return _pages(
        lambda **parameters: (
            classroom.courses()
            .courseWork()
            .studentSubmissions()
            .list(courseId=course_id, courseWorkId=work_id, **parameters)
        ),
        "studentSubmissions",
    )


def _due_at(work: dict[str, Any]) -> datetime | None:
    due_date = work.get("dueDate")
    if due_date is None:
        return None
    if not isinstance(due_date, dict):
        raise ClassroomAPIError(
            "Google Classroom returned malformed coursework due-date data."
        )

    try:
        year = due_date["year"]
        month = due_date["month"]
        day = due_date["day"]
        if any(
            isinstance(value, bool) or not isinstance(value, int)
            for value in (year, month, day)
        ):
            raise TypeError

        due_time = work.get("dueTime")
        if due_time is None:
            hour, minute, second = 23, 59, 0
        else:
            if not isinstance(due_time, dict):
                raise TypeError
            hour = due_time["hours"]
            minute = due_time["minutes"]
            second = due_time.get("seconds", 0)
            if any(
                isinstance(value, bool) or not isinstance(value, int)
                for value in (hour, minute, second)
            ):
                raise TypeError

        return datetime(
            year,
            month,
            day,
            hour,
            minute,
            second,
            tzinfo=UTC,
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ClassroomAPIError(
            "Google Classroom returned invalid coursework due-date or due-time fields."
        ) from exc


def deadlines(account_id: Identifier, days: Days = 14) -> list[dict[str, Any]]:
    account_id = _validate_identifier(account_id, "account_id")
    days = _validate_days(days)
    now = datetime.now(UTC)
    end = now + timedelta(days=days)
    result: list[dict[str, Any]] = []
    classroom = service(account_id)

    for course in _courses(classroom):
        course_id = course.get("id")
        if not isinstance(course_id, str) or not course_id:
            raise ClassroomAPIError(
                "Google Classroom returned a course without a valid ID."
            )

        for work in _assignments(classroom, course_id):
            due = _due_at(work)
            if due is None or not now <= due <= end:
                continue

            work_id = work.get("id")
            if not isinstance(work_id, str) or not work_id:
                raise ClassroomAPIError(
                    "Google Classroom returned due coursework without a valid ID."
                )
            result.append(
                {
                    "courseId": course_id,
                    "courseName": course.get("name"),
                    "courseWorkId": work_id,
                    "title": work.get("title"),
                    "dueAt": due.isoformat(),
                    "link": work.get("alternateLink"),
                }
            )

    return sorted(result, key=lambda item: item["dueAt"])
