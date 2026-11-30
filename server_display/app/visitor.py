"""Identifiant de visiteur : cookie `visitor_id` (UUID aleatoire, aucune donnee personnelle).

Une machine qui change d'IP (DHCP) garde son cookie et ne compte donc qu'une fois.
"""
from __future__ import annotations

import re
import uuid
from contextvars import ContextVar

from fastapi import Request
from fastapi.responses import Response

COOKIE = "visitor_id"
MAX_AGE = 365 * 24 * 3600
_VALID = re.compile(r"^[0-9a-f]{32}$")

# Lu par log_request_async, qui n'a pas acces a la requete.
current_visitor: ContextVar[str] = ContextVar("current_visitor", default="")


async def visitor_middleware(request: Request, call_next):
    raw = request.cookies.get(COOKIE, "")
    known = bool(_VALID.match(raw))
    current_visitor.set(raw if known else "")
    response: Response = await call_next(request)
    if not known:
        response.set_cookie(
            COOKIE, uuid.uuid4().hex, max_age=MAX_AGE, httponly=True, samesite="lax", path="/"
        )
    return response
