from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from classroomgpt import academic
from classroomgpt.db import AcademicWorkspace, Base, GoogleAccount


@pytest.fixture
def workspace_db(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(academic, "SessionLocal", session_factory)
    monkeypatch.setattr(academic, "encrypt_secret", lambda value: f"enc:{value}")
    monkeypatch.setattr(
        academic,
        "decrypt_secret",
        lambda value: value.removeprefix("enc:"),
    )
    with session_factory() as db:
        db.add_all(
            [
                GoogleAccount(
                    id="account-1",
                    google_sub="google-sub-1",
                    email="student-one@example.test",
                    refresh_token_encrypted="encrypted-refresh",
                    scopes="classroom.readonly",
                ),
                GoogleAccount(
                    id="account-2",
                    google_sub="google-sub-2",
                    email="student-two@example.test",
                    refresh_token_encrypted="encrypted-refresh",
                    scopes="classroom.readonly",
                ),
            ]
        )
        db.commit()
    yield session_factory
    engine.dispose()


def test_workspace_context_is_separate_and_encrypted(workspace_db):
    institution = academic.save_workspace(
        "account-1",
        "institution",
        "North Campus",
        "First-year biology program.",
    )
    academic.save_workspace(
        "account-1",
        "course",
        "Biology",
        "Focus on lab reports.",
        course_id="course-1",
    )
    academic.save_workspace(
        "account-1",
        "course",
        "Biology",
        "Updated focus on lab reports.",
        course_id="course-1",
    )

    context = academic.get_workspace_context("account-1", "course-1")
    assert institution["kind"] == "institution"
    assert context["data_source"] == "cached"
    assert context["institution"]["context"] == "First-year biology program."
    assert context["course"]["context"] == "Updated focus on lab reports."
    assert academic.get_workspace_context("account-2", "course-1")["course"] is None

    with workspace_db() as db:
        rows = db.scalars(
            select(AcademicWorkspace).where(AcademicWorkspace.account_id == "account-1")
        ).all()
    assert len(rows) == 2
    assert all("Focus on lab reports" not in row.context_encrypted for row in rows)


def test_workspace_validation_rejects_mismatched_scope_and_oversized_context():
    with pytest.raises(
        academic.AcademicContextError, match="must not have a course ID"
    ):
        academic.save_workspace("account-1", "institution", "School", "", "course-1")
    with pytest.raises(academic.AcademicContextError, match="valid course ID"):
        academic.save_workspace("account-1", "course", "Biology", "", "bad id")
    with pytest.raises(academic.AcademicContextError, match="at most"):
        academic.save_workspace(
            "account-1",
            "institution",
            "School",
            "x" * (academic.MAX_WORKSPACE_CONTEXT_LENGTH + 1),
        )


def test_deadline_priorities_are_explainable_and_stably_ordered():
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)
    items = [
        {
            "courseId": "course-1",
            "courseName": "Biology",
            "courseWorkId": "later",
            "title": "Essay",
            "dueAt": (now + timedelta(days=5)).isoformat(),
            "link": None,
        },
        {
            "courseId": "course-1",
            "courseName": "Biology",
            "courseWorkId": "soon",
            "title": "Quiz",
            "dueAt": (now + timedelta(hours=12)).isoformat(),
            "link": None,
        },
        {
            "courseId": "course-2",
            "courseName": "History",
            "courseWorkId": "upcoming",
            "title": "Reading",
            "dueAt": (now + timedelta(days=12)).isoformat(),
            "link": None,
        },
    ]

    result = academic.prioritize_deadlines(items, now=now)

    assert result["data_source"] == "live"
    assert [item["courseWorkId"] for item in result["prioritized_deadlines"]] == [
        "soon",
        "later",
        "upcoming",
    ]
    assert [item["priority"] for item in result["prioritized_deadlines"]] == [
        "urgent",
        "normal",
        "upcoming",
    ]
    assert (
        result["prioritized_deadlines"][0]["priority_reason"] == "Due within 24 hours."
    )


def test_deadline_priority_requires_timezone_aware_data():
    with pytest.raises(academic.AcademicContextError, match="include a timezone"):
        academic.prioritize_deadlines(
            [{"dueAt": "2026-12-05T12:00:00"}],
            now=datetime(2026, 12, 4, tzinfo=UTC),
        )


def test_deadline_priorities_sort_by_absolute_time_across_timezones():
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)
    items = [
        {"courseWorkId": "later", "dueAt": "2026-12-04T23:00:00+00:00"},
        {"courseWorkId": "earlier", "dueAt": "2026-12-05T00:30:00+02:00"},
    ]

    result = academic.prioritize_deadlines(items, now=now)

    assert [item["courseWorkId"] for item in result["prioritized_deadlines"]] == [
        "earlier",
        "later",
    ]
