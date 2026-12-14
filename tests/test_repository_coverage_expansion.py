"""Regression tests for PR 11.2 — Repository coverage expansion."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.language_adapters import LanguageAdapterRegistry


def test_go_adapter_extracts_imports_types_functions_and_routes(tmp_path: Path) -> None:
    go_file = tmp_path / "server.go"
    go_file.write_text(
        """package main

import (
    "net/http"
    "github.com/gin-gonic/gin"
)

type User struct {
    ID string
}

type Store interface {
    Get(id string) User
}

func healthCheck(c *gin.Context) {}

func registerRoutes(r *gin.Engine) {
    r.GET("/health", healthCheck)
    r.POST("/users", healthCheck)
}
""",
        encoding="utf-8",
    )

    registry = LanguageAdapterRegistry()
    res = registry.analyze_file(go_file, "server.go")

    assert res.language == "Go"
    assert res.coverage_status == "partial"
    assert "net/http" in res.imports
    assert "github.com/gin-gonic/gin" in res.imports
    assert [m["name"] for m in res.models] == ["User", "Store"]
    assert [s["name"] for s in res.symbols] == ["healthCheck", "registerRoutes"]
    assert [(r["method"], r["path"]) for r in res.routes] == [
        ("GET", "/health"),
        ("POST", "/users"),
    ]


def test_rust_adapter_extracts_uses_types_and_functions(tmp_path: Path) -> None:
    rs_file = tmp_path / "lib.rs"
    rs_file.write_text(
        """use std::collections::HashMap;
pub use crate::models::Item;

pub struct Config {
    pub port: u16,
}

enum Status {
    Ready,
}

pub async fn start_server() {}
""",
        encoding="utf-8",
    )

    registry = LanguageAdapterRegistry()
    res = registry.analyze_file(rs_file, "lib.rs")

    assert res.language == "Rust"
    assert res.coverage_status == "partial"
    assert "std::collections::HashMap" in res.imports
    assert "crate::models::Item" in res.imports
    assert [m["name"] for m in res.models] == ["Config", "Status"]
    assert [s["name"] for s in res.symbols] == ["start_server"]


def test_yaml_and_dockerfile_adapters_extract_metadata(tmp_path: Path) -> None:
    yml_file = tmp_path / "compose.yml"
    yml_file.write_text(
        "services:\n  api:\n    image: python:3.12\nvolumes:\n  data:\n", encoding="utf-8"
    )

    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM python:3.12-slim\nEXPOSE 8000\n", encoding="utf-8")

    registry = LanguageAdapterRegistry()
    yml_res = registry.analyze_file(yml_file, "compose.yml")
    docker_res = registry.analyze_file(dockerfile, "Dockerfile")

    assert yml_res.language == "YAML"
    assert [s["name"] for s in yml_res.symbols] == ["services", "volumes"]

    assert docker_res.language == "Dockerfile"
    assert docker_res.imports == ("python:3.12-slim",)
    assert docker_res.symbols[0]["name"] == "8000"


def test_unsupported_extensions_are_reported_honestly(tmp_path: Path) -> None:
    rb_file = tmp_path / "app.rb"
    rb_file.write_text("puts 'hello'\n", encoding="utf-8")

    registry = LanguageAdapterRegistry()
    res = registry.analyze_file(rb_file, "app.rb")

    assert res.language == "Unknown"
    assert res.parser_version == "none"
    assert res.coverage_status == "unsupported"
    assert res.unsupported_syntax == ("No language adapter registered for '.rb'",)
