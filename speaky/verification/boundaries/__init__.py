"""One isolated forbidden edge per diagnostic. Never write fixtures to a checkout."""

from pathlib import Path
import tomllib

HERE = Path(__file__).parent
STUDENTS = "internal/students"
HANDLERS = STUDENTS + "/handlers"
REPOSITORY = STUDENTS + "/repository"
SERVICE = STUDENTS + "/service"
ENTITY = STUDENTS + "/entity"
DB = REPOSITORY + "/generated"
PLATFORM = "internal/platform/auth"


def core_fixtures(core, binary, run):
    module = (core / "go.mod").read_text().split()[1]
    fixture = core.parent / "imports"
    fixture.mkdir()

    def check(pkg, body, expected=None):
        path = fixture / pkg / "example.go"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"package example\n{body}\n")
        run(fixture, [str(binary), module, "--imports-only"], expected=expected)
        path.unlink()

    for pkg, allowed, forbidden, reason in [
        (
            SERVICE,
            ENTITY,
            ["net/http", "github.com/go-chi/chi/v5", HANDLERS, "internal/studentapi"],
            "TRANSPORT",
        ),
        (
            HANDLERS,
            ENTITY,
            [REPOSITORY, "database/sql", "github.com/jackc/pgx/v5"],
            "HANDLER-DB",
        ),
        ("internal/telegram", SERVICE, [DB], "PRIVATE"),
        (HANDLERS, ENTITY, [DB], "PRIVATE"),
        (SERVICE, ENTITY, [REPOSITORY, "database/sql", "internal/app/api"], "LAYER"),
        (ENTITY, "errors", [SERVICE, HANDLERS, REPOSITORY], "LAYER"),
        (REPOSITORY, DB, [SERVICE], "LAYER"),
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
    sql_fixtures(core, binary, module, run)
    method = "type API struct{}\nfunc (API) GetStudentContext() {}"
    check(HANDLERS, method)
    check("internal/app/api", method, "CORE-ADAPTER")
    check("cmd/api", "func routes() {}", "CORE-ENTRY")
    entry = fixture / "cmd/api/main.go"
    entry.write_text("package main\nfunc main() {}\n")
    run(fixture, [str(binary), module, "--imports-only"])
    test = entry.with_name("main_test.go")
    test.write_text("package main\n")
    run(fixture, [str(binary), module, "--imports-only"], expected="CORE-ENTRY")
    test.unlink()
    entry.write_text("package main\nfunc main() {}\nfunc routes() {}\n")
    run(fixture, [str(binary), module, "--imports-only"], expected="CORE-ENTRY")


def sql_fixtures(core, binary, module, run):
    # core is a disposable copy. Compile each variant before testing its diagnostic.
    folder = core / HANDLERS
    declarations = folder / "boundary_types.go"
    probe = folder / "boundary_probe.go"
    if declarations.exists() or probe.exists():
        raise SystemExit("Reserved boundary fixture path already exists")
    # Model a leaked database handle without exposing one in the production service.
    bridge = core / "internal/platform/fixturedb"
    bridge.mkdir()
    try:
        (bridge / "db.go").write_text('package fixturedb\nimport "database/sql"\ntype Store struct { DB *sql.DB }\n')
        declarations.write_text("""package handlers
const countSQL = "SELECT count(*) FROM core.students"
const Prompt = "Select a goal"
type uiClient struct{}
func (uiClient) Query(...string) {}
func label(ui uiClient) { ui.Query("goal"); ui.Query("goal", Prompt); ui.Query("SELECT 1") }
""")
        run(core, [str(binary), module])
        for statement in (
            'api.Store.DB.QueryRowContext(ctx, "/* count */ SELECT count(*) FROM core.students")',
            "api.Store.DB.ExecContext(ctx, statement)",
            'db.Query("SELECT 1")',
            'db.QueryRowContext(ctx, "/* count */ SELECT 1")',
            "db.Exec(`-- change\nUPDATE students SET active = true`)",
            'const query = "SELECT 1"; db.Query(query)',
            'query := "SELECT count(*) FROM core.students"; db.QueryRowContext(ctx, query).Scan(&n)',
            "db.QueryRowContext(ctx, countSQL).Scan(&n)",
            "execute := db.ExecContext; execute(ctx, statement)",
        ):
            probe.write_text("""package handlers
import "context"
import "MODULE/internal/platform/fixturedb"
type probeAPI struct { Store fixturedb.Store }
func (api probeAPI) probeSQL(ctx context.Context, statement string) {
    var n int
    db := api.Store.DB
    _, _ = db, n
    """.replace("MODULE", module) + statement + "\n}\n")
            run(core, ["go", "build", "./internal/students/handlers"])
            run(core, [str(binary), module], expected="CORE-HANDLER-SQL")
    finally:
        (bridge / "db.go").unlink(missing_ok=True)
        bridge.rmdir()
        probe.unlink(missing_ok=True)
        declarations.unlink(missing_ok=True)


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
