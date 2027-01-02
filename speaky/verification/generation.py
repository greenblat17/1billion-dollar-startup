"""Build Core outputs in isolation for both generation and verification."""

import shutil
import tempfile
from pathlib import Path

SQLC = "v1.20.0"
OAPI = "github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen@v2.9.0"
STUDENTS = Path("internal/students/repository")
TELEGRAM = Path("internal/telegram/repository")
REPOSITORIES = (STUDENTS, TELEGRAM, Path("internal/lessons/repository"))
API = Path("internal/studentapi")
VOICE = Path("internal/lessons/handlers/voiceapi")
OUTPUTS = (*(repo / "generated" for repo in REPOSITORIES), API, VOICE)


def snapshot(core):
    return {
        path.relative_to(core): path.read_bytes()
        for folder in OUTPUTS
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
        raise SystemExit("Run make generate and check for extra files: " + ", ".join(map(str, drift)))


def build_outputs(core, run):
    if (
        not shutil.which("sqlc")
        or run(core, ["sqlc", "version"], capture=True).stdout.strip() != SQLC
    ):
        raise SystemExit(f"Install sqlc {SQLC} (see README.md)")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory) / "core"
        shutil.copytree(core, work)
        for folder in OUTPUTS:
            if (work / folder).exists():
                shutil.rmtree(work / folder)
            (work / folder).mkdir(parents=True)
        for repository in REPOSITORIES:
            run(work / repository, ["sqlc", "generate"])
        run(
            work,
            [
                "go",
                "run",
                OAPI,
                "-generate",
                "types,chi-server",
                "-include-operation-ids",
                "getStudentContext,updateGoal,getOperationResult,updateExecution,"
                "getStudentProfile,updateStudentProfile,getProfileOperationResult,"
                "scheduleTrial,getCurrentTrial,getTrialOperationResult",
                "-package",
                "studentapi",
                "-o",
                str(API / "context.gen.go"),
                "api/openapi/text-v1.yaml",
            ],
        )
        run(
            work,
            [
                "go", "run", OAPI, "-generate", "types,chi-server",
                "-include-operation-ids", "getLesson,joinLesson,clientReady,endLesson",
                "-package", "voiceapi", "-o", str(VOICE / "voice.gen.go"),
                "api/openapi/voice-v1.yaml",
            ],
        )
        private = VOICE / "internalapi"
        (work / private).mkdir()
        run(
            work,
            [
                "go", "run", OAPI, "-generate", "types,chi-server",
                "-include-operation-ids", "agentReady,lessonStarted,lessonResults",
                "-package", "internalapi", "-o", str(private / "voice.gen.go"),
                "api/openapi/voice-v1.yaml",
            ],
        )
        return snapshot(work)


def verify(core, run):
    compare(build_outputs(core, run), snapshot(core))


def generate(core, run):
    outputs = build_outputs(core, run)
    current = snapshot(core)
    extra = sorted(current.keys() - outputs.keys())
    if extra:
        raise SystemExit("Unexpected files in generated directories: " + ", ".join(map(str, extra)))
    for path, data in outputs.items():
        if current.get(path) != data:
            target = core / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
