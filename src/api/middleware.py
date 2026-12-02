import json

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from src.api.app import app


@app.middleware("http")
async def response_interceptor(request: Request, call_next):
    # Process the request
    response = await call_next(request)

    # Skip wrapping for documentation, OpenAPI schema, or non-JSON responses
    excluded_paths = ["/docs", "/redoc", "/openapi.json"]
    content_type = response.headers.get("content-type", "")

    if request.url.path in excluded_paths or "application/json" not in content_type:
        return response

    # Read the original response body stream
    response_body = b""
    async for chunk in response.body_iterator:
        response_body += chunk

    # Parse and wrap the payload
    try:
        raw_data = json.loads(response_body.decode("utf-8"))
    except json.JSONDecodeError:
        return Response(
            content=response_body,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
        )

    is_success = 200 <= response.status_code < 300
    wrapped_content = {}
    if is_success:
        wrapped_content = {
            "success": is_success,
            "status_code": response.status_code,
            "data": raw_data if is_success else None,
            "error": None if is_success else raw_data,
        }

    else:
        wrapped_content = {
            "success": False,
            "status_code": response.status_code,
            "data": None,
            "error": raw_data,
        }

    # Remove original Content-Length header so FastAPI recalculates it
    headers = dict(response.headers)
    headers.pop("content-length", None)

    return JSONResponse(
        content=wrapped_content,
        status_code=response.status_code,
        headers=headers,
    )
