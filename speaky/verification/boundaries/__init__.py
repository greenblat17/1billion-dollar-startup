"""One isolated forbidden edge per diagnostic. Never write fixtures to a checkout."""

from pathlib import Path
import tomllib

HERE = Path(__file__).parent
STUDENTS = "internal/students"
HANDLERS = STUDENTS + "/handlers"
DB = STUDENTS + "/internal/studentdb"
PLATFORM = "internal/platform/auth"


def core_fixtures(core, binary, run):
    module = (core / "go.mod").read_text().split()[1]
    fixture = core.parent / "imports"
    fixture.mkdir()

    def check(pkg, body, expected=None):
        path = fixture / pkg / "example.go"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"package example\n{body}\n")
        run(fixture, [str(binary), module], expected=expected)
        path.unlink()

    for pkg, allowed, forbidden, reason in [
        (
            STUDENTS,
            DB,
            ["net/http", "github.com/go-chi/chi/v5", HANDLERS, "internal/studentapi"],
            "TRANSPORT",
        ),
        (
            HANDLERS,
            STUDENTS,
            [DB, "database/sql", "github.com/jackc/pgx/v5"],
            "HANDLER-DB",
        ),
        ("internal/telegram", STUDENTS, [DB], "PRIVATE"),
        (PLATFORM, "net/http", [STUDENTS, HANDLERS, "internal/studentapi"], "PLATFORM"),
        (STUDENTS, "context", ["cmd/api"], "CMD"),
    ]:
        for dep in [allowed, *forbidden]:
            name = module + "/" + dep if dep.startswith(("internal/", "cmd/")) else dep
            check(
                pkg, f'import _ "{name}"', None if dep == allowed else "CORE-" + reason
            )

    bridge = fixture / PLATFORM / "bridge.go"
    bridge.write_text('package example\nimport _ "net/http"\n')
    check(STUDENTS, f'import _ "{module}/{PLATFORM}"', "CORE-TRANSPORT")
    bridge.unlink()
    check(HANDLERS, 'const Prompt = "Select a goal"')
    check(HANDLERS, 'func label() { ui.Query("goal") }')
    check(HANDLERS, 'func label() { ui.Query("goal", "Select a goal") }')
    check(
        HANDLERS,
        'const query = "SELECT 1"\nfunc example() { db.Query(query) }',
        "CORE-HANDLER-SQL",
    )
    for call in (
        'api.Store.DB.QueryRowContext(ctx, "/* count */ SELECT count(*) FROM core.students")',
        "api.Store.DB.ExecContext(ctx, statement)",
        'db.Query("SELECT 1")',
        'db.QueryRowContext(ctx, "/* count */ SELECT 1")',
        "db.Exec(`-- change\nUPDATE students SET active = true`)",
    ):
        check(HANDLERS, "func example() { " + call + " }", "CORE-HANDLER-SQL")
    method = "type API struct{}\nfunc (API) GetStudentContext() {}"
    check(HANDLERS, method)
    check("cmd/api", method, "CORE-ADAPTER")


def future_agent(agent, run, uv):
    print("TG-09 synthetic packages only", flush=True)
    source = agent / "src/speaky_agent"
    config = (HERE / "agent.toml").read_text()
    with (agent / "pyproject.toml").open("a") as project:
        project.write("\n" + config)

    for name in (
        "api",
        "runtimes",
        "runtimes/livekit",
        "infrastructure",
        "infrastructure/speaky_core",
        "infrastructure/persistence",
        "infrastructure/models",
    ):
        package = source / name
        package.mkdir()
        (package / "__init__.py").touch()
    runtime = source / "runtimes/text.py"
    api = source / "api/text.py"
    runtime.write_text("from typing import Protocol\n")
    api.write_text("from speaky_agent.runtimes import text\n")
    (source / "infrastructure/persistence/__init__.py").write_text(
        "from speaky_agent.runtimes import text\n"
    )
    command = uv + ["lint-imports", "--no-cache"]
    run(agent, command)
    for path, contract in zip(
        (runtime, api),
        tomllib.loads(config)["tool"]["importlinter"]["contracts"],
        strict=True,
    ):
        allowed = path.read_text()
        for dep in contract["forbidden_modules"]:
            path.write_text(f"import {dep}\n")
            run(
                agent,
                command,
                expected=f"{contract['source_modules'][0]} is not allowed to import {dep}",
            )
        path.write_text(allowed)
