"""Reports module router."""

import csv
import io
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.csv_safety import csv_row
from app.core.schemas import ApiResponse, PaginatedApiResponse
from app.database import get_db
from app.modules.odontogram.service import InvalidPerformerError, TreatmentNotPerformedError

from .schemas import (
    AgeBand,
    AgingBucket,
    AgingReport,
    AppointmentFunnel,
    AreaSplit,
    BillingSummary,
    BudgetByProfessional,
    BudgetByStatus,
    BudgetByTreatment,
    BudgetSummary,
    BulkReassignPerformerRequest,
    BulkReassignPerformerResponse,
    CabinetUtilization,
    DayOfWeekStats,
    Demographics,
    DurationVarianceStats,
    FirstVisitsSummary,
    GenderSplit,
    HoursByProfessional,
    IssuedTrend,
    NumberingGap,
    OverdueInvoice,
    OverdueInvoiceList,
    PaymentMethodSummary,
    PerformedTreatmentRow,
    PlanPipelineItem,
    ProductionReport,
    Productivity,
    ProductivityCabinet,
    ProductivityProfessional,
    ProfessionalBillingSummary,
    PunctualityStats,
    SchedulingSummary,
    TrendPoint,
    VatSummaryItem,
    VisitFrequency,
    WaitingTimeStats,
)
from .services import (
    AppointmentLifecycleService,
    BillingReportService,
    BudgetReportService,
    FinancialReportService,
    OperationalReportService,
    PatientStatsService,
    SchedulingReportService,
)
from .services.production import ProductionOrder, ProductionReportService, ProductionSort
from .services.reassignment import PerformerReassignmentService, ReassignmentTargetNotFoundError

router = APIRouter(tags=["reports"])


# ============================================================================
# Billing Reports
# ============================================================================


@router.get("/billing/summary", response_model=ApiResponse[BillingSummary])
async def get_billing_summary(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.billing.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[BillingSummary]:
    """Get billing summary for a period.

    Returns total invoiced, total paid, total pending, counts, and VAT breakdown.
    """
    data = await BillingReportService.get_summary(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=BillingSummary(**data))


@router.get("/billing/overdue", response_model=OverdueInvoiceList)
async def get_overdue_invoices(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.billing.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=200, ge=1, le=1000),
) -> OverdueInvoiceList:
    """Get list of overdue invoices, oldest due-date first.

    ``limit`` caps the rows at 1000 so a clinic with years of unpaid
    balances doesn't return an unbounded set. ``total`` and
    ``total_balance_due`` cover every overdue invoice, past the cap too
    (#1501).
    """
    data = await BillingReportService.get_overdue_invoices(db, ctx.clinic_id, limit=limit)
    totals = await BillingReportService.get_overdue_totals(db, ctx.clinic_id)
    return OverdueInvoiceList(
        data=[OverdueInvoice(**item) for item in data],
        total=totals["count"],
        total_balance_due=totals["balance_due"],
    )


@router.get("/billing/by-payment-method", response_model=ApiResponse[list[PaymentMethodSummary]])
async def get_by_payment_method(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.billing.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[PaymentMethodSummary]]:
    """Get payment breakdown by method.

    Returns total amounts and counts grouped by payment method.
    """
    data = await BillingReportService.get_by_payment_method(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=[PaymentMethodSummary(**item) for item in data])


@router.get(
    "/billing/by-professional",
    response_model=ApiResponse[list[ProfessionalBillingSummary]],
)
async def get_by_professional(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.billing.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[ProfessionalBillingSummary]]:
    """Get billing breakdown by professional (creator).

    Returns total amounts and invoice counts per professional.
    """
    data = await BillingReportService.get_by_professional(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=[ProfessionalBillingSummary(**item) for item in data])


@router.get("/billing/vat-summary", response_model=ApiResponse[list[VatSummaryItem]])
async def get_vat_summary(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.billing.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[VatSummaryItem]]:
    """Get VAT summary for accounting.

    Returns base amounts, tax amounts, and totals grouped by VAT rate.
    """
    data = await BillingReportService.get_vat_summary(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=[VatSummaryItem(**item) for item in data])


