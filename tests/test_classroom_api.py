import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httplib2
import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from mcp.server.fastmcp.exceptions import ToolError

from classroomgpt import classroom_api, mcp_server


class FakeRequest:
    def __init__(self, response):
        self.response = response

    def execute(self):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeClassroomService:
    def __init__(self, responses):
        self.responses = {name: list(pages) for name, pages in responses.items()}
        self.calls = []
        self.route = None
        self.service_calls = 0

    def courses(self):
        self.route = "courses"
        return self

    def courseWork(self):
        self.route = "courseWork"
        return self

    def studentSubmissions(self):
        self.route = "studentSubmissions"
        return self

    def courseWorkMaterials(self):
        self.route = "courseWorkMaterial"
        return self

    def announcements(self):
        self.route = "announcements"
        return self

    def list(self, **parameters):
        route = self.route
        self.calls.append((route, parameters))
        return FakeRequest(self.responses[route].pop(0))


def install_service(monkeypatch, responses):
    service = FakeClassroomService(responses)

    def fake_service(account_id):
        assert account_id == "account-1"
        service.service_calls += 1
        return service

    monkeypatch.setattr(classroom_api, "service", fake_service)
    return service


def page_request(response):
    def request(**parameters):
        assert parameters.get("pageSize") == 100
        return FakeRequest(response)

    return request


def page_iterator_request(responses):
    def request(**parameters):
        assert parameters.get("pageSize") == 100
        return FakeRequest(next(responses))

    return request


def test_assignments_preserve_raw_payload_and_follow_pagination(monkeypatch):
    first = {"id": "work-1", "title": "Essay", "customField": {"keep": True}}
    second = {"id": "work-2", "title": "Reading"}
    service = install_service(
        monkeypatch,
        {
            "courseWork": [
                {"courseWork": [first], "nextPageToken": "next-page"},
                {"courseWork": [second]},
            ]
        },
    )

    assert classroom_api.assignments("account-1", "course-1") == [first, second]
    assert service.calls == [
        ("courseWork", {"courseId": "course-1", "pageSize": 100}),
        (
            "courseWork",
            {"courseId": "course-1", "pageSize": 100, "pageToken": "next-page"},
        ),
    ]


@pytest.mark.parametrize(
    ("function_name", "route", "response_key", "payload"),
    [
        (
            "materials",
            "courseWorkMaterial",
            "courseWorkMaterial",
            [{"id": "material-1", "title": "Notes", "customField": "preserved"}],
        ),
        (
            "announcements",
            "announcements",
            "announcements",
            [{"id": "announcement-1", "text": "Reminder"}],
        ),
    ],
)
def test_materials_and_announcements_preserve_raw_payload(
    monkeypatch, function_name, route, response_key, payload
):
    install_service(monkeypatch, {route: [{response_key: payload}]})

    result = getattr(classroom_api, function_name)("account-1", "course-1")

    assert result == payload


def test_submissions_preserve_raw_payload_and_pass_coursework_id(monkeypatch):
    payload = [{"id": "submission-1", "state": "TURNED_IN", "assignedGrade": 92}]
    service = install_service(
        monkeypatch,
        {"studentSubmissions": [{"studentSubmissions": payload}]},
    )

    assert classroom_api.submissions("account-1", "course-1", "work-1") == payload
    assert service.calls == [
        (
            "studentSubmissions",
            {
                "courseId": "course-1",
                "courseWorkId": "work-1",
                "pageSize": 100,
            },
        )
    ]


