import json
from pathlib import Path
import tempfile
import unittest

import boundaries
from boundaries.agent import model_violations
import generation
import postgres


class Guardrails(unittest.TestCase):
    def test_dataclass_placement(self):
        allowed = (
            "domain/profile.py",
            "dto/context.py",
            "api/dto/text.py",
            "infrastructure/clients/core/dto.py",
            "services/scope.py",
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            for module in allowed:
                path = source / module
                path.parent.mkdir(parents=True, exist_ok=True)
                name = "Scope" if module == "services/scope.py" else "Data"
                path.write_text(
                    f"from dataclasses import dataclass\n@dataclass\nclass {name}: pass\n"
                )
            self.assertEqual(list(model_violations(source)), [])
            for module, declaration in [
                (
                    "services/scope.py",
                    "from dataclasses import dataclass\n@dataclass(frozen=True)\nclass Data: pass",
                ),
                (
                    "services/other.py",
                    "import dataclasses as dc\n@dc.dataclass\nclass Scope: pass",
                ),
                (
                    "api/handler.py",
                    "from dataclasses import dataclass as dc\n@dc()\nclass Input: pass",
                ),
                (
                    "services/scope.py",
                    "from dataclasses import dataclass\ndef f():\n    @dataclass\n    class Scope: pass",
                ),
            ]:
                with self.subTest(module=module, declaration=declaration):
                    path = source / module
                    path.write_text(declaration)
                    errors = list(model_violations(source))
                    self.assertEqual(len(errors), 1)
                    self.assertIn(module, errors[0])
                    self.assertIn("AGENT-DATACLASS", errors[0])
                    path.unlink()

    def test_agent_model_placement(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            allowed = {
                "api/dto/text.py": "from pydantic import BaseModel as Base\nclass Envelope(Base): pass",
                "runtimes/livekit/dto/__init__.py": "import pydantic as p\nclass Structured(p.BaseModel): pass",
                "runtimes/livekit/dto/onboarding.py": "from . import Structured as Parent\nclass Facts(Parent): pass",
                "dto/__init__.py": "from .shared import Data as Shared",
                "dto/shared.py": "from ..api.dto.text import Envelope\nAlias = Envelope\nclass Data(Alias): pass",
                "domain/profile.py": "from typing import TypedDict\nclass Updates(TypedDict, total=False): pass",
                "infrastructure/clients/core/dto.py": "from typing import NamedTuple\nRow = NamedTuple('Row', [])",
                "config.py": "from pydantic_settings import BaseSettings as Base\nclass Settings(Base): pass\nclass TextSettings(Base): pass",
                "services/local.py": "from typing import Protocol\nclass Store(Protocol): pass\nclass BaseModel: pass\nclass Local(BaseModel): pass\nclass Another: pass",
                "services/consumer.py": "from ..dto import Shared\nfrom ..infrastructure.clients.core.dto import Row\ndef execute(): return Shared(), Row()",
            }
            for module, content in allowed.items():
                path = source / module
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            self.assertEqual(list(model_violations(source)), [])
            for declaration in (
                "import pydantic\nclass Bad(pydantic.BaseModel): pass",
                "from typing import TypeAlias\nfrom ..dto.shared import Data\nAlias: TypeAlias = Data\nclass Bad(Alias): pass",
                "from ..infrastructure.clients.core.dto import Row\nclass Bad(Row): pass",
                "import dataclasses as dc\nclass Bad: pass\nBad = dc.dataclass(Bad)",
                "from pydantic.dataclasses import dataclass as wrap\n@wrap(frozen=True)\nclass Bad: pass",
                "from pydantic.main import BaseModel as Model\nclass Bad(Model): pass",
                "from pydantic_settings import BaseSettings\nclass Bad(BaseSettings): pass",
                "from ..dto import Shared as Base\nclass Bad(Base): pass",
                "from speaky_agent.runtimes.livekit.dto import onboarding as schema\nclass Bad(schema.Facts): pass",
                "import speaky_agent.dto.shared as data\nBase = data.Data\nclass Bad(Base[int]): pass",
                "from ..domain.profile import Updates\nclass Bad(Updates): pass",
                "from typing_extensions import TypedDict as TD\nclass Bad(TD): pass",
                "import typing as t\nclass Bad(t.NamedTuple): pass",
                "def f():\n    from typing import NamedTuple as Pair\n    class Bad(Pair): pass",
                "from typing import TypedDict as TD\nBad = TD('Bad', {'id': int})",
                "import typing_extensions as t\nBad = t.NamedTuple('Bad', [])",
                "from collections import namedtuple as pair\nBad = pair('Bad', 'x y')",
                "from dataclasses import make_dataclass\nBad = make_dataclass('Bad', [])",
                "from pydantic import create_model as make\nBad = make('Bad')",
                "from typing import TypedDict\ndef build(): return TypedDict('Bad', {})",
            ):
                with self.subTest(declaration=declaration):
                    path = source / "services/invalid.py"
                    path.write_text(declaration)
                    errors = list(model_violations(source))
                    self.assertEqual(len(errors), 1)
                    self.assertIn("services/invalid.py:", errors[0])
                    self.assertIn("Bad", errors[0])
                    path.unlink()

    def test_agent_exceptions_are_specific(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            for module, content in {
                "config.py": "from pydantic_settings import BaseSettings\nclass Other(BaseSettings): pass\ndef f():\n    class Settings(BaseSettings): pass",
                "services/scope.py": "from pydantic import BaseModel\nclass Scope(BaseModel): pass",
                "services/adapter.py": "from pydantic_settings import BaseSettings\nclass Settings(BaseSettings): pass",
                "runtimes/livekit/tools.py": "from typing import NamedTuple\nclass Row(NamedTuple): pass",
                "services/dto/fake.py": "from typing import TypedDict\nclass Item(TypedDict): pass",
            }.items():
                path = source / module
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            self.assertEqual(len(list(model_violations(source))), 6)

    def test_python_comments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "example_test.py"
            path.write_text('"""# documentation"""\ntext = "# prompt"\n')
            self.assertEqual(list(boundaries.python_comments(path)), [])
            path.write_text("# note\nn = 1  # noqa\n# /// script\n")
            self.assertEqual(
                list(boundaries.python_comments(path)),
                [
                    f"{path}:{line}:{column} PY-COMMENT: remove the comment"
                    for line, column in [(1, 1), (2, 8), (3, 1)]
                ],
            )

    def test_require_execution(self):
        def event(key, action):
            return json.dumps({"Package": key[0], "Test": key[1], "Action": action})

        required = sorted(postgres.REQUIRED)
        events = [event(key, action) for key in required for action in ("run", "pass")]
        postgres.evidence("\n".join(events))
        for case, invalid in {
            "missing": events[2:],
            "incomplete": events[:-1],
            "skip": events[:-1] + [event(required[-1], "skip")],
            "subtest": events
            + [event((required[0][0], required[0][1] + "/case"), "skip")],
        }.items():
            with self.subTest(case=case), self.assertRaisesRegex(SystemExit, "TG-07"):
                postgres.evidence("\n".join(invalid))

    def test_drift(self):
        for folder in generation.OUTPUTS:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / folder / "output.go"
                path.parent.mkdir(parents=True)
                path.write_bytes(b"original")
                clean = generation.snapshot(root)
                generation.compare(clean, generation.snapshot(root))
                for operation in ("change", "delete", "extra"):
                    path.write_bytes(b"original")
                    target = path
                    if operation == "change":
                        path.write_bytes(b"changed")
                    elif operation == "delete":
                        path.unlink()
                    else:
                        target = path.with_name("extra.go")
                        target.touch()
                    with (
                        self.subTest(folder=folder, operation=operation),
                        self.assertRaises(SystemExit) as failure,
                    ):
                        generation.compare(clean, generation.snapshot(root))
                    self.assertIn(str(target.relative_to(root)), str(failure.exception))
