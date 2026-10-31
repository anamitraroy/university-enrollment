from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from app import metrics
from app import ops as ops_queries
from app.api import repository as repo
from app.api.auth import Admin, User, request_context, require_user
from app.api.privacy import mask_email, mask_name, mask_student_number
from app.api.schemas import (
    CourseDetail,
    CourseEnrollment,
    CourseForecast,
    DepartmentCourseTrends,
    DepartmentTrend,
    ForecastRequest,
    ForecastRun,
    ForecastRunSummary,
    Health,
    IntegrationEvent,
    IntegrationSummary,
    LmsReject,
    LmsSyncRun,
    LmsSyncStatus,
    LoadBatch,
    LoadDetail,
    LoadFinding,
    OpsSummary,
    OutboxEntry,
    ProgramCourses,
    ProgramDetail,
    ProgramEnrollment,
    QualitySample,
    Readiness,
    SearchResponse,
    SectionDetail,
    SectionRoster,
    SectionSummary,
    Term,
    TermTrend,
)
from app.auth.service import audit
from app.core.config import get_settings
from app.core.errors import AppError
from app.db import get_connection, get_engine
from app.forecast.service import ForecastInputError, run_forecast
from app.integration import lms_sync, outbox

Db = Annotated[Connection, Depends(get_connection)]

ops = APIRouter(tags=["operations"])
# Every /api/v1 route requires a signed-in user (with a current password); some also require admin.
api = APIRouter(prefix="/api/v1", dependencies=[Depends(require_user)])


@ops.get("/health", response_model=Health, summary="Liveness: the process is up")
def health() -> Health:
    return Health(status="ok")


@ops.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> Response:
    """Prometheus scrape endpoint (API port only; nginx does not expose it publicly)."""
    body, content_type = metrics.render()
    return Response(content=body, media_type=content_type)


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
    threshold = get_settings().search_similarity_threshold
    totals = repo.search_totals(conn, q.strip(), threshold)
    catalog = totals if not q.strip() else repo.search_totals(conn, "", threshold)
    return SearchResponse.model_validate({"query": q, "results": results, "totals": totals, "catalog": catalog})


@api.get("/courses/{course_id}", response_model=CourseDetail, tags=["courses"])
def course(course_id: int, conn: Db) -> dict:
    return repo.get_course(conn, course_id)


@api.get("/courses/{course_id}/enrollment", response_model=CourseEnrollment, tags=["courses"],
         summary="Enrollment per term, every term included (offered=false where not scheduled)")
def course_enrollment(course_id: int, conn: Db) -> CourseEnrollment:
    return CourseEnrollment.model_validate({"course_id": course_id, "terms": repo.course_enrollment(conn, course_id)})


@api.get("/courses/{course_id}/sections", response_model=list[SectionSummary], tags=["courses"])
def course_sections(course_id: int, conn: Db, term_id: int | None = None) -> list[dict]:
    return repo.course_sections(conn, course_id, term_id)


@api.get("/programs/{program_id}", response_model=ProgramDetail, tags=["programs"])
def program(program_id: int, conn: Db) -> dict:
    return repo.get_program(conn, program_id)


@api.get("/programs/{program_id}/enrollment", response_model=ProgramEnrollment, tags=["programs"],
         summary="Enrollments taken by the program's students, per term")
def program_enrollment(program_id: int, conn: Db) -> ProgramEnrollment:
    return ProgramEnrollment.model_validate(
        {"program_id": program_id, "terms": repo.program_enrollment(conn, program_id)})


@api.get("/programs/{program_id}/courses", response_model=ProgramCourses, tags=["programs"],
         summary="The program's department's courses and the other courses its students take")
def program_courses(program_id: int, conn: Db) -> ProgramCourses:
    return ProgramCourses.model_validate(repo.program_courses(conn, program_id))


@api.get("/sections/{section_id}", response_model=SectionDetail, tags=["sections"],
         summary="Section drill-down: seats, grades, programs, engagement and data-quality findings")
