"""Access control for a single-owner deployment behind HTTPS."""

import secrets

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic

from threadline.config import Settings

basic = HTTPBasic(auto_error=False)


class BodyLimitMiddleware:
    def __init__(self, app, limit=65536):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.limit:
                response = JSONResponse({"detail": "Request body is too large"}, status_code=413)
                return await response(scope, receive, send)
            if not message.get("more_body", False):
                break
        consumed = False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


async def authenticate(request: Request, settings: Settings):
    if settings.environment != "production" or request.url.path == "/health":
        return None
    try:
        credentials = await basic(request)
    except HTTPException:
        credentials = None
    if credentials:
        user_ok = secrets.compare_digest(
            credentials.username.encode(), settings.auth_username.encode()
        )
        password_ok = secrets.compare_digest(
            credentials.password.encode(), settings.auth_password.encode()
        )
        if user_ok and password_ok:
            return None
    return JSONResponse(
        {"detail": "Sign in to access this workspace"},
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="Threadline", charset="UTF-8"'},
    )
