"""Regenerate in a disposable Core copy, comparing both names and bytes."""

import shutil
import tempfile
from pathlib import Path

SQLC = "v1.20.0"
OAPI = "github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen@v2.9.0"
STUDENTS = Path("internal/students")
DATABASE = STUDENTS / "internal/studentdb"
API = Path("internal/studentapi")


def snapshot(core):
    return {
        path.relative_to(core): path.read_bytes()
        for folder in (DATABASE, API)
        for path in (core / folder).rglob("*")
        if path.is_file()
    }


def compare(expected, actual):
    drift = sorted(
        path
        for path in expected.keys() | actual.keys()
        if expected.get(path) != actual.get(path)
    )
    if drift:
        raise SystemExit("Regenerate Core outputs: " + ", ".join(map(str, drift)))


def verify(core, run):
    if (
        not shutil.which("sqlc")
        or run(core, ["sqlc", "version"], capture=True).stdout.strip() != SQLC
    ):
        raise SystemExit(f"Install sqlc {SQLC} (see README.md)")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory) / "core"
        shutil.copytree(core, work)
        for folder in (DATABASE, API):
            if (work / folder).exists():
                shutil.rmtree(work / folder)
            (work / folder).mkdir(parents=True)
        run(work / STUDENTS, ["sqlc", "generate"])
        run(
            work,
            [
                "go",
                "run",
                OAPI,
                "-generate",
                "types,chi-server",
                "-include-operation-ids",
                "getStudentContext",
                "-package",
                "studentapi",
                "-o",
                str(API / "context.gen.go"),
                "openapi/text-v1.yaml",
            ],
        )
        compare(snapshot(work), snapshot(core))
