"""Local-only AGY Terminal Bridge for the POC Lab Overview dashboard (127.0.0.1:8787)."""

from __future__ import annotations

import subprocess
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="AGY Local Terminal Bridge", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_pna_header(request: Request, call_next):  # type: ignore[no-untyped-def]
    if request.method == "OPTIONS":
        resp = Response(status_code=204)
    else:
        resp = await call_next(request)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "*"
    resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


class ExecRequest(BaseModel):
    command: str
    cwd: str = r"C:\Users\miles\ENVIOR"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/exec")
def exec_command(body: ExecRequest) -> dict[str, object]:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", body.command],
        cwd=body.cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return {
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8787)
