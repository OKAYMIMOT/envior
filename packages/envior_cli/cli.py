"""Envior CLI — API-first interface for the Envior Control Plane."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

CLI_VERSION = "0.1.0"
DEFAULT_API_URL = "https://enviorlab.app"
CONFIG_DIR = Path.home() / ".envior"
CONFIG_PATH = CONFIG_DIR / "config.json"

EXIT_OK = 0
EXIT_HTTP_ERROR = 2
EXIT_CONN_ERROR = 3


def profile_config_path(profile: str | None = None) -> Path:
    """Return config file path for the default or named profile."""
    if not profile or profile == "default":
        return CONFIG_PATH
    return CONFIG_DIR / "profiles" / f"{profile}.json"


def load_config(config_path: Path = CONFIG_PATH) -> dict[str, str]:
    """Load CLI config from disk with environment variable overrides."""
    data: dict[str, str] = {}
    if config_path.is_file():
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = {str(k): str(v) for k, v in raw.items()}
    return {
        "url": os.environ.get("ENVIOR_API_URL", data.get("url", DEFAULT_API_URL)).rstrip("/"),
        "token": os.environ.get("ENVIOR_API_TOKEN", data.get("token", "")),
        "role": os.environ.get("ENVIOR_USER_ROLE", data.get("role", "platform_admin")),
    }


def save_config(url: str, token: str, role: str, config_path: Path = CONFIG_PATH) -> Path:
    """Persist CLI configuration to ~/.envior/config.json."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"url": url.rstrip("/"), "token": token, "role": role}
    config_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return config_path