def section(section_id: int, conn: Db) -> dict:
    return repo.get_section(conn, section_id)


@api.get("/trends/terms", response_model=list[TermTrend], tags=["trends"],
         summary="Institution-wide enrollment per term")
def term_trends(conn: Db) -> list[dict]:
    return repo.term_trends(conn)


@api.get("/trends/departments", response_model=list[DepartmentTrend], tags=["trends"],
         summary="Enrollment per department per term (every term present, zeros where nothing ran)")
def department_trends(conn: Db) -> list[dict]:
    return repo.department_trends(conn)


@api.get("/trends/departments/{department_id}", response_model=DepartmentCourseTrends, tags=["trends"],
         summary="One department's enrollment per term, and every one of its courses per term")
def department_course_trends(department_id: int, conn: Db) -> dict:
    return repo.department_course_trends(conn, department_id)


@api.get("/forecasts", response_model=list[ForecastRunSummary], tags=["forecasts"])
def forecast_runs(conn: Db, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict]:
    return repo.list_forecast_runs(conn, limit)


@api.post("/forecasts", response_model=ForecastRun, status_code=201, tags=["forecasts"],
          summary="Run a forecast (default target: the next term still taking registrations)")
def create_forecast(conn: Db, body: ForecastRequest | None = None) -> dict:
    try:
        run_id = run_forecast(conn, body.target_term_id if body else None, created_by="api")
    except ForecastInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return repo.get_forecast_run(conn, run_id)


@api.get("/forecasts/latest", response_model=ForecastRun, tags=["forecasts"])
def latest_forecast(conn: Db, target_term_id: int | None = None) -> dict:
    return repo.get_forecast_run(conn, repo.latest_forecast_run_id(conn, target_term_id))


@api.get("/forecasts/{run_id}", response_model=ForecastRun, tags=["forecasts"])
def forecast(run_id: int, conn: Db) -> dict:
    return repo.get_forecast_run(conn, run_id)


@api.get("/courses/{course_id}/forecast", response_model=CourseForecast | None, tags=["courses"],
         summary="This course in the latest forecast; null if it is not scheduled in that term")
def course_forecast(course_id: int, conn: Db) -> dict | None:
    return repo.course_forecast(conn, course_id)


# ---------------------------------------------------------------- integration (SIS publication)

@api.post("/forecasts/{run_id}/publish", response_model=OutboxEntry, status_code=202, tags=["integration"],
          summary="Queue this forecast for delivery to the SIS (202 queued; 200 if already queued)")
def publish_forecast(run_id: int, request: Request, response: Response, admin: Admin, conn: Db) -> dict:
    try:
        row, created = outbox.enqueue_forecast_publication(
            conn, run_id, getattr(request.state, "request_id", None), get_settings().outbox_max_attempts)
    except outbox.PublishError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not created:
        response.status_code = 200
    return row


@api.get("/forecasts/{run_id}/publication", response_model=OutboxEntry | None, tags=["integration"],
         summary="Delivery status of this forecast to the SIS; null if never published")
def forecast_publication(run_id: int, conn: Db) -> dict | None:
    return outbox.publication_for_run(conn, run_id)


@api.get("/integrations/outbox", response_model=list[OutboxEntry], tags=["integration"])
def outbox_entries(conn: Db, limit: Annotated[int, Query(ge=1, le=500)] = 50,
                   offset: Annotated[int, Query(ge=0)] = 0) -> list[dict]:
    return outbox.list_outbox(conn, limit, offset)


@api.post("/integrations/outbox/{outbox_id}/retry", response_model=OutboxEntry, tags=["integration"],
          summary="Give a failed delivery another round of attempts")
def retry_outbox(outbox_id: int, admin: Admin, conn: Db) -> dict:
    try:
        return outbox.retry_failed(conn, outbox_id, get_settings().outbox_max_attempts)
    except outbox.OutboxStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@api.get("/integrations/events", response_model=list[IntegrationEvent], tags=["integration"],
         summary="Delivery attempts, newest first (source: app, dataset or all)")
