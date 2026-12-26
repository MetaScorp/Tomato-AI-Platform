from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from tomato import config, control, mcp

app = FastAPI(title="Tomato Control Plane")
for router in (control.router, mcp.router):
    app.include_router(router)
if config.EVAL_HOOKS:
    app.include_router(control.hooks)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).parent.parent / "tomato" / "static" / "index.html")
