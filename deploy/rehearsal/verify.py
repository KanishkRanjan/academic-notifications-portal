"""Verify the data and the HTTPS session through the deployment gateway."""

import http.cookiejar
import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

origin, ca, ids_path = sys.argv[1:]
ids = json.loads(Path(ids_path).read_text().splitlines()[-1])
cookies = http.cookiejar.CookieJar()
client = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca)),
    urllib.request.HTTPCookieProcessor(cookies),
)


def request(path, body=None, csrf=None, expected=200):
    headers = {}
    if body is not None:
        headers.update({"Content-Type": "application/json", "Origin": origin})
    if csrf:
        headers["X-CSRFToken"] = csrf
    req = urllib.request.Request(
        origin + path, json.dumps(body).encode() if body is not None else None, headers
    )
    try:
        response = client.open(req, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        assert response.status == expected, (path, response.status, expected)
        return response.read()


assert b"Campus" in request("/")
assert json.loads(request("/api/health"))["status"] == "ready"
assert request("/static/admin/css/base.css")
assert request("/pdfjs/pdf.worker.min.mjs")
assert any(post["title"] == "Restore rehearsal" for post in json.loads(request("/api/public/posts")))
assert request(f"/api/files/{ids['public']}") == b"%PDF-1.4 public rehearsal"
request(f"/api/files/{ids['private']}", expected=403)
csrf = json.loads(request("/api/session"))["csrf"]
request("/api/login", {"username": "student", "password": "rehearsal-student-only-password"}, csrf)
assert any(cookie.name == "sessionid" and cookie.secure for cookie in cookies)
assert request(f"/api/files/{ids['private']}") == b"%PDF-1.4 private rehearsal"
assert any(form["receipt"] == ids["receipt"] for form in json.loads(request("/api/forms")))
print("HTTPS, secure login, static assets, public/private upload bytes and form receipt verified.")