def integration_events(
    conn: Db,
    source: Annotated[Literal["app", "dataset", "all"], Query()] = "app",
    outbox_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict]:
    return outbox.list_events(conn, source, outbox_id, limit, offset)


@api.get("/integrations/summary", response_model=list[IntegrationSummary], tags=["integration"],
         summary="Outcome counts per source and target system")
def integration_summary(conn: Db) -> list[dict]:
    return outbox.event_summary(conn)


@api.get("/integrations/lms", response_model=LmsSyncStatus, tags=["integration"],
         summary="Inbound LMS activity sync: cursor, health, volumes and the latest rejected events")
def lms_sync_status(conn: Db) -> dict:
    return lms_sync.status(conn)


@api.get("/integrations/lms/rejects", response_model=list[LmsReject], tags=["integration"],
         summary="Events the LMS sync refused, with the reason, newest first")
def lms_rejects(conn: Db, limit: Annotated[int, Query(ge=1, le=500)] = 20,
                offset: Annotated[int, Query(ge=0)] = 0) -> list[dict]:
    return lms_sync.list_rejects(conn, limit, offset)


@api.post("/integrations/lms/sync", response_model=LmsSyncRun, tags=["integration"],
          summary="Pull from the LMS now (up to 5 pages); 409 if a sync is already running")
def lms_sync_now(request: Request, admin: Admin, conn: Db) -> dict:
    settings = get_settings()
    if not settings.lms_api_token:
        raise AppError(503, "lms_not_configured", "LMS_API_TOKEN is not set on the API.")
    ctx = request_context(request, admin)
    result = lms_sync.sync_once(conn, lms_sync.make_fetcher(settings), settings, force=True, max_pages=5,
                                request_id=ctx.request_id)
    if result.status == "busy":
        raise AppError(409, "sync_busy", "A sync is already running. Try again in a few seconds.")
    audit(conn, "lms.sync_requested", ctx, {k: v for k, v in result.as_dict().items() if k in
                                            ("status", "pages", "inserted", "rejected", "error")})
    conn.commit()
    return {"result": result.as_dict(), "sync": lms_sync.status(conn)}


@api.get("/sections/{section_id}/students", response_model=SectionRoster, tags=["sections"],
         summary="Section roster. Names, emails and student numbers are masked unless you are an admin; "
                 "admin views are recorded in the audit log")
def section_students(section_id: int, request: Request, user: User, conn: Db) -> dict:
    rows = repo.section_roster(conn, section_id)
    students = []
    for r in rows:
        name = f"{r['first_name']} {r['last_name']}"
        students.append({**r,
                         "name": name if user.is_admin else mask_name(r["first_name"], r["last_name"]),
                         "email": r["email"] if user.is_admin else mask_email(r["email"]),
                         "student_number": r["student_number"] if user.is_admin
                         else mask_student_number(r["student_number"])})
    if user.is_admin:
        audit(conn, "pii.roster_viewed", request_context(request, user),
              {"section_id": section_id, "students": len(students), "api_key": user.api_key_prefix})
        conn.commit()
    return {"section_id": section_id, "masked": not user.is_admin, "students": students}


# ---------------------------------------------------------------- operations

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

@api.get("/ops/summary", response_model=OpsSummary, tags=["operations"],
         summary="Operational snapshot: last load, data quality, delivery backlog, forecast accuracy, sign-ins")
def ops_summary(conn: Db) -> dict:
    return ops_queries.snapshot(conn)


@api.get("/ops/loads", response_model=list[LoadBatch], tags=["operations"], summary="Recent ETL load batches")
def ops_loads(conn: Db, limit: Annotated[int, Query(ge=1, le=100)] = 10) -> list[dict]:
    return ops_queries.load_history(conn, limit)