def api_request(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    config: dict[str, str] | None = None,
) -> Any:
    """Send an authenticated JSON request to the Envior Control Plane API."""
    cfg = config or load_config()
    url = f"{cfg['url']}{path}"
    headers: dict[str, str] = {
        "Accept": "application/json",
        "X-User-Role": cfg.get("role", "platform_admin"),
    }
    if cfg.get("token"):
        headers["Authorization"] = f"Bearer {cfg['token']}"
    data: bytes | None = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {exc.code} from {method} {url}: {detail}", file=sys.stderr)
        raise SystemExit(EXIT_HTTP_ERROR) from exc
    except urllib.error.URLError as exc:
        print(f"Connection error for {url}: {exc.reason}", file=sys.stderr)
        raise SystemExit(EXIT_CONN_ERROR) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="envior", description="Envior Control Plane CLI")
    parser.add_argument("--version", action="version", version=f"envior {CLI_VERSION}")
    parser.add_argument("--profile", default="default", help="Configuration profile name")
    parser.add_argument("--quiet", action="store_true", help="Suppress stdout output")
    parser.add_argument("--json", action="store_true", help="Emit compact JSON output")
    sub = parser.add_subparsers(dest="command", required=False)

    sub.add_parser("ui", help="Launch interactive terminal UI menu")
    sub.add_parser("health", help="Check live Control Plane /health endpoint")

    auth_p = sub.add_parser("auth", help="Configure API URL and Bearer token")
    auth_sub = auth_p.add_subparsers(dest="auth_cmd", required=True)
    cfg_p = auth_sub.add_parser("configure", help="Save API URL and token to ~/.envior/config.json")
    cfg_p.add_argument("--url", default=DEFAULT_API_URL)
    cfg_p.add_argument("--token", default="")
    cfg_p.add_argument("--role", default="platform_admin")

    proj_p = sub.add_parser("projects", help="Manage projects")
    proj_sub = proj_p.add_subparsers(dest="proj_cmd", required=True)
    proj_sub.add_parser("list", help="List registered projects")
    proj_create = proj_sub.add_parser("create", help="Create a new project")
    proj_create.add_argument("slug")
    proj_create.add_argument("name")
    proj_create.add_argument("--team", default="platform")

    env_p = sub.add_parser("envs", help="Manage isolated environments")
    env_sub = env_p.add_subparsers(dest="env_cmd", required=True)
    env_sub.add_parser("list", help="List environments")
    env_create = env_sub.add_parser("create", help="Create an environment")
    env_create.add_argument("project_id")
    env_create.add_argument("name")
    env_prov = env_sub.add_parser("provision", help="Provision an environment to READY")
    env_prov.add_argument("environment_id")

    gate_p = sub.add_parser("gate", help="Run SecurityGate against a repository")
    gate_p.add_argument("repo_path")
    gate_p.add_argument("--target-url", default=None)

    bundle_p = sub.add_parser("bundle", help="Generate a compliance evidence bundle")
    bundle_p.add_argument("project_slug")

    twin_p = sub.add_parser("shadow-twin", help="Import docker-compose.yml into an ENVIOR manifest")
    twin_p.add_argument("project_name")
    twin_p.add_argument("compose_file")

    jobs_p = sub.add_parser("jobs", help="Inspect and manage async jobs")
    jobs_sub = jobs_p.add_subparsers(dest="jobs_cmd", required=True)
    jobs_sub.add_parser("list", help="List jobs")
    jobs_st = jobs_sub.add_parser("status", help="Get job status and logs")
    jobs_st.add_argument("job_id")
    jobs_can = jobs_sub.add_parser("cancel", help="Cancel a queued/running job")
    jobs_can.add_argument("job_id")

    repo_p = sub.add_parser("repo", help="Register and analyze repositories")
    repo_sub = repo_p.add_subparsers(dest="repo_cmd", required=True)
    repo_sub.add_parser("list", help="List registered repositories")
    repo_add = repo_sub.add_parser("add", help="Register a repository")
    repo_add.add_argument("name")
    repo_add.add_argument("local_path")
    repo_add.add_argument("--source-url", default="")
    repo_add.add_argument("--commit-sha", default="HEAD")
    repo_an = repo_sub.add_parser("analyze", help="Analyze a repository into Software DNA")
    repo_an.add_argument("repo_id")
    repo_ex = repo_sub.add_parser("extract", help="Extract capabilities from Software DNA")
    repo_ex.add_argument("repo_id")

    dna_p = sub.add_parser("dna", help="Inspect persisted Software DNA")
    dna_sub = dna_p.add_subparsers(dest="dna_cmd", required=True)
    dna_ins = dna_sub.add_parser("inspect", help="Inspect Software DNA for a repository")
    dna_ins.add_argument("repo_id")

    cap_p = sub.add_parser("capability", help="Search and inspect catalog capabilities")
    cap_sub = cap_p.add_subparsers(dest="cap_cmd", required=True)
    cap_s = cap_sub.add_parser("search", help="Search capabilities")
    cap_s.add_argument("--q", default="")
    cap_i = cap_sub.add_parser("inspect", help="Inspect a capability contract")
    cap_i.add_argument("cap_id")

    mem_p = sub.add_parser("memory", help="Search engineering memory")
    mem_sub = mem_p.add_subparsers(dest="mem_cmd", required=True)
    mem_s = mem_sub.add_parser("search", help="Search memory records")
    mem_s.add_argument("--q", default="")

    intake_p = sub.add_parser(
        "intake", help="Parse natural-language request into Requirements Spec"
    )
    intake_p.add_argument("project_name")
    intake_p.add_argument("prompt")

    plan_p = sub.add_parser("plan", help="Generate a reuse-first Composition Manifest")
    plan_p.add_argument("project_name")
    plan_p.add_argument("requirements")
    plan_p.add_argument("--language", default="python")

    evo_p = sub.add_parser("evolution", help="Generate a safe evolution plan for an existing repo")
    evo_p.add_argument("project_name")
    evo_p.add_argument("repo_path")

    from packages.envior_cli.discovery_cli import add_discovery_subparser

    add_discovery_subparser(sub)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg_path = profile_config_path(args.profile)
    if args.command == "auth" and args.auth_cmd == "configure":
        path = save_config(args.url, args.token, args.role, config_path=cfg_path)
        if not args.quiet:
            print(json.dumps({"saved": str(path), "url": args.url.rstrip("/")}, indent=2))
        return EXIT_OK

    cfg = load_config(config_path=cfg_path)
    if args.command in (None, "ui"):
        from packages.envior_cli.tui import run_tui

        return run_tui(config=cfg)
    if args.command == "discovery":
        from packages.envior_cli.discovery_cli import handle_discovery_command

        return handle_discovery_command(
            args,
            lambda method, path, body: api_request(method, path, body=body, config=cfg),
        )
    if args.command == "health":
        res = api_request("GET", "/health", config=cfg)
    elif args.command == "projects":
        if args.proj_cmd == "list":
            res = api_request("GET", "/api/v1/projects", config=cfg)
        else:
            res = api_request(
                "POST",
                "/api/v1/projects",
                {"slug": args.slug, "name": args.name, "owner_team": args.team},
                config=cfg,
            )
    elif args.command == "envs":
        if args.env_cmd == "list":
            res = api_request("GET", "/api/v1/environments", config=cfg)
        elif args.env_cmd == "create":
            res = api_request(
                "POST",
                "/api/v1/environments",
                {"project_id": args.project_id, "name": args.name},
                config=cfg,
            )
        else:
            res = api_request(
                "POST", f"/api/v1/environments/{args.environment_id}/provision-all", config=cfg
            )
    elif args.command == "gate":
        payload: dict[str, Any] = {"repo_path": args.repo_path}
        if args.target_url:
            payload["target_url"] = args.target_url
        res = api_request("POST", "/api/v1/security/gate", payload, config=cfg)
    elif args.command == "bundle":
        res = api_request(
            "POST", "/api/v1/reports/bundle", {"project_slug": args.project_slug}, config=cfg
        )
    elif args.command == "shadow-twin":
        compose_yaml = Path(args.compose_file).read_text(encoding="utf-8")
        res = api_request(
            "POST",
            "/api/v1/shadow-twin/import",
            {"project_name": args.project_name, "compose_yaml": compose_yaml},
            config=cfg,
        )
    elif args.command == "jobs":
        if args.jobs_cmd == "list":
            res = api_request("GET", "/api/v1/jobs", config=cfg)
        elif args.jobs_cmd == "status":
            res = api_request("GET", f"/api/v1/jobs/{args.job_id}", config=cfg)
        else:
            res = api_request("POST", f"/api/v1/jobs/{args.job_id}/cancel", config=cfg)
    elif args.command == "repo":
        if args.repo_cmd == "list":
            res = api_request("GET", "/api/v1/repositories", config=cfg)
        elif args.repo_cmd == "add":
            res = api_request(
                "POST",
                "/api/v1/repositories",
                {
                    "name": args.name,
                    "local_path": args.local_path,
                    "source_url": args.source_url,
                    "commit_sha": args.commit_sha,
                },
                config=cfg,
            )
        elif args.repo_cmd == "analyze":
            res = api_request("POST", f"/api/v1/repositories/{args.repo_id}/analyze", config=cfg)
        else:
            res = api_request(
                "POST", f"/api/v1/repositories/{args.repo_id}/extract-capabilities", config=cfg
            )
    elif args.command == "dna":
        res = api_request("GET", f"/api/v1/software-dna/{args.repo_id}", config=cfg)
    elif args.command == "capability":
        if args.cap_cmd == "search":
            res = api_request("GET", f"/api/v1/capabilities?q={args.q}", config=cfg)
        else:
            res = api_request("GET", f"/api/v1/capabilities/{args.cap_id}", config=cfg)
    elif args.command == "memory":
        res = api_request("GET", f"/api/v1/engineering-memory?q={args.q}", config=cfg)
    elif args.command == "intake":
        res = api_request(
            "POST",
            "/api/v1/compositions/intake",
            {"project_name": args.project_name, "prompt": args.prompt},
            config=cfg,
        )
    elif args.command == "plan":
        res = api_request(
            "POST",
            "/api/v1/compositions/plan",
            {
                "project_name": args.project_name,
                "requirements": args.requirements,
                "target_stack": {"language": args.language},
                "candidates": [],
            },
            config=cfg,
        )
    elif args.command == "evolution":
        res = api_request(
            "POST",
            "/api/v1/compositions/evolution/plan",
            {"project_name": args.project_name, "repo_path": args.repo_path},
            config=cfg,
        )
    else:
        return 1

    if not args.quiet:
        print(json.dumps(res) if args.json else json.dumps(res, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