def test_deadlines_extract_utc_dates_and_sort_by_due_time(monkeypatch):
    today = datetime.now(UTC).date()
    soon = {
        "id": "work-soon",
        "title": "Quiz",
        "dueDate": {
            "year": (today + timedelta(days=1)).year,
            "month": (today + timedelta(days=1)).month,
            "day": (today + timedelta(days=1)).day,
        },
        "dueTime": {"hours": 8, "minutes": 30},
        "alternateLink": "https://classroom.google.com/work-soon",
    }
    later = {
        "id": "work-later",
        "title": "Essay",
        "dueDate": {
            "year": (today + timedelta(days=3)).year,
            "month": (today + timedelta(days=3)).month,
            "day": (today + timedelta(days=3)).day,
        },
    }
    service = install_service(
        monkeypatch,
        {
            "courses": [{"courses": [{"id": "course-1", "name": "Biology"}]}],
            "courseWork": [
                {
                    "courseWork": [
                        later,
                        {
                            "id": "past",
                            "dueDate": {
                                "year": (today - timedelta(days=1)).year,
                                "month": (today - timedelta(days=1)).month,
                                "day": (today - timedelta(days=1)).day,
                            },
                        },
                        {"id": "undated"},
                        soon,
                    ]
                }
            ],
        },
    )

    result = classroom_api.deadlines("account-1", days=7)

    assert [item["courseWorkId"] for item in result] == ["work-soon", "work-later"]
    assert result[0] == {
        "courseId": "course-1",
        "courseName": "Biology",
        "courseWorkId": "work-soon",
        "title": "Quiz",
        "dueAt": (
            datetime.combine(today + timedelta(days=1), datetime.min.time()).replace(
                hour=8, minute=30, tzinfo=UTC
            )
        ).isoformat(),
        "link": "https://classroom.google.com/work-soon",
    }
    assert result[1]["dueAt"].endswith("23:59:00+00:00")
    assert service.calls[0][0] == "courses"
    assert service.calls[1][1]["courseId"] == "course-1"
    assert service.service_calls == 1


def test_deadlines_reject_malformed_due_date_fields(monkeypatch):
    today = datetime.now(UTC).date()
    install_service(
        monkeypatch,
        {
            "courses": [{"courses": [{"id": "course-1"}]}],
            "courseWork": [
                {"courseWork": [{"id": "work-1", "dueDate": {"year": today.year}}]}
            ],
        },
    )

    with pytest.raises(
        classroom_api.ClassroomAPIError, match="invalid coursework due-date"
    ):
        classroom_api.deadlines("account-1", days=7)


@pytest.mark.parametrize(
    ("operation", "arguments", "message"),
    [
        ("assignments", ("account-1", " "), "course_id"),
        ("materials", ("account-1", ""), "course_id"),
        ("submissions", ("account-1", "course-1", "bad id"), "work_id"),
        ("deadlines", ("account-1", 0), "1 to 90"),
        ("deadlines", ("account-1", 91), "1 to 90"),
    ],
)
def test_api_rejects_invalid_arguments_before_google_calls(
    monkeypatch, operation, arguments, message
):
    monkeypatch.setattr(
        classroom_api,
        "service",
        lambda account_id: pytest.fail(
            f"Invalid arguments must be rejected before API calls: {account_id}."
        ),
    )

    with pytest.raises(classroom_api.ClassroomInputError, match=message):
        getattr(classroom_api, operation)(*arguments)


def test_pages_reject_missing_collection_and_malformed_items():
    with pytest.raises(classroom_api.ClassroomAPIError, match="missing 'courseWork'"):
        classroom_api._pages(page_request({}), "courseWork")

    with pytest.raises(classroom_api.ClassroomAPIError, match="malformed 'courseWork'"):
        classroom_api._pages(
            page_request({"courseWork": ["not-an-object"]}),
            "courseWork",
        )


def test_pages_reject_repeated_pagination_tokens():
    responses = iter(
        [
            {"courseWork": [], "nextPageToken": "same"},
            {"courseWork": [], "nextPageToken": "same"},
        ]
    )

    with pytest.raises(
        classroom_api.ClassroomAPIError, match="repeated pagination token"
    ):
        classroom_api._pages(page_iterator_request(responses), "courseWork")


def test_pages_reject_malformed_pagination_tokens():
    with pytest.raises(
        classroom_api.ClassroomAPIError, match="malformed pagination token"
    ):
        classroom_api._pages(
            page_request({"courseWork": [], "nextPageToken": 123}),
            "courseWork",
        )


def test_google_http_errors_are_sanitized():
    error = HttpError(
        httplib2.Response({"status": "403", "reason": "Forbidden"}),
        b"private Google response body",
    )
    with pytest.raises(
        classroom_api.ClassroomAPIError, match="granted scopes"
    ) as exc_info:
        classroom_api._pages(page_request(error), "courseWork")

    assert "private Google response body" not in str(exc_info.value)


def test_google_refresh_failure_during_pagination_requests_reconnection():
    with pytest.raises(classroom_api.ClassroomAPIError, match="expired or was revoked"):
        classroom_api._pages(
            page_request(RefreshError("invalid_grant")),
            "courseWork",
        )


