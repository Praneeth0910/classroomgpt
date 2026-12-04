from datetime import datetime, timezone, timedelta
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest
from googleapiclient.discovery import build
from sqlalchemy import select
from .db import SessionLocal, GoogleAccount
from .security import decrypt_secret
from .config import settings
from .oauth import SCOPES

def service(account_id):
    db = SessionLocal()
    try:
        a = db.scalar(select(GoogleAccount).where(GoogleAccount.id == account_id))
        if not a: raise ValueError("Google account is not connected")
        c = Credentials(None, refresh_token=decrypt_secret(a.refresh_token_encrypted),
            token_uri="https://oauth2.googleapis.com/token", client_id=settings.google_client_id,
            client_secret=settings.google_client_secret, scopes=SCOPES)
        c.refresh(GoogleRequest())
        return build("classroom", "v1", credentials=c, cache_discovery=False)
    finally: db.close()

def _pages(request, key):
    out, page = [], None
    while True:
        data = request(pageToken=page, pageSize=100).execute()
        out.extend(data.get(key, []))
        page = data.get("nextPageToken")
        if not page: return out

def courses(uid):
    s = service(uid)
    return _pages(lambda **kw: s.courses().list(courseStates=["ACTIVE"], **kw), "courses")

def assignments(uid, course_id):
    s = service(uid)
    return _pages(lambda **kw: s.courses().courseWork().list(courseId=course_id, **kw), "courseWork")

def materials(uid, course_id):
    s = service(uid)
    return _pages(lambda **kw: s.courses().courseWorkMaterials().list(courseId=course_id, **kw), "courseWorkMaterial")

def announcements(uid, course_id):
    s = service(uid)
    return _pages(lambda **kw: s.courses().announcements().list(courseId=course_id, **kw), "announcements")

def submissions(uid, course_id, work_id):
    s = service(uid)
    return _pages(lambda **kw: s.courses().courseWork().studentSubmissions().list(courseId=course_id, courseWorkId=work_id, **kw), "studentSubmissions")

def deadlines(uid, days=14):
    now, end = datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(days=max(1, min(days, 90)))
    result = []
    for course in courses(uid):
        for work in assignments(uid, course["id"]):
            d = work.get("dueDate")
            if not d: continue
            t = work.get("dueTime", {})
            due = datetime(d["year"], d["month"], d["day"], t.get("hours", 23), t.get("minutes", 59), t.get("seconds", 59), tzinfo=timezone.utc)
            if now <= due <= end:
                result.append({"courseId": course["id"], "courseName": course.get("name"), "courseWorkId": work["id"],
                    "title": work.get("title"), "dueAt": due.isoformat(), "link": work.get("alternateLink")})
    return sorted(result, key=lambda x: x["dueAt"])
