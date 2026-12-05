import functools

from fastapi import HTTPException

from helpers.logger import log_exceptions


def route_error_handler(detail: str):

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            try:
                return await func(*args, **kwargs)
            except HTTPException:
                raise
            except Exception as e:
                log_exceptions(e)
                raise HTTPException(status_code=500, detail=detail)

        return wrapper

    return decorator
