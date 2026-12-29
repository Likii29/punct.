import logging

import asyncpg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("punct")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        self.status, self.code, self.message, self.headers = status, code, message, headers


def forbidden(message: str = "You don't have permission to do that.") -> ApiError:
    return ApiError(403, "forbidden", message)


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} was not found.")


def conflict(code: str, message: str) -> ApiError:
    return ApiError(409, code, message)


def body(code: str, message: str, fields: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, **({"fields": fields} if fields else {})}}


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        return JSONResponse(body(e.code, e.message), e.status, headers=e.headers)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException):
        return JSONResponse(body("http_error", str(e.detail)), e.status_code, headers=e.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError):
        fields = {
            ".".join(str(p) for p in err["loc"][1:]): err["msg"].removeprefix("Value error, ")
            for err in e.errors()
        }
        return JSONResponse(body("invalid", "Check the highlighted fields.", fields), 422)

    @app.exception_handler(asyncpg.InsufficientPrivilegeError)
    async def denied(request: Request, e: asyncpg.InsufficientPrivilegeError):
        # The database refused something the service layer allowed: worth knowing about.
        log.warning("database denied %s %s: %s", request.method, request.url.path, e)
        return JSONResponse(body("forbidden", "You don't have permission to do that."), 403)

    @app.exception_handler(asyncpg.ForeignKeyViolationError)
    async def bad_reference(_: Request, e: asyncpg.ForeignKeyViolationError):
        return JSONResponse(body("bad_reference", "That item is not in this workspace."), 422)
