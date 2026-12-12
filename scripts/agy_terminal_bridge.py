"""Local-only AGY Terminal Bridge for the POC Lab Overview dashboard (127.0.0.1:8787)."""

from __future__ import annotations

import subprocess
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="AGY Local Terminal Bridge", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://enviorlab.app", "http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)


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
