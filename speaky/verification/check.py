"""Run native checks against independent service build contexts."""

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import tomllib

import boundaries
from boundaries.agent import model_violations
import generation
import postgres

SPEAKY = Path(__file__).resolve().parents[1]
GO_VERSION = next(
    line.split()[1] for line in (SPEAKY / "core/go.mod").read_text().splitlines()
    if line.startswith("go ")
)
REPOSITORIES = (
    "github.com/greenblat17/1billion-dollar-startup",
    "github.com/greenblat17/sber500xdisrupt-speaking-coach-application",
)
GO_LINT = [
    "go", "run",
    "github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0",
    "run", "--config", ".golangci.yml",
]
UV = ["uv", "run", "--no-sync"]
IGNORED = {".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".import_linter_cache"}


def environment():
    env = os.environ.copy()
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT",
                 "UV_WORKING_DIR", "UV_PROJECT", "GOFLAGS", "TG07_TEST_DATABASE_URL", "DATABASE_URL"):
        env.pop(name, None)
    env.update(GOWORK="off", GOENV="off", GOTOOLCHAIN=f"go{GO_VERSION}")
    return env


def run(root, command, *, expected=None, capture=False, check=True):
    print(f"[{root.name}] $ {shlex.join(command)}", flush=True)
    env = environment()
    collect = capture or expected is not None
    result = subprocess.run(
        command, cwd=root, env=env, text=True,
        stdout=subprocess.PIPE if collect else None,
        stderr=subprocess.STDOUT if collect else None,
    )
    if expected is not None:
        print(result.stdout, end="")
        if result.returncode == 0 or expected not in " ".join(result.stdout.split()):
            raise SystemExit(f"Expected nonzero exit with diagnostic {expected!r}, got {result.returncode}")
        print(f"PASS fixture: exit {result.returncode} with {expected!r}", flush=True)
    elif check and result.returncode:
        if collect:
            print(result.stdout, end="")
        raise SystemExit(result.returncode)
    return result


def copy_service(name, context):
    def ignore(directory, names):
        ignored = IGNORED | ({"dist"} if Path(directory) == SPEAKY / "agent" else set())
        for entry in set(names) - ignored:
            path = Path(directory) / entry
            if path.is_symlink():
                raise SystemExit(f"Use a self-contained build context. Replace symlink: {path}")
        return ignored & set(names)

    root = context / name
    shutil.copytree(SPEAKY / name, root, ignore=ignore)
    return root


def check_python_comments():
    errors = []
    for root, dirs, files in SPEAKY.walk():
        dirs[:] = [name for name in dirs if name not in IGNORED and name != "dist"]
        if root == SPEAKY / "mini-app" and "node_modules" in dirs:
            dirs.remove("node_modules")
        for name in sorted(files):
            if name.endswith((".py", ".pyi")):
                errors.extend(boundaries.python_comments(root / name))
    if errors:
        raise SystemExit("\n".join(errors))


def core_dependencies(root):
    module = json.loads(run(root, ["go", "mod", "edit", "-json"], capture=True).stdout)
    replacements = [item["New"] for item in module.get("Replace") or []]
    if any(not item.get("Version") for item in replacements):
        raise SystemExit("Core local Go replacement is forbidden. Use a versioned dependency within the Core boundary.")
    forbidden = tuple(
        f"{repo}/{component}" for repo in REPOSITORIES for component in ("legacy", "speaky/agent")
    )
    for dependency in (module.get("Require") or []) + replacements:
        path = dependency["Path"]
        if any(path == prefix or path.startswith(prefix + "/") for prefix in forbidden):
            raise SystemExit(f"Core dependency {path} violates the service boundary. Use the public service contract.")


def agent_dependencies(root):
    lock = tomllib.loads((root / "uv.lock").read_text())
    for package in lock["package"]:
        source = package["source"]
        if "registry" in source or source == {"editable": "."}:
            continue
        raise SystemExit(f"Agent dependency {package['name']} must use the package registry. Remove the external source.")


def core_checks(root):
    generation.verify(root, run)
    go_root = run(root, ["go", "env", "GOROOT"], capture=True).stdout.strip()
    unformatted = run(root, [f"{go_root}/bin/gofmt", "-l", "."], capture=True).stdout
    if unformatted:
        raise SystemExit(f"Run gofmt -w on these files in speaky/core:\n{unformatted}")
    run(root, ["go", "build", "-mod=readonly", "./..."])
    run(root, GO_LINT)
    postgres.test_core(root, environment())
    run(root, ["go", "run", "golang.org/x/tools/cmd/deadcode@v0.54.0", "./..."])


def prepare_agent(root):
    agent_dependencies(root)
    run(root, ["uv", "sync", "--locked", "--no-install-project"])
    run(root, ["uv", "sync", "--locked", "--no-build-isolation-package", "speaky-agent"])


def agent_checks(root):
    run(root, ["uv", "build", "--no-build-isolation", "--wheel"])
    run(root, UV + ["ruff", "format", "--check", "."])
    run(root, UV + ["ruff", "check", "."])
    run(root, UV + ["pyright"])
    run(root, UV + ["lint-imports", "--no-cache"])
    run(root, UV + ["pytest", "-q"])


