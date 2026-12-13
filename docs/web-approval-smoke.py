"""웹 승인 UI 스모크 — 서버 없이 TestClient로 같은 경로를 눌러 본다(기록용)."""
import re
from fastapi.testclient import TestClient
from deadline_keeper import webapp

c = TestClient(webapp.app, follow_redirects=False)


def text(html: str) -> str:
    body = re.search(r"<body>(.*)</body>", html, re.S)
    src = body.group(1) if body else html
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", src)).strip()


print("GET /                         ->", c.get("/").status_code, "| 공고", c.get("/api/health").json()["postings"], "건")
r = c.post("/run/p-001")
sid = r.headers["location"].rsplit("/", 1)[-1]
print("POST /run/p-001               ->", r.status_code, "| session", sid)
card = c.get(f"/s/{sid}").text
print("GET  /s/{sid} (승인 카드)     ->", 200, "|", text(card)[:220], "...")
r = c.post(f"/s/{sid}/decide", data={"approved": "1", "note": "스모크 승인"})
print("POST /s/{sid}/decide approved ->", r.status_code, "|", text(c.get(f"/s/{sid}").text)[:200], "...")
r = c.post("/run/p-003")
print("POST /run/p-003 (마감 경과)   ->", r.status_code, r.json() if "json" in r.headers.get("content-type", "") else "")