@api.get("/ops/loads/{batch_id}", response_model=LoadDetail, tags=["operations"],
         summary="One load: rows read, accepted, rejected and written per table, and its findings per rule")
def ops_load_detail(batch_id: int, conn: Db) -> dict:
    return ops_queries.load_detail(conn, batch_id)


@api.get("/ops/loads/{batch_id}/findings", response_model=list[LoadFinding], tags=["operations"],
         summary="A load's findings, rejections first, each rejection with its row number and values in the file. "
                 "Student details are masked unless you are an admin.")
def ops_load_findings(batch_id: int, user: User, conn: Db,
                      action: Annotated[Literal["rejected", "corrected", "flagged"] | None, Query()] = None,
                      rule: Annotated[str | None, Query(max_length=64)] = None,
                      limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[dict]:
    from app.quality_export import _mask

    rows = ops_queries.load_findings(conn, batch_id, action, rule, limit)
    if not user.is_admin:
        for r in rows:
            if r["entity"] == "student":
                r["details"] = _mask(r["details"])
                r["file_values"] = _mask(r["file_values"]) if r["file_values"] else None
    return rows


@api.get("/ops/loads/{batch_id}/export", tags=["operations"], response_class=Response,
         responses={200: {"content": {XLSX: {}}, "description": "An .xlsx workbook"}},
         summary="A load's findings (or only its rejections, with each row as it was in the file) as an Excel "
                 "workbook. Student details are masked unless you are an admin; admins' exports are audited.")
def ops_load_export(batch_id: int, request: Request, user: User, conn: Db,
                    action: Annotated[Literal["rejected", "corrected", "flagged"] | None, Query()] = None) -> Response:
    from app.quality_export import export_findings

    data, filename, rows, pii = export_findings(conn, unmasked=user.is_admin, batch_id=batch_id, action=action)
    audit(conn, "pii.quality_exported" if pii else "ops.quality_exported", request_context(request, user),
          {"load_batch_id": batch_id, "action": action, "rows": rows})
    conn.commit()
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@api.get("/sections/{section_id}/data-quality/export", tags=["sections"], response_class=Response,
         responses={200: {"content": {XLSX: {}}, "description": "An .xlsx workbook"}},
         summary="The section's data-quality findings in the latest load (on the section, its enrollments and its "
                 "activity), optionally of one rule, as an Excel workbook; admins' exports are audited.")
def section_quality_export(section_id: int, request: Request, user: User, conn: Db,
                           rule: Annotated[str | None, Query(max_length=64)] = None) -> Response:
    from app.quality_export import export_findings

    data, filename, rows, pii = export_findings(conn, unmasked=user.is_admin, rule_code=rule, section_id=section_id)
    audit(conn, "pii.quality_exported" if pii else "ops.quality_exported", request_context(request, user),
          {"section_id": section_id, "rule": rule, "rows": rows})
    conn.commit()
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@api.get("/ops/data-quality/{rule_code}", response_model=list[QualitySample], tags=["operations"],
         summary="Example findings for one data-quality rule from the latest load")
def ops_quality_samples(rule_code: str, conn: Db, limit: Annotated[int, Query(ge=1, le=200)] = 25) -> list[dict]:
    return ops_queries.data_quality_samples(conn, rule_code, limit)


@api.get("/ops/data-quality/{rule_code}/export", tags=["operations"], response_class=Response,
         responses={200: {"content": {XLSX: {}}, "description": "An .xlsx workbook"}},
         summary="Every record one rule identified in the latest load, as an Excel workbook. Student names, "
                 "emails and numbers are masked unless you are an admin; admins' exports are audited.")
def ops_quality_export(rule_code: str, request: Request, user: User, conn: Db) -> Response:
    from app.quality_export import export_rule

    data, filename, rows, pii = export_rule(conn, rule_code, unmasked=user.is_admin)
    audit(conn, "pii.quality_exported" if pii else "ops.quality_exported", request_context(request, user),
          {"rule": rule_code, "rows": rows})
    conn.commit()
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
