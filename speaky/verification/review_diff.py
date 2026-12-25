"""List changes between two commit IDs for independent review."""

import argparse
import json
import re
import subprocess

GUARD_DIRS = {
    ".agents",
    ".claude",
    ".codex",
    ".cursor",
    ".windsurf",
    "verification",
}
GUARD_FILES = {
    ".coveragerc",
    ".editorconfig",
    ".flake8",
    ".gitattributes",
    ".gitmodules",
    ".importlinter",
    ".npmrc",
    ".pre-commit-config.yaml",
    ".pre-commit-config.yml",
    ".pylintrc",
    ".python-version",
    ".ruff.toml",
    ".tool-versions",
    "agents.md",
    "claude.md",
    "codeowners",
    "conftest.py",
    "copilot-instructions.md",
    "engineering-quality.md",
    "gemini.md",
    "gnumakefile",
    "go.mod",
    "go.sum",
    "go.work",
    "go.work.sum",
    "gradle.properties",
    "gradlew",
    "gradlew.bat",
    "independent-review.md",
    "libs.versions.toml",
    "makefile",
    "manifest.in",
    "package.json",
    "pipfile",
    "pnpm-workspace.yaml",
    "pom.xml",
    "pyproject.toml",
    "pyrightconfig.json",
    "setup.cfg",
    "setup.py",
    "tox.ini",
    "verification-evidence.md",
}
GUARD_CONFIG = re.compile(
    r"(?:"
    r".*(?:\.lock(?:b)?|[-_.]lock\.[^/]+|\.mk)"
    r"|(?:build|settings)\.gradle(?:\.kts)?|gradle-wrapper\..+"
    r"|(?:dockerfile|containerfile)(?:\..+)?"
    r"|(?:compose|docker-compose)(?:\..+)?\.ya?ml"
    r"|requirements(?:[-_.].+)?\.txt"
    r"|tsconfig(?:\..+)?\.json"
    r"|\.?(?:babel|eslint|prettier|stylelint|golangci|detekt|ruff|mypy|pyright|"
    r"pytest|jest|vitest|playwright|cypress|knip)(?:rc)?(?:\..+)?"
    r"|\.?(?:.+\.)?(?:lint|test)[-_.]config\..+"
    r")",
    re.DOTALL,
)
TEST_DIRS = {
    "__fixtures__",
    "__snapshots__",
    "__tests__",
    "androidinstrumentedtest",
    "androidtest",
    "androidunittest",
    "baseline",
    "baselines",
    "commontest",
    "desktoptest",
    "e2e",
    "fixture",
    "fixtures",
    "golden",
    "goldens",
    "iostest",
    "jstest",
    "jvmtest",
    "nativetest",
    "snapshot",
    "snapshots",
    "spec",
    "specs",
    "test",
    "testdata",
    "testfixtures",
    "tests",
    "wasmjstest",
}
TEST_FILE = re.compile(
    r"(?:test_.+|.+_test|.+\.(?:test|spec))\..+|.+\.(?:golden|snap)",
    re.DOTALL,
)
CAMEL_TEST_FILE = re.compile(r".+(?:Test|Tests|Spec)\.[^.]+", re.DOTALL)


def git(*args: str) -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", "--no-lazy-fetch", *args],
        capture_output=True,
        check=True,
    ).stdout


def commit_id(value: str, width: int) -> str:
    if not re.fullmatch(rf"[0-9a-fA-F]{{{width}}}", value):
        raise ValueError(f"expected a full {width}-digit hex commit ID, got {value!r}")
    if git("cat-file", "-t", value) != b"commit\n":
        raise ValueError(f"object {value} is not a commit")
    return value.lower()


def parse_name_status(data: bytes) -> list[tuple[str, tuple[str, ...]]]:
    if not data:
        return []
    fields = data.split(b"\0")
    if fields.pop() != b"":
        raise ValueError("unterminated Git name-status output")

    changes = []
    offset = 0
    while offset < len(fields):
        status = fields[offset].decode("ascii")
        if not re.fullmatch(r"[ADTUXB]|M[0-9]{0,3}|[CR][0-9]{1,3}", status):
            raise ValueError(f"unexpected Git diff status {status!r}")
        path_count = 2 if status[0] in "CR" else 1
        end = offset + 1 + path_count
        paths = fields[offset + 1 : end]
        if len(paths) != path_count or not all(paths):
            raise ValueError(f"missing Git diff path for status {status!r}")
        decoded_paths = tuple(path.decode("utf-8", "surrogateescape") for path in paths)
        changes.append((status, decoded_paths))
        offset = end
    return changes


def needs_review(status: str, path: str) -> bool:
    *directories, name = path.lower().split("/")
    if (
        name in GUARD_FILES
        or GUARD_DIRS.intersection(directories)
        or GUARD_CONFIG.fullmatch(name)
        or any(
            parent == ".github" and child in {"actions", "instructions", "workflows"}
            for parent, child in zip(directories, directories[1:])
        )
    ):
        return True
    return status != "A" and bool(
        TEST_DIRS.intersection(directories)
        or TEST_FILE.fullmatch(name)
        or CAMEL_TEST_FILE.fullmatch(path.rsplit("/", 1)[-1])
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="full base commit ID")
    parser.add_argument("head", help="full head commit ID")
    args = parser.parse_args()

    try:
        object_format = git("rev-parse", "--show-object-format").strip()
        width = {b"sha1": 40, b"sha256": 64}.get(object_format)
        if width is None:
            raise ValueError(f"unsupported Git object format {object_format!r}")
        base = commit_id(args.base, width)
        head = commit_id(args.head, width)
        changes = parse_name_status(
            git(
                "diff-tree",
                "-r",
                "--no-commit-id",
                "--name-status",
                "-z",
                "--no-ext-diff",
                "--no-textconv",
                "--no-relative",
                "--ignore-submodules=none",
                "--find-renames",
                base,
                head,
                "--",
            )
        )
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", "backslashreplace").strip()
        parser.error(f"Git failed with exit {error.returncode}: {detail!r}")
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(f"Base {base}\nHead {head}")
    for status, paths in changes:
        row = [status, *(json.dumps(path) for path in paths)]
        if any(needs_review(status, path) for path in paths):
            row.append("REVIEW REQUIRED")
        print("\t".join(row))


if __name__ == "__main__":
    main()
