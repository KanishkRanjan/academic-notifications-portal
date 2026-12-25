"""Attack the running portal through its gateway, the way a student without an account could.

Runs only against the rehearsal or another disposable copy: attack.py ORIGIN CA_FILE
"""

import http.client
import json
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

origin, ca = sys.argv[1:]
address = urlsplit(origin)
context = ssl.create_default_context(cafile=ca)
SLOW = 60  # more than the workers can answer at a time


def ask(method, path, body=None, headers=None, timeout=15):
    connection = http.client.HTTPSConnection(address.hostname, address.port, context=context, timeout=timeout)
    connection.request(method, path, body, headers or {})
    response = connection.getresponse()
    text = response.read()
    connection.close()
    return response, text


def visitor():
    response, text = ask("GET", "/api/session")
    cookie = response.getheader("Set-Cookie").split(";")[0]
    return {
        "Cookie": cookie,
        "X-CSRFToken": json.loads(text)["csrf"],
        "Origin": origin,
        "Referer": origin + "/",
        "Content-Type": "application/json",
    }


def slow_sender(path, size=60_000, cookie=""):
    """Promises a message of a size, and stops long before its end."""
    plain = socket.create_connection((address.hostname, address.port), timeout=10)
    secure = context.wrap_socket(plain, server_hostname=address.hostname)
    head = f"POST {path} HTTP/1.1\r\nHost: {address.netloc}\r\nContent-Type: application/json\r\n"
    head += f"Cookie: {cookie}\r\nContent-Length: {size}\r\n\r\n"
    # The gateway passes a message on once it has this much of it.
    secure.sendall(head.encode() + b" " * (1 if size < 65_536 else 70_000))
    return secure


def refused(body, headers, *statuses):
    """The portal answers without reading the message, and hangs up. A gateway that is still passing it
    on then says 502 now and then, so the portal also has to be there for the next visitor."""
    status = ask("POST", "/api/login", body, headers)[0].status
    assert status in {*statuses, 502}, status
    assert ask("GET", "/api/session")[0].status == 200


# What a page may do, and a stricter rule for files that somebody uploaded.
for path in ("/", "/inbox", "/api/session", "/static/admin/css/base.css"):
    response, _ = ask("GET", path)
    policy = response.getheader("Content-Security-Policy") or ""
    assert "default-src 'self'" in policy and "object-src 'none'" in policy, (path, policy)
    assert "camera=()" in (response.getheader("Permissions-Policy") or ""), path
    # Each once: a browser ignores some of these when Django and the gateway both send them.
    for name, value in {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "SAMEORIGIN",
        "Referrer-Policy": "same-origin",
        "Cross-Origin-Opener-Policy": "same-origin",
    }.items():
        assert response.getheader(name) == value, (path, name, response.getheader(name))
    assert len(response.headers.get_all("Content-Security-Policy")) == 1, path

# Too large, with and without saying so.
headers = visitor()
large = b'{"username": "' + b"x" * 100_000 + b'"}'
refused(large, headers, 413)
huge = {**headers, "Content-Length": str(500 * 1024 * 1024)}
# Enough of it for the gateway to pass it on.
refused(b" " * 70_000, huge, 413)
pieces = (b"x" * 1000 for _ in range(200))
refused(pieces, headers, 411, 413)

# An invented address does not help to guess a password.
for number in range(11):
    guess = json.dumps({"username": "somebody", "password": "wrong"})
    forged = {f"X-{name}": f"192.0.2.{number}" for name in ("Client-Address", "Forwarded-For", "Real-IP")}
    response, text = ask("POST", "/api/login", guess, {**headers, **forged})
    assert response.status == 400, (response.status, text)
assert b"too many attempts" in text, text

# Many slow senders at once. Everybody else is still answered at once.
login = json.dumps({"username": "owner", "password": "rehearsal-owner-only-password"})
response, text = ask("POST", "/api/login", login, headers)
assert response.status == 200, (response.status, text)
cookies = [value for name, value in response.getheaders() if name.lower() == "set-cookie"]
member = next(value.split(";")[0] for value in cookies if value.startswith("sessionid="))
longest = 0
for name, kind in {
    "small messages": {},
    "large messages from visitors": {"size": 20_000_000},
    "large messages from one person": {"size": 1_500_000, "cookie": member},
}.items():
    waiting = [slow_sender("/api/my-schedule/open", **kind) for _ in range(SLOW)]
    for path in ("/api/public/posts", "/api/session", "/") * 4:
        started = time.monotonic()
        assert ask("GET", path, timeout=10)[0].status == 200, (name, path)
        longest = max(longest, time.monotonic() - started)
    for sender in waiting:
        sender.close()
    assert longest < 3, (name, longest)
print(f"Page rules, message sizes, forged addresses and {SLOW} slow senders held ({longest:.2f} s at most).")
