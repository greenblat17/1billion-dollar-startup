import ast
from importlib.util import resolve_name
from pathlib import Path

INFRASTRUCTURE = {
    "api/dependencies.py": "TextDependencies",
    "services/scope.py": "Scope",
    "infrastructure/clients/openrouter/client.py": "OpenRouter",
    "infrastructure/persistence/database.py": "Database",
    "infrastructure/persistence/delivery.py": "PostgresDeliveries",
    "infrastructure/persistence/history.py": "PostgresHistoryRepository",
    "infrastructure/persistence/onboarding.py": "PostgresOnboarding",
    "infrastructure/persistence/turn.py": "PostgresTurnRepository",
}


SETTINGS = {
    "pydantic_settings.BaseSettings",
    "pydantic_settings.main.BaseSettings",
    "pydantic.BaseSettings",
}
TYPING = {
    f"{module}.{name}"
    for module in ("typing", "typing_extensions")
    for name in ("TypedDict", "NamedTuple")
}
MODELS = (
    TYPING
    | SETTINGS
    | {
        "pydantic.BaseModel",
        "pydantic.main.BaseModel",
        "pydantic.v1.BaseModel",
        "pydantic.RootModel",
    }
)
FACTORIES = TYPING | {
    "collections.namedtuple",
    "dataclasses.make_dataclass",
    "pydantic.create_model",
    "pydantic.main.create_model",
}


def model_path(path: Path) -> bool:
    return (
        path.parts[0] in {"domain", "dto"}
        or path.parts[:2] == ("api", "dto")
        or path.parts[:3] == ("runtimes", "livekit", "dto")
        or (len(path.parts) == 4 and path.match("infrastructure/clients/*/dto.py"))
    )


class Declarations(ast.NodeVisitor):
    def __init__(self, path: Path, tree: ast.Module):
        self.path = path
        parts = ("speaky_agent", *path.with_suffix("").parts)
        self.package = ".".join(parts[:-1])
        self.module = self.package if path.name == "__init__.py" else ".".join(parts)
        self.top_level = set(tree.body)
        self.names = {}
        self.aliases = {}
        self.classes = {}
        self.calls = {}
        self.targets = {}
        self.visit(tree)

    def reference(self, node):
        if isinstance(node, ast.Name):
            return self.names.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{self.reference(node.value)}.{node.attr}"
        if isinstance(node, ast.Subscript):
            return self.reference(node.value)
        return ""

    def bind(self, node, name, reference):
        self.names[name] = reference
        if node in self.top_level:
            self.aliases[f"{self.module}.{name}"] = reference

    def visit_Import(self, node):
        for alias in node.names:
            name = alias.asname or alias.name.split(".")[0]
            self.bind(node, name, alias.name if alias.asname else name)

    def visit_ImportFrom(self, node):
        module = node.module or ""
        if node.level:
            module = resolve_name("." * node.level + module, self.package)
        for alias in node.names:
            self.bind(node, alias.asname or alias.name, f"{module}.{alias.name}")

    def assignment(self, node, target):
        if not isinstance(target, ast.Name):
            return
        if isinstance(node.value, ast.Call):
            self.targets[node.value] = target.id
            self.names[target.id] = f"{self.module}.{target.id}"
        elif reference := self.reference(node.value):
            self.bind(node, target.id, reference)

    def visit_Assign(self, node):
        self.generic_visit(node)
        for target in node.targets:
            self.assignment(node, target)

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        self.assignment(node, node.target)

    def visit_TypeAlias(self, node):
        self.generic_visit(node)
        self.assignment(node, node.name)

    def visit_Call(self, node):
        self.calls[node] = self.reference(node.func)
        self.generic_visit(node)

    def visit_ClassDef(self, node):
        name = f"{self.module}.{node.name}"
        if node not in self.top_level:
            name += f"@{node.lineno}"
        decorators = {
            self.reference(d.func if isinstance(d, ast.Call) else d)
            for d in node.decorator_list
        }
        self.classes[name] = (node, [self.reference(b) for b in node.bases], decorators)
        self.names[node.name] = name
        self.visit_scope(node)

    def visit_scope(self, node):
        outer = self.names
        self.names = outer.copy()
        self.generic_visit(node)
        self.names = outer

    visit_FunctionDef = visit_AsyncFunctionDef = visit_scope


def model_violations(source: Path):
    modules = [
        Declarations(
            path.relative_to(source), ast.parse(path.read_bytes(), filename=str(path))
        )
        for path in sorted(source.rglob("*.py"))
    ]
    aliases = {
        key: value for module in modules for key, value in module.aliases.items()
    }

    def resolve(name):
        seen = set()
        while name in aliases and name not in seen:
            seen.add(name)
            name = aliases[name]
        return name

    models = set(MODELS)
    for module in modules:
        for node, reference in module.calls.items():
            factory = resolve(reference)
            if factory not in FACTORIES and not (
                node.args
                and factory
                in {"dataclasses.dataclass", "pydantic.dataclasses.dataclass"}
            ):
                continue
            name = module.targets.get(node)
            if name:
                models.add(f"{module.module}.{name}")
            elif node.args and isinstance(node.args[0], ast.Constant):
                name = node.args[0].value
            else:
                name = reference
            if not model_path(module.path):
                yield f"{module.path}:{node.lineno} AGENT-MODEL: move {name} to domain or dto"

    classes = {
        name: {resolve(base) for base in bases}
        for module in modules
        for name, (_, bases, _) in module.classes.items()
    }
    while (
        descendants := {name for name, bases in classes.items() if bases & models}
        - models
    ):
        models.update(descendants)

    for module in modules:
        path = module.path
        if model_path(path):
            continue
        for name, (node, _, decorators) in module.classes.items():
            top = node in module.top_level
            if classes[name] & models:
                if (
                    top
                    and path.as_posix() == "config.py"
                    and node.name in {"Settings", "TextSettings"}
                    and classes[name] & SETTINGS
                ):
                    continue
                rule = "AGENT-MODEL"
            elif any(resolve(d).split(".")[-1] == "dataclass" for d in decorators):
                if top and node.name == INFRASTRUCTURE.get(path.as_posix()):
                    continue
                rule = "AGENT-DATACLASS"
            else:
                continue
            yield f"{path}:{node.lineno} {rule}: move {node.name} to domain or dto"
