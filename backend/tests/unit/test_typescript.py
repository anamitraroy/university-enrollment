"""TypeScript generation from the API models (app.api.typescript)."""

import types
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.api import typescript as ts

Color = Literal["red", "green"]


class Out(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # as schemas.Schema


class Inner(Out):
    x: int


class Sample(Out):
    """A sample model.

    Second line."""

    name: str = Field(description="Display name")
    color: Color
    other: Literal["a", "b"]
    at: datetime | None
    tags: list[str]
    maybe: list[int | None]
    counts: dict[str, int]
    blob: dict[str, Any] | None
    anything: Any
    inner: Inner
    inners: list[Inner]
    with_default: int = 0


class SampleRequest(BaseModel):
    limit: int = 10


def _module() -> types.ModuleType:
    m = types.ModuleType("fake_schemas")
    for obj in (Inner, Sample, SampleRequest):
        obj.__module__ = m.__name__
    m.__dict__.update(Inner=Inner, Sample=Sample, SampleRequest=SampleRequest, Color=Color, Any=Any)
    return m


@pytest.fixture(scope="module")
def generated() -> str:
    return ts.generate([_module()])


def test_types_are_mapped(generated):
    assert "export type Color = \"red\" | \"green\";" in generated
    for line in [
        "  /** Display name */\n  name: string;",
        "  color: Color;",                       # named alias reused
        '  other: "a" | "b";',
        "  at: string | null;",                  # datetimes are ISO strings
        "  tags: string[];",
        "  maybe: (number | null)[];",
        "  counts: Record<string, number>;",
        "  blob: Record<string, unknown> | null;",
        "  anything: unknown;",
        "  inner: Inner;",
        "  inners: Inner[];",
    ]:
        assert line in generated, line


def test_required_follows_direction(generated):
    # Response models always carry every field; request fields with defaults are optional.
    sample = generated.split("export interface Sample {")[1].split("}")[0]
    assert "with_default: number;" in sample
    assert "limit?: number;" in generated.split("export interface SampleRequest {")[1]


def test_multiline_docstring(generated):
    assert "/**\n * A sample model.\n *\n * Second line.\n */\nexport interface Sample {" in generated


def test_response_models_must_use_the_schema_base():
    class Loose(BaseModel):
        x: int = 0

    m = types.ModuleType("loose")
    Loose.__module__ = m.__name__
    m.Loose = Loose
    with pytest.raises(ValueError, match="Loose"):
        ts.generate([m])


def test_output_is_deterministic():
    assert ts.generate() == ts.generate()


def test_committed_file_is_current():
    """The frontend's copy matches the models (skipped where the web folder isn't mounted, as in the image)."""
    committed = Path(__file__).resolve().parents[3] / "web" / "src" / "api" / "schema.gen.ts"
    if not committed.exists():
        pytest.skip("web/src/api/schema.gen.ts not available here")
    assert committed.read_text(encoding="utf-8") == ts.generate(), "run `make api-types` and commit the result"


def test_every_openapi_schema_is_generated():
    """Every model FastAPI publishes is covered, so a new response model can't be left out."""
    pytest.importorskip("fastapi")
    from app.main import create_app

    published = set(create_app().openapi()["components"]["schemas"])
    published -= {"HTTPValidationError", "ValidationError"}  # FastAPI's own 422 body
    # FastAPI's own multipart form bodies (file uploads): the client sends FormData, not a typed JSON body
    published = {n for n in published if not n.startswith("Body_")}
    generated = ts.generate()
    missing = [n for n in sorted(published) if f"export interface {ts.ts_name(n)} " not in generated
               and f"export type {ts.ts_name(n)} " not in generated]
    assert not missing, f"not exported by app.api.typescript: {missing}"