@router.get("/billing/gaps", response_model=ApiResponse[list[NumberingGap]])
async def get_numbering_gaps(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.billing.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[NumberingGap]]:
    """Find gaps in invoice numbering.

    Returns missing numbers by series and year.
    Useful for compliance audits.
    """
    data = await BillingReportService.get_numbering_gaps(db, ctx.clinic_id)
    return ApiResponse(data=[NumberingGap(**item) for item in data])


def _csv_response(
    filename: str,
    header: list[str],
    rows: Iterable[list],
    *,
    separator: Literal[",", ";"] = ",",
    decimal_separator: Literal[".", ","] = ".",
) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=separator)
    writer.writerow(header)
    # Professional names and address areas reach these rows from user data
    # (#611). csv_row only touches strings, so Decimal totals and counts —
    # including a legitimately negative one — pass through as numbers.
    for row in rows:
        writer.writerow(
            format(value, "f").replace(".", ",")
            if decimal_separator == "," and isinstance(value, Decimal)
            else value
            for value in csv_row(row)
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/payments/production-by-professional",
    response_model=ApiResponse[ProductionReport],
    responses={200: {"content": {"text/csv": {}}}},
)
async def get_production_by_professional(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.production.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    response: Response,
    date_from: date,
    date_to: date,
    professional_id: UUID | Literal["unassigned"] | None = None,
    response_format: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
    separator: Literal[",", ";"] = ",",
    decimal_separator: Literal[".", ","] = ".",
    locale: Annotated[str | None, Query(max_length=16)] = None,
    sort: ProductionSort = "date",
    order: ProductionOrder | None = None,
) -> ApiResponse[ProductionReport] | Response:
    """List earned ledger entries, in inclusive clinic-local calendar days."""
    if date_from > date_to or date_from == date.min or date_to == date.max:
        raise HTTPException(status_code=422, detail="Invalid report date range")

    report = await ProductionReportService.by_professional(
        db, ctx.clinic_id, date_from, date_to, professional_id, locale, sort=sort, order=order
    )
    if response_format == "csv":
        csv_response = _csv_response(
            f"production-by-professional-{date_from}_{date_to}.csv",
            [
                "professional_id",
                "professional",
                "date",
                "patient_reference",
                "treatment",
                "session",
                "teeth",
                "amount",
            ],
            (
                [
                    group.professional_id or "unassigned",
                    group.professional_name,
                    entry.performed_date,
                    entry.patient_reference,
                    entry.treatment_name,
                    entry.session_description,
                    ", ".join(map(str, entry.teeth)),
                    entry.amount,
                ]
                for group in report.professionals
                for entry in group.entries
            ),
            separator=separator,
            decimal_separator=decimal_separator,
        )
        csv_response.headers["Cache-Control"] = "no-store"
        return csv_response
    response.headers["Cache-Control"] = "no-store"
    return ApiResponse(data=report)


# ============================================================================
# Financial family (invoice axis only — off-books rule is structural)
# ============================================================================


@router.get("/billing/aging", response_model=ApiResponse[AgingReport])
async def get_aging_buckets(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.financial.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    response_format: str = Query(default="json", pattern="^(json|csv)$", alias="format"),
):
    """Outstanding invoice totals per age bucket (invoice axis only).

    Buckets are due-date anchored (not-yet-due/"no vencidas" plus
    0-30/31-60/61-90/90+); invoices with no due date count as current.
    Totals are issued amounts, never net of collected ones. Labelled as
    invoice aging wherever rendered — never as the earned-paid
    receivables card.
    """
    buckets = await FinancialReportService.aging_buckets(db, ctx.clinic_id)
    if response_format == "csv":
        return _csv_response(
            "aging.csv",
            ["bucket", "total", "invoices", "patients"],
            [[b["label"], b["total"], b["count"], b["patient_count"]] for b in buckets],
        )
    return ApiResponse(
        data=AgingReport(
            currency=ctx.clinic.currency,
            buckets=[AgingBucket(**b) for b in buckets],
        )
    )