def fixtures(context, agent):
    core = context / "go-fixtures"
    core.mkdir()
    shutil.copyfile(SPEAKY / "core/.golangci.yml", core / ".golangci.yml")
    (core / "go.mod").write_text(f"module {REPOSITORIES[0]}\n\ngo {GO_VERSION}\n")
    for package in ("legacy", "speaky/agent"):
        directory = core / package
        directory.mkdir(parents=True)
        (directory / "fixture.go").write_text("package fixture\n")

    go_fixture = core / "guardrail_fixture_test.go"
    go_fixture.write_text('package foundation\n\nimport "fmt"\n\nvar _ = fmt.Sprint\n')
    run(core, ["go", "build", "-mod=readonly", "./..."])
    run(core, GO_LINT)
    for package, diagnostic in (
        ("legacy", "Core cannot depend on Legacy"),
        ("speaky/agent", "Use the public Agent service contract"),
    ):
        go_fixture.write_text(
            'package foundation\n\n'
            f'import _ "{REPOSITORIES[0]}/{package}"\n'
        )
        run(core, GO_LINT, expected=diagnostic)
    go_fixture.write_text(
        'package foundation\n\nimport "regexp"\n\nvar _ = regexp.MustCompile("[")\n'
    )
    run(core, GO_LINT, expected="SA1000")

    py_fixture = agent / "src/speaky_agent/guardrail_fixture.py"
    py_fixture.write_text("value: int = 1\n")
    run(agent, UV + ["pyright"])
    run(agent, UV + ["lint-imports", "--no-cache"])
    for package in ("legacy", "app", "ai_service", "core", "speaky_core"):
        py_fixture.write_text(f"import {package} as {package}\n")
        run(agent, UV + ["lint-imports", "--no-cache"], expected=f"not allowed to import {package}")
        run(agent, UV + ["ruff", "check", "src"], expected="TID251")
    py_fixture.write_text('value: int = "wrong"\n')
    run(agent, UV + ["pyright"], expected="reportAssignmentType")
    py_fixture.unlink()


def audit(core, agent):
    core_dependencies(core)
    agent_dependencies(agent)
    go_result = run(core, ["go", "run", "golang.org/x/vuln/cmd/govulncheck@v1.11.0", "-test", "./..."], check=False)
    run(agent, ["uv", "export", "--locked", "--format", "requirements-txt",
                "--no-emit-project", "--output-file", "audit-requirements.txt"])
    run(agent, ["uv", "sync", "--locked", "--no-install-project"])
    python_result = run(
        agent, UV + ["pip-audit", "--disable-pip", "--require-hashes", "-r", "audit-requirements.txt"],
        check=False,
    )
    if go_result.returncode or python_result.returncode:
        raise SystemExit("Security audit reported findings or could not complete. Review both scanner results.")


def frontend_checks(context):
    root = context / "mini-app"
    shutil.copytree(
        SPEAKY / "mini-app", root,
        ignore=shutil.ignore_patterns("node_modules", "dist", "test-results", "playwright-report", ".env*"),
    )
    for source in ("core/api/openapi/voice-v1.yaml", "verification/voice/cases.json"):
        target = context / source
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SPEAKY / source, target)
    run(root, ["node", "--version"])
    run(root, ["pnpm", "--version"])
    run(root, ["pnpm", "install", "--frozen-lockfile"])
    run(root, ["pnpm", "exec", "playwright", "install", "chromium", "--only-shell"])
    run(root, ["pnpm", "verify"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("verify-frontend", "generate", "verify", "verify-boundaries", "verify-core", "verify-agent", "verify-fixtures", "audit"))
    target = parser.parse_args().target
    if target in {"verify", "verify-agent", "verify-boundaries", "verify-fixtures"}:
        check_python_comments()
        violations = list(model_violations(SPEAKY / "agent/src/speaky_agent"))
        if violations:
            raise SystemExit("\n".join(violations))
    with tempfile.TemporaryDirectory(prefix="speaky-check-") as directory:
        context = Path(directory)
        if target == "generate":
            generation.generate(SPEAKY / "core", run)
        if target == "audit":
            run(SPEAKY / "mini-app", ["pnpm", "audit"])
            audit(copy_service("core", context), copy_service("agent", context))
        if target in {"verify", "verify-core", "verify-boundaries", "verify-fixtures"}:
            core = copy_service("core", context)
            core_dependencies(core)
            binary = context / "check-imports"
            run(core, ["go", "build", "-o", str(binary), str(boundaries.HERE / "core.go")])
            run(SPEAKY, [str(binary), "--comments-only"])
            if target != "verify-fixtures":
                run(core, [str(binary), postgres.MODULE])
            if target in {"verify", "verify-fixtures"}:
                boundaries.core_fixtures(core, binary, run)
                run(SPEAKY, ["python", "-m", "unittest", "discover", "-s", "verification"])
            if target == "verify-boundaries":
                run(core, GO_LINT + ["--enable-only", "depguard"])
            if target in {"verify", "verify-core"}:
                core_checks(core)
        if target in {"verify", "verify-agent", "verify-fixtures", "verify-boundaries"}:
            agent = copy_service("agent", context)
            prepare_agent(agent)
            if target in {"verify", "verify-agent"}:
                agent_checks(agent)
                if target == "verify":
                    run(agent, UV + ["pytest", "-v", "tests/integration"])
            if target == "verify-boundaries":
                run(agent, UV + ["lint-imports", "--no-cache"])
                run(agent, UV + ["ruff", "check", "--select", "TID251", "."])
            if target in {"verify", "verify-fixtures"}:
                fixtures(context, agent)
            if target != "verify-boundaries":
                boundaries.agent_fixtures(agent, run, UV)
        if target in {"verify", "verify-frontend"}:
            frontend_checks(context)
        if target == "verify":
            run(SPEAKY, ["docker", "compose", "version"])
            run(SPEAKY, ["python", "-u", "infra/smoke.py"])
            contract = SPEAKY / "verification/text"
            run(contract, ["uv", "run", "--locked", "verify.py"])
            run(contract / "go", ["go", "test", "-mod=readonly", "-count=1", "-v", "./..."])
        print(f"PASS {target}")


if __name__ == "__main__":
    main()
