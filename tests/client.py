"""Exercise the real WSGI entry point with disposable test accounts."""
from io import BytesIO
import json
import secrets

import app


def call(method, path, *, cookie="", data=None, extra=None):
    payload = json.dumps(data).encode() if data is not None else b""
    route, _, query = path.partition("?")
    env = {
        "REQUEST_METHOD": method, "PATH_INFO": route, "QUERY_STRING": query,
        "HTTP_COOKIE": cookie, "CONTENT_TYPE": "application/json",
        "CONTENT_LENGTH": str(len(payload)), "wsgi.input": BytesIO(payload),
        "wsgi.url_scheme": "http", "HTTP_HOST": "127.0.0.1:8000",
        "HTTP_X_REQUESTED_WITH": "SecurePayment", "REMOTE_ADDR": "127.0.0.1",
    }
    env.update(extra or {})
    response = []
    raw = b"".join(app.app(env, lambda status, headers: response.append((status, dict(headers)))))
    status, headers = response[0]
    result = json.loads(raw) if headers["Content-Type"].startswith("application/json") else raw
    return int(status.split()[0]), headers, result


def new_session(name, role="customer"):
    password = secrets.token_urlsafe(24)
    app.add_user(name, password, role)
    code, headers, result = call("POST", "/session", data={"name": name, "password": password})
    if code != 200 or result != {"name": name, "role": role}:
        raise AssertionError((code, result))
    return headers["Set-Cookie"].split(";", 1)[0]
