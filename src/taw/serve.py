"""`taw-api` / `taw serve`: open the runtime, then serve the task API and web page."""

from __future__ import annotations

from taw.adapters.config import ProviderConfigError
from taw.env import env
from taw.first_run import explain, missing_part
from taw.runtime import open_runtime

WEB_PACKAGES = ("fastapi", "starlette", "uvicorn")


def main() -> None:
    try:
        import uvicorn  # noqa: PLC0415  (the `web` extra; imported only when serving)

        from taw.api import LOOPBACK, ApiSettings, create_app  # noqa: PLC0415  (api imports this)
    except ModuleNotFoundError as error:
        if error.name not in WEB_PACKAGES:
            raise
        raise SystemExit(missing_part("web")) from None

    settings = ApiSettings.from_env()
    host = env("API_HOST", "127.0.0.1")
    try:
        runtime = open_runtime(stream=True)
    except ProviderConfigError as error:
        raise SystemExit(explain(error)) from None
    if host not in LOOPBACK and not (settings.token or runtime.enterprise):
        runtime.close()
        raise SystemExit("Refusing to listen beyond loopback without TAW_API_TOKEN")
    port = int(env("API_PORT", "8000"))
    uvicorn.run(create_app(runtime, settings), host=host, port=port)
