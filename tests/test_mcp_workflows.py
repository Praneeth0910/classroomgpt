import asyncio
from types import SimpleNamespace

from mcp.server.fastmcp import Context
from mcp.server.lowlevel.server import RequestContext

from classroomgpt import academic, classroom_api, mcp_server


def _context():
    request = SimpleNamespace(
        headers={"authorization": "Bearer test-token"},
    )
    request_context = RequestContext(
        request_id="workflow-test",
        meta=None,
        session=None,
        lifespan_context=None,
        request=request,
    )
    return Context(request_context=request_context, fastmcp=mcp_server.mcp)


def _invoke(name, arguments):
    async def call():
        return await mcp_server.mcp._tool_manager.call_tool(
            name,
            arguments,
            context=_context(),
            convert_result=True,
        )

    content, structured = asyncio.run(call())
    assert content
    return structured


def test_deadline_priority_tool_uses_live_data_and_keeps_stable_contract(monkeypatch):
    deadlines = [
        {
            "courseId": "course-1",
            "courseName": "Biology",
            "courseWorkId": "work-1",
            "title": "Lab report",
            "dueAt": "2026-12-05T12:00:00+00:00",
            "link": None,
        }
    ]
    monkeypatch.setattr(mcp_server, "verify_app_token", lambda token: "account-1")
    monkeypatch.setattr(classroom_api, "deadlines", lambda account_id, days: deadlines)

    priority_result = _invoke("get_deadline_priorities", {"days": 7})
    assert priority_result["data_source"] == "live"
    assert priority_result["prioritized_deadlines"][0]["priority"] == "urgent"

    plan = _invoke("create_study_plan", {"days": 7})
    assert set(plan) == {"window_days", "based_on", "tasks", "note"}
    assert set(plan["tasks"][0]) == {"date", "course", "task", "suggestion"}
    assert plan["tasks"][0]["task"] == "Lab report"


def test_workspace_and_assignment_explanation_tools_keep_sources_separate(monkeypatch):
    monkeypatch.setattr(mcp_server, "verify_app_token", lambda token: "account-1")
    monkeypatch.setattr(
        academic,
        "save_workspace",
        lambda account_id, kind, name, context_text, course_id: {
            "kind": kind,
            "name": name,
            "course_id": course_id,
            "context": context_text,
        },
    )
    monkeypatch.setattr(
        academic,
        "get_workspace_context",
        lambda account_id, course_id=None: {
            "data_source": "cached",
            "institution": {"name": "North Campus"},
            "course": {"course_id": course_id, "name": "Biology"},
        },
    )
    monkeypatch.setattr(
        classroom_api,
        "assignments",
        lambda account_id, course_id: [
            {"id": "work-1", "title": "Lab report", "description": "Compare samples."}
        ],
    )

    saved = _invoke(
        "save_academic_workspace",
        {
            "workspace_type": "course",
            "name": "Biology",
            "context": "Use the lab rubric.",
            "course_id": "course-1",
        },
    )
    assert saved["data_source"] == "cached"
    assert saved["workspace"]["kind"] == "course"
    assert saved["workspace"]["course_id"] == "course-1"

    result = _invoke(
        "prepare_assignment_explanation",
        {"course_id": "course-1", "coursework_id": "work-1"},
    )
    assert result["assignment"]["description"] == "Compare samples."
    assert result["data_sources"] == {
        "assignment": "live",
        "academic_context": "cached",
    }


def test_material_tools_label_user_supplied_content(monkeypatch):
    monkeypatch.setattr(mcp_server, "verify_app_token", lambda token: "account-1")
    monkeypatch.setattr(
        academic,
        "get_workspace_context",
        lambda account_id, course_id=None: {
            "data_source": "cached",
            "institution": None,
            "course": None,
        },
    )

    extracted = _invoke(
        "extract_material_text",
        {
            "filename": "notes.txt",
            "content_base64": "Q2xhc3Nyb29tIGJpb2xvZ3kgbm90ZXMu",
        },
    )
    assert extracted["text"] == "Classroom biology notes."
    assert extracted["data_source"] == "user_provided"

    summary = _invoke(
        "summarize_course_material",
        {
            "course_id": "course-1",
            "title": "Cell biology",
            "text": (
                "Cells contain genetic material. Cells use energy to grow. "
                "Membranes regulate what enters and leaves cells."
            ),
            "max_sentences": 2,
        },
    )
    assert summary["data_source"] == "user_provided"
    assert summary["data_sources"]["academic_context"] == "cached"
    assert summary["method"] == "extractive_frequency"
