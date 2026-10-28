from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from app.api import repository as repo
from app.api.schemas import (
    CourseDetail,
    CourseEnrollment,
    Health,
    ProgramDetail,
    ProgramEnrollment,
    Readiness,
    SearchResponse,
    SectionSummary,
    Term,
)
from app.core.config import get_settings
from app.db import get_connection, get_engine

Db = Annotated[Connection, Depends(get_connection)]

ops = APIRouter(tags=["operations"])
api = APIRouter(prefix="/api/v1")


@ops.get("/health", response_model=Health, summary="Liveness: the process is up")
def health() -> Health:
    return Health(status="ok")


@ops.get("/ready", response_model=Readiness, summary="Readiness: database reachable and data loaded")
def ready(response: Response) -> Readiness:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
            last = repo.last_successful_load(conn)
    except SQLAlchemyError:
        response.status_code = 503
        return Readiness(status="not_ready", database="unreachable")
    if last is None:
        response.status_code = 503
        return Readiness(status="not_ready", database="ok")
    return Readiness(status="ready", database="ok", last_load_batch_id=last["load_batch_id"],
                     last_load_finished_at=last["finished_at"])


@api.get("/terms", response_model=list[Term], tags=["catalog"])
def terms(conn: Db) -> list[dict]:
    return repo.list_terms(conn)


@api.get("/search", response_model=SearchResponse, tags=["catalog"],
         summary="Search courses and programs (typo-tolerant); empty q browses the catalog")
def search(
    conn: Db,
    q: Annotated[str, Query(max_length=100)] = "",
    type: Annotated[Literal["all", "course", "program"], Query()] = "all",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchResponse:
    results = repo.search(conn, q.strip(), type, limit, get_settings().search_similarity_threshold)
    return SearchResponse(query=q, results=results)


@api.get("/courses/{course_id}", response_model=CourseDetail, tags=["courses"])
def course(course_id: int, conn: Db) -> dict:
    return repo.get_course(conn, course_id)


@api.get("/courses/{course_id}/enrollment", response_model=CourseEnrollment, tags=["courses"],
         summary="Enrollment per term, every term included (offered=false where not scheduled)")
def course_enrollment(course_id: int, conn: Db) -> CourseEnrollment:
    return CourseEnrollment(course_id=course_id, terms=repo.course_enrollment(conn, course_id))


@api.get("/courses/{course_id}/sections", response_model=list[SectionSummary], tags=["courses"])
def course_sections(course_id: int, conn: Db, term_id: int | None = None) -> list[dict]:
    return repo.course_sections(conn, course_id, term_id)


@api.get("/programs/{program_id}", response_model=ProgramDetail, tags=["programs"])
def program(program_id: int, conn: Db) -> dict:
    return repo.get_program(conn, program_id)


@api.get("/programs/{program_id}/enrollment", response_model=ProgramEnrollment, tags=["programs"],
         summary="Enrollments taken by the program's students, per term")
def program_enrollment(program_id: int, conn: Db) -> ProgramEnrollment:
    return ProgramEnrollment(program_id=program_id, terms=repo.program_enrollment(conn, program_id))