def test_expired_google_credentials_request_reconnection(monkeypatch):
    class FakeSession:
        def scalar(self, query):
            assert query is not None
            return SimpleNamespace(refresh_token_encrypted="encrypted")

        def close(self):
            pass

    class FakeCredentials:
        def __init__(self, *args, **kwargs):
            assert args == (None,)
            assert kwargs["refresh_token"] == "refresh-token"

        def refresh(self, request):
            assert request is not None
            raise RefreshError("invalid_grant")

    def fake_decrypt(value):
        assert value == "encrypted"
        return "refresh-token"

    monkeypatch.setattr(classroom_api, "SessionLocal", FakeSession)
    monkeypatch.setattr(classroom_api, "Credentials", FakeCredentials)
    monkeypatch.setattr(classroom_api, "GoogleRequest", object)
    monkeypatch.setattr(classroom_api, "decrypt_secret", fake_decrypt)

    with pytest.raises(classroom_api.ClassroomAPIError, match="expired or was revoked"):
        classroom_api.service("account-1")


@pytest.mark.parametrize(
    ("refreshed_token", "expected_encrypted", "expected_commits"),
    [
        ("rotated-refresh-token", "encrypted-rotated-token", 1),
        ("refresh-token", "encrypted-original-token", 0),
    ],
)
def test_successful_google_refresh_persists_only_rotated_refresh_tokens(
    monkeypatch, refreshed_token, expected_encrypted, expected_commits
):
    account = SimpleNamespace(refresh_token_encrypted="encrypted-original-token")

    class FakeSession:
        def __init__(self):
            self.commits = 0
            self.closed = False

        def scalar(self, query):
            assert query is not None
            return account

        def commit(self):
            self.commits += 1

        def close(self):
            self.closed = True

    session = FakeSession()

    class FakeCredentials:
        def __init__(self, *args, **kwargs):
            assert kwargs["refresh_token"] == "refresh-token"
            self.refresh_token = "refresh-token"

        def refresh(self, request):
            assert request is not None
            self.refresh_token = refreshed_token

    sentinel = object()
    monkeypatch.setattr(classroom_api, "SessionLocal", lambda: session)
    monkeypatch.setattr(classroom_api, "Credentials", FakeCredentials)
    monkeypatch.setattr(classroom_api, "GoogleRequest", object)
    monkeypatch.setattr(classroom_api, "decrypt_secret", lambda value: "refresh-token")
    monkeypatch.setattr(
        classroom_api, "encrypt_secret", lambda value: "encrypted-rotated-token"
    )
    monkeypatch.setattr(classroom_api, "build", lambda *args, **kwargs: sentinel)

    assert classroom_api.service("account-1") is sentinel
    assert account.refresh_token_encrypted == expected_encrypted
    assert session.commits == expected_commits
    assert session.closed


def test_mcp_keeps_tool_names_and_exposes_argument_constraints():
    tools = {tool.name: tool for tool in asyncio.run(mcp_server.mcp.list_tools())}

    legacy_tool_names = {
        "list_courses",
        "get_assignments",
        "get_upcoming_deadlines",
        "get_submission_status",
        "get_course_materials",
        "get_announcements",
        "create_study_plan",
    }
    assert legacy_tool_names <= set(tools)
    assert {
        "get_deadline_priorities",
        "save_academic_workspace",
        "get_academic_context",
        "prepare_assignment_explanation",
        "extract_material_text",
        "summarize_course_material",
    } <= set(tools)
    assignment_id = tools["get_assignments"].inputSchema["properties"]["course_id"]
    assert assignment_id["minLength"] == 1
    assert assignment_id["pattern"] == r"^\S+$"
    submission_ids = tools["get_submission_status"].inputSchema["properties"]
    assert submission_ids["course_id"]["minLength"] == 1
    assert submission_ids["coursework_id"]["minLength"] == 1
    days = tools["get_upcoming_deadlines"].inputSchema["properties"]["days"]
    assert (days["minimum"], days["maximum"]) == (1, 90)
    assignment_output = tools["get_assignments"].outputSchema["properties"]["result"]
    assert assignment_output["items"] == {
        "additionalProperties": True,
        "type": "object",
    }
    assert tools["create_study_plan"].outputSchema["additionalProperties"] is True


def test_mcp_converts_classroom_failures_to_safe_tool_errors():
    def fail():
        raise classroom_api.ClassroomAPIError(
            "Google Classroom request failed (HTTP 403)."
        )

    with pytest.raises(ToolError, match="HTTP 403"):
        mcp_server._call_classroom_api(fail)
