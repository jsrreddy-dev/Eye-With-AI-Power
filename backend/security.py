"""Keeps the local API local.

The backend can write files, drive Unity/Blender and (if enabled) run code, so it must
not be reachable from other websites open in the user's browser:
- Host must be a loopback name, which blocks DNS-rebinding attacks.
- If a browser sends an Origin, it must be a loopback origin too (any port, so the
  Vite dev server on :5173 works). Cross-site HTTP requests and WebSockets are refused.
"""
from urllib.parse import urlsplit

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _hostname(value: str) -> str:
    if value.startswith("["):  # [::1]:8000
        return value.split("]")[0] + "]"
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def is_loopback_origin(origin: str) -> bool:
    try:
        return (urlsplit(origin).hostname or "") in LOOPBACK_HOSTS
    except ValueError:
        return False


class LocalOnlyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host_ok = _hostname(headers.get("host", "")).lower() in LOOPBACK_HOSTS
        origin = headers.get("origin")
        # "null" (sandboxed iframes, file:// pages) has no hostname, so it is refused too.
        origin_ok = origin is None or is_loopback_origin(origin)

        if host_ok and origin_ok:
            return await self.app(scope, receive, send)

        if scope["type"] == "websocket":
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 4403})
            return
        body = b'{"detail":"Forbidden: Eye With AI Power only accepts requests from this computer."}'
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
