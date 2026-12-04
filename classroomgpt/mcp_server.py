from mcp.server.fastmcp import FastMCP, Context
from . import classroom_api
from .security import verify_app_token

mcp = FastMCP("ClassroomGPT", json_response=True)

def account(ctx: Context):
    req = ctx.request_context.request
    headers = getattr(req, "headers", {}) or {}
    value = headers.get("authorization", "")
    if not value.lower().startswith("bearer "): raise ValueError("Missing bearer token; connect Google account first.")
    return verify_app_token(value.split(" ", 1)[1])

@mcp.tool()
def list_courses(ctx: Context) -> list[dict]:
    """List the authenticated student's active courses."""
    return classroom_api.courses(account(ctx))

@mcp.tool()
def get_assignments(ctx: Context, course_id: str) -> list[dict]:
    """List assignments and coursework in a course."""
    return classroom_api.assignments(account(ctx), course_id)

@mcp.tool()
def get_upcoming_deadlines(ctx: Context, days: int = 14) -> list[dict]:
    """List assignments due in the next 1 to 90 days."""
    return classroom_api.deadlines(account(ctx), days)

@mcp.tool()
def get_submission_status(ctx: Context, course_id: str, coursework_id: str) -> list[dict]:
    """Get the student's submission state and grade for an assignment."""
    return classroom_api.submissions(account(ctx), course_id, coursework_id)

@mcp.tool()
def get_course_materials(ctx: Context, course_id: str) -> list[dict]:
    """List materials and attachment metadata; does not download file contents."""
    return classroom_api.materials(account(ctx), course_id)

@mcp.tool()
def get_announcements(ctx: Context, course_id: str) -> list[dict]:
    """List course announcements."""
    return classroom_api.announcements(account(ctx), course_id)

@mcp.tool()
def create_study_plan(ctx: Context, days: int = 7) -> dict:
    """Create a simple draft study plan based on due dates only."""
    items = classroom_api.deadlines(account(ctx), days)
    return {"window_days": days, "based_on": "Google Classroom due dates",
        "tasks": [{"date": x["dueAt"][:10], "course": x["courseName"], "task": x["title"],
        "suggestion": "Break into smaller steps and reserve a final review session."} for x in items],
        "note": "Draft only; no syllabus or personal calendar availability was inferred."}
