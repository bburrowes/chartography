"""Every public class and function must have a docstring with an example."""

import importlib
import inspect
import pkgutil
from collections.abc import Iterator
from enum import Enum

import pytest

import chartography


def public_api() -> Iterator[tuple[str, object]]:
    names = ["chartography"]
    names += [m.name for m in pkgutil.walk_packages(chartography.__path__, "chartography.")]
    for module_name in names:
        if any(part.startswith("_") for part in module_name.split(".")):
            continue
        module = importlib.import_module(module_name)
        for name, item in vars(module).items():
            if name.startswith("_") or getattr(item, "__module__", None) != module_name:
                continue
            if inspect.isfunction(item):
                yield f"{module_name}.{name}", item
            elif inspect.isclass(item):
                # Enums and exceptions are clear from their summary.
                if not issubclass(item, (Enum, Exception)):
                    yield f"{module_name}.{name}", item
                for member_name, member in vars(item).items():
                    is_method = inspect.isfunction(member) or isinstance(member, property)
                    if is_method and not member_name.startswith("_"):
                        yield f"{module_name}.{name}.{member_name}", member


API = dict(public_api())


def test_the_api_was_found() -> None:
    for name in ("io.load", "model.track.Track.between", "analysis.starpower.optimize"):
        assert f"chartography.{name}" in API


@pytest.mark.parametrize("name", API)
def test_has_example(name: str) -> None:
    doc = inspect.getdoc(API[name]) or ""
    assert "Example:\n" in doc, f"{name} needs an Example section"
    assert ">>> " in doc, f"{name} needs example code"
