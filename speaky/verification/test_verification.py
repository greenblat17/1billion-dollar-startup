import json
from pathlib import Path
import tempfile
import unittest

import generation
import postgres


class Guardrails(unittest.TestCase):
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
        for folder in (generation.DATABASE, generation.API):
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