@router.get("/billing/issued-trend", response_model=ApiResponse[IssuedTrend])
async def get_issued_trend(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.financial.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the trend window"),
    date_to: date = Query(..., description="End date for the trend window"),
    response_format: str = Query(default="json", pattern="^(json|csv)$", alias="format"),
):
    """Issued invoice totals per month (invoice axis only).

    Drafts, cancelled, voided and soft-deleted invoices never count.
    """
    points = await FinancialReportService.issued_trend(db, ctx.clinic_id, date_from, date_to)
    if response_format == "csv":
        return _csv_response(
            "issued-trend.csv",
            ["month", "total", "invoices"],
            [[p["month"], p["total"], p["count"]] for p in points],
        )
    return ApiResponse(
        data=IssuedTrend(
            currency=ctx.clinic.currency,
            points=[TrendPoint(**p) for p in points],
        )
    )


# ============================================================================
# Budget Reports
# ============================================================================


@router.get("/budgets/summary", response_model=ApiResponse[BudgetSummary])
async def get_budget_summary(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.budgets.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[BudgetSummary]:
    """Get budget summary for a period.

    Returns totals, acceptance rate, and average value.
    """
    data = await BudgetReportService.get_summary(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=BudgetSummary(**data))


@router.get("/budgets/by-professional", response_model=ApiResponse[list[BudgetByProfessional]])
async def get_budgets_by_professional(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.budgets.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[BudgetByProfessional]]:
    """Get budget breakdown by professional."""
    data = await BudgetReportService.get_by_professional(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=[BudgetByProfessional(**item) for item in data])


@router.get("/budgets/by-treatment", response_model=ApiResponse[list[BudgetByTreatment]])
async def get_budgets_by_treatment(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.budgets.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
    limit: int = Query(default=10, ge=1, le=50, description="Number of top treatments"),
) -> ApiResponse[list[BudgetByTreatment]]:
    """Get most common treatments in budgets."""
    data = await BudgetReportService.get_by_treatment(db, ctx.clinic_id, date_from, date_to, limit)
    return ApiResponse(data=[BudgetByTreatment(**item) for item in data])


@router.get("/budgets/by-status", response_model=ApiResponse[list[BudgetByStatus]])
async def get_budgets_by_status(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.budgets.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[BudgetByStatus]]:
    """Get budget breakdown by status."""
    data = await BudgetReportService.get_by_status(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=[BudgetByStatus(**item) for item in data])


# ============================================================================
# Scheduling Reports
# ============================================================================


@router.get("/scheduling/summary", response_model=ApiResponse[SchedulingSummary])
async def get_scheduling_summary(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[SchedulingSummary]:
    """Get scheduling summary for a period.

    Returns appointment counts by status and rates.
    """
    data = await SchedulingReportService.get_summary(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=SchedulingSummary(**data))


@router.get("/scheduling/first-visits", response_model=ApiResponse[FirstVisitsSummary])
async def get_first_visits(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[FirstVisitsSummary]:
    """Get first visits (new patients) statistics."""
    data = await SchedulingReportService.get_first_visits(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=FirstVisitsSummary(**data))


@router.get("/scheduling/by-professional", response_model=ApiResponse[list[HoursByProfessional]])
async def get_hours_by_professional(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[HoursByProfessional]]:
    """Get hours worked by professional."""
    data = await SchedulingReportService.get_hours_by_professional(
        db, ctx.clinic_id, date_from, date_to
    )
    return ApiResponse(data=[HoursByProfessional(**item) for item in data])


@router.get("/scheduling/by-cabinet", response_model=ApiResponse[list[CabinetUtilization]])
async def get_cabinet_utilization(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[CabinetUtilization]]:
    """Get cabinet/chair utilization."""
    data = await SchedulingReportService.get_cabinet_utilization(
        db, ctx.clinic_id, date_from, date_to
    )
    return ApiResponse(data=[CabinetUtilization(**item) for item in data])


@router.get("/scheduling/by-day-of-week", response_model=ApiResponse[list[DayOfWeekStats]])
async def get_by_day_of_week(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(..., description="Start date for the report period"),
    date_to: date = Query(..., description="End date for the report period"),
) -> ApiResponse[list[DayOfWeekStats]]:
    """Get appointment distribution by day of week."""
    data = await SchedulingReportService.get_by_day_of_week(db, ctx.clinic_id, date_from, date_to)
    return ApiResponse(data=[DayOfWeekStats(**item) for item in data])


# ---- Appointment lifecycle analytics (issue #49) -------------------------


@router.get(
    "/scheduling/waiting-times",
    response_model=ApiResponse[WaitingTimeStats],
)
async def get_waiting_times(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(...),
    date_to: date = Query(...),
    cabinet_id: UUID | None = Query(default=None),
    professional_id: UUID | None = Query(default=None),
) -> ApiResponse[WaitingTimeStats]:
    """Average / median / p90 time from ``checked_in`` to ``in_treatment``."""
    try:
        data = await AppointmentLifecycleService.waiting_times(
            db,
            ctx.clinic_id,
            date_from,
            date_to,
            cabinet_id=cabinet_id,
            professional_id=professional_id,
        )
    except ValueError as e:
        from fastapi import HTTPException
        from fastapi import status as http_status

        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return ApiResponse(data=WaitingTimeStats(**data))


@router.get(
    "/scheduling/punctuality",
    response_model=ApiResponse[PunctualityStats],
)
async def get_punctuality(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(...),
    date_to: date = Query(...),
    cabinet_id: UUID | None = Query(default=None),
    professional_id: UUID | None = Query(default=None),
) -> ApiResponse[PunctualityStats]:
    """Patient punctuality (check-in vs scheduled start time)."""
    try:
        data = await AppointmentLifecycleService.punctuality(
            db,
            ctx.clinic_id,
            date_from,
            date_to,
            cabinet_id=cabinet_id,
            professional_id=professional_id,
        )
    except ValueError as e:
        from fastapi import HTTPException
        from fastapi import status as http_status

        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return ApiResponse(data=PunctualityStats(**data))


@router.get(
    "/scheduling/duration-variance",
    response_model=ApiResponse[DurationVarianceStats],
)
async def get_duration_variance(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(...),
    date_to: date = Query(...),
    cabinet_id: UUID | None = Query(default=None),
    professional_id: UUID | None = Query(default=None),
) -> ApiResponse[DurationVarianceStats]:
    """Planned vs actual treatment duration (in-treatment → completed)."""
    try:
        data = await AppointmentLifecycleService.duration_variance(
            db,
            ctx.clinic_id,
            date_from,
            date_to,
            cabinet_id=cabinet_id,
            professional_id=professional_id,
        )
    except ValueError as e:
        from fastapi import HTTPException
        from fastapi import status as http_status

        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return ApiResponse(data=DurationVarianceStats(**data))


@router.get(
    "/scheduling/funnel",
    response_model=ApiResponse[AppointmentFunnel],
)
async def get_appointment_funnel(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.scheduling.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(...),
    date_to: date = Query(...),
    cabinet_id: UUID | None = Query(default=None),
    professional_id: UUID | None = Query(default=None),
) -> ApiResponse[AppointmentFunnel]:
    """Counts per status + completion / no-show / cancellation rates."""
    try:
        data = await AppointmentLifecycleService.funnel(
            db,
            ctx.clinic_id,
            date_from,
            date_to,
            cabinet_id=cabinet_id,
            professional_id=professional_id,
        )
    except ValueError as e:
        from fastapi import HTTPException
        from fastapi import status as http_status

        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return ApiResponse(data=AppointmentFunnel(**data))


# ============================================================================
# Patient-stats + operational families (v0.2.0)
# ============================================================================


@router.get("/patients/demographics")
async def get_demographics(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.patient_stats.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    format: str = Query(default="json", pattern="^(json|csv)$"),
):
    """As-of-now demographics: age bands, gender split, area split.

    Unknown birth dates and unparseable addresses group under explicit
    ``unknown`` buckets rather than being guessed.
    """
    data = await PatientStatsService.demographics(db, ctx.clinic_id)
    if format == "csv":
        rows = (
            [["dimension", "key", "count"]]
            + [["age", b["band"], b["count"]] for b in data["age_bands"]]
            + [["gender", g["gender"], g["count"]] for g in data["genders"]]
            + [["area", a["area"], a["count"]] for a in data["areas"]]
        )
        return _csv_response("demographics.csv", rows[0], rows[1:])
    return ApiResponse(
        data=Demographics(
            total_patients=data["total_patients"],
            age_bands=[AgeBand(**b) for b in data["age_bands"]],
            genders=[GenderSplit(**g) for g in data["genders"]],
            areas=[AreaSplit(**a) for a in data["areas"]],
        )
    )


@router.get("/patients/visits")
async def get_visit_frequency(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.patient_stats.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(...),
    date_to: date = Query(...),
    format: str = Query(default="json", pattern="^(json|csv)$"),
):
    """New-vs-returning patients + visits per patient (date_to inclusive).

    Cancelled and no-show appointments never count as visits.
    """
    data = await PatientStatsService.visit_frequency(db, ctx.clinic_id, date_from, date_to)
    if format == "csv":
        return _csv_response(
            "visits.csv",
            ["new_patients", "returning_patients", "total_visits", "visits_per_patient"],
            [
                [
                    data["new_patients"],
                    data["returning_patients"],
                    data["total_visits"],
                    data["visits_per_patient"],
                ]
            ],
        )
    return ApiResponse(data=VisitFrequency(**data))


@router.get("/operational/productivity")
async def get_productivity(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.operational.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date = Query(...),
    date_to: date = Query(...),
    format: str = Query(default="json", pattern="^(json|csv)$"),
):
    """Completed-appointment productivity per professional and cabinet,
    plus the treatment-plan pipeline snapshot (date_to inclusive)."""
    data = await OperationalReportService.productivity(db, ctx.clinic_id, date_from, date_to)
    if format == "csv":
        return _csv_response(
            "productivity.csv",
            ["scope", "key", "completed"],
            [["total", "all", data["completed_total"]]]
            + [
                ["professional", p["professional_name"], p["completed"]]
                for p in data["by_professional"]
            ]
            + [["cabinet", c["cabinet"], c["completed"]] for c in data["by_cabinet"]],
        )
    return ApiResponse(
        data=Productivity(
            completed_total=data["completed_total"],
            by_professional=[ProductivityProfessional(**p) for p in data["by_professional"]],
            by_cabinet=[ProductivityCabinet(**c) for c in data["by_cabinet"]],
            plan_pipeline=[PlanPipelineItem(**p) for p in data["plan_pipeline"]],
        )
    )


@router.get(
    "/performed-treatments",
    response_model=PaginatedApiResponse[PerformedTreatmentRow],
)
async def list_performed_treatments(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.production.reassign_performer"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    performed_by: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    patient_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> PaginatedApiResponse[PerformedTreatmentRow]:
    """List performed production rows (one per session) with appointment suggestions."""
    try:
        items, total = await PerformerReassignmentService.list_performed_treatments(
            db=db,
            clinic_id=ctx.clinic_id,
            performed_by=performed_by,
            date_from=date_from,
            date_to=date_to,
            patient_id=patient_id,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PaginatedApiResponse(
        data=[PerformedTreatmentRow.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/treatments/reassign-performer",
    response_model=ApiResponse[BulkReassignPerformerResponse],
)
async def bulk_reassign_treatment_performer(
    data: BulkReassignPerformerRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("reports.production.reassign_performer"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[BulkReassignPerformerResponse]:
    """Atomically reassign the performer for a batch of performed rows (max 200)."""
    try:
        (
            batch_id,
            updated_count,
            skipped_count,
        ) = await PerformerReassignmentService.bulk_reassign_performer(
            db=db,
            clinic_id=ctx.clinic_id,
            data=data,
            changed_by=ctx.user_id,
        )
    except InvalidPerformerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TreatmentNotPerformedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ReassignmentTargetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(
        data=BulkReassignPerformerResponse(
            batch_id=batch_id,
            updated_count=updated_count,
            skipped_count=skipped_count,
            total=len(data.items),
        )
    )
