from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


FRONTEND_DIRECTORY = Path(__file__).resolve().parents[3] / "frontend"
DASHBOARD_FILE = FRONTEND_DIRECTORY / "index.html"


def register_dashboard(app: FastAPI) -> None:
    if not DASHBOARD_FILE.is_file():
        raise RuntimeError(f"NADS dashboard file is missing: {DASHBOARD_FILE}")

    app.mount(
        "/dashboard/assets",
        StaticFiles(directory=FRONTEND_DIRECTORY),
        name="dashboard-assets",
    )

    @app.get("/dashboard", include_in_schema=False)
    async def dashboard_home():
        return FileResponse(
            DASHBOARD_FILE,
            media_type="text/html",
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
                    "media-src 'self' blob:; "
                    "base-uri 'none'; frame-ancestors 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )
