"""Report schemas for all report types."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.core.schemas import ApiResponse

# ============================================================================
# Common
# ============================================================================


class DateRangeParams(BaseModel):
    """Common date range parameters for reports."""

    date_from: date
    date_to: date


# ============================================================================
# Billing Reports
# ============================================================================


class VatSummaryItem(BaseModel):
    """VAT breakdown item."""

    vat_type_id: UUID | None
    vat_rate: float
    vat_name: str
    base_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal


class BillingSummary(BaseModel):
    """Billing summary for a period."""

    period_start: date
    period_end: date

    total_invoiced: Decimal
    total_paid: Decimal
    total_pending: Decimal

    invoice_count: int
    paid_count: int
    overdue_count: int

    vat_breakdown: list[VatSummaryItem]


class PaymentMethodSummary(BaseModel):
    """Payment breakdown by method."""

    payment_method: str
    total_amount: Decimal
    payment_count: int


class ProfessionalBillingSummary(BaseModel):
    """Billing breakdown by professional."""

    professional_id: UUID
    professional_name: str
    total_invoiced: Decimal
    invoice_count: int


class OverdueInvoice(BaseModel):
    """Overdue invoice item."""

    id: UUID
    invoice_number: str
    patient_name: str
    issue_date: date
    due_date: date
    days_overdue: int
    balance_due: Decimal


class OverdueInvoiceList(ApiResponse[list[OverdueInvoice]]):
    """Overdue rows (capped at ``limit``) plus totals over every overdue invoice.

    ``total`` and ``total_balance_due`` are not cut by ``limit``, so a
    caller can show the true count and amount and tell when ``data`` is
    truncated (``len(data) < total``, #1501).
    """

    total: int
    total_balance_due: Decimal


class AgingBucket(BaseModel):
    """One outstanding-age bucket (invoice axis only)."""

    label: str
    total: Decimal
    count: int
    patient_count: int


class AgingReport(BaseModel):
    """Aging buckets snapshot, same shape the dashboard card renders."""

    currency: str
    buckets: list[AgingBucket]


class TrendPoint(BaseModel):
    """Issued invoice totals for one YYYY-MM point."""

    month: str
    total: Decimal
    count: int


class IssuedTrend(BaseModel):
    """Issued trend over a window (invoice axis only)."""

    currency: str
    points: list[TrendPoint]


class NumberingGap(BaseModel):
    """Invoice numbering gap."""

    series_prefix: str
    year: int
    missing_numbers: list[int]


class PatientBillingSummary(BaseModel):
    """Patient billing summary (budgets + invoices)."""

    patient_id: UUID

    # Budget metrics
    total_budgeted: Decimal
    work_in_progress: Decimal
    work_completed: Decimal

    # Invoice metrics
    total_invoiced: Decimal
    total_paid: Decimal
    balance_pending: Decimal


# ============================================================================
# Budget Reports
# ============================================================================


class BudgetSummary(BaseModel):
    """Budget summary for a period."""

    period_start: date
    period_end: date

    total_created: int
    total_amount: Decimal

    accepted_count: int
    accepted_amount: Decimal

    rejected_count: int
    pending_count: int
    completed_count: int
    completed_amount: Decimal

    acceptance_rate: float = Field(description="Percentage 0-100")
    average_value: Decimal


class BudgetByProfessional(BaseModel):
    """Budget breakdown by professional."""

    professional_id: UUID | None
    professional_name: str | None
    budget_count: int
    total_amount: Decimal
    accepted_count: int
    acceptance_rate: float


class BudgetByTreatment(BaseModel):
    """Most common treatments in budgets."""

    catalog_item_id: UUID | None
    treatment_name: str
    occurrence_count: int
    total_quantity: int
    total_amount: Decimal


class BudgetByStatus(BaseModel):
    """Budget breakdown by status."""

    status: str
    count: int
    total_amount: Decimal


# ============================================================================
# Scheduling Reports
# ============================================================================


class SchedulingSummary(BaseModel):
    """Scheduling summary for a period."""

    period_start: date
    period_end: date
    total_appointments: int
    completed: int
    cancelled: int
    no_show: int
    scheduled: int
    confirmed: int
    checked_in: int
    in_treatment: int
    completion_rate: float = Field(description="Percentage 0-100")
    cancellation_rate: float = Field(description="Percentage 0-100")
    no_show_rate: float = Field(description="Percentage 0-100")


# ---- Appointment lifecycle analytics (issue #49) -------------------------


class AnalyticsBucket(BaseModel):
    """A single bar in a distribution chart."""

    label: str
    count: int


class WaitingTimeStats(BaseModel):
    """Time between ``checked_in`` and ``in_treatment``."""

    period_start: date
    period_end: date
    sample_size: int
    avg_minutes: float | None
    median_minutes: float | None
    p90_minutes: float | None
    distribution: list[AnalyticsBucket]


class PunctualityStats(BaseModel):
    """Delta between scheduled ``start_time`` and ``checked_in`` timestamp.

    Negative = early, positive = late. ``on_time_pct`` is the share of
    check-ins with ``|delta| <= 5`` minutes.
    """

    period_start: date
    period_end: date
    sample_size: int
    avg_delta_minutes: float | None
    median_delta_minutes: float | None
    on_time_pct: float | None
    distribution: list[AnalyticsBucket]


class DurationVarianceStats(BaseModel):
    """Planned vs actual treatment duration."""

    period_start: date
    period_end: date
    sample_size: int
    avg_overrun_pct: float | None
    avg_delta_minutes: float | None
    overrun_count: int
    under_count: int


class AppointmentFunnel(BaseModel):
    """Counts per current status + completion/no-show/cancellation rates."""

    period_start: date
    period_end: date
    total: int
    counts_by_status: dict[str, int]
    completion_rate: float | None
    no_show_rate: float | None
    cancellation_rate: float | None


class FirstVisitsSummary(BaseModel):
    """New patients per period."""

    period_start: date
    period_end: date
    new_patients: int
    total_appointments: int
    first_visit_rate: float = Field(description="Percentage 0-100")


class HoursByProfessional(BaseModel):
    """Hours worked by professional."""

    professional_id: UUID | None
    professional_name: str
    appointment_count: int
    completed_count: int
    cancelled_count: int
    no_show_count: int
    total_minutes: int
    total_hours: float


class CabinetUtilization(BaseModel):
    """Cabinet/chair utilization."""

    cabinet: str
    appointment_count: int
    completed_count: int
    total_minutes: int
    total_hours: float


class DayOfWeekStats(BaseModel):
    """Appointment distribution by day of week."""

    day_of_week: int = Field(description="0=Sunday, 1=Monday, ..., 6=Saturday")
    day_name: str
    appointment_count: int
    completed_count: int
    cancelled_count: int
    no_show_count: int


# ============================================================================
# Patient-stats + operational families (v0.2.0)
# ============================================================================


class AgeBand(BaseModel):
    band: str
    count: int


class GenderSplit(BaseModel):
    gender: str
    count: int


class AreaSplit(BaseModel):
    area: str
    count: int


class Demographics(BaseModel):
    """As-of-now patient snapshot. Unknown buckets are explicit."""

    total_patients: int
    age_bands: list[AgeBand]
    genders: list[GenderSplit]
    areas: list[AreaSplit]


class VisitFrequency(BaseModel):
    """New-vs-returning + visits per patient in a window."""

    new_patients: int
    returning_patients: int
    total_visits: int
    visits_per_patient: float


class ProductivityProfessional(BaseModel):
    professional_id: UUID
    professional_name: str
    completed: int


class ProductivityCabinet(BaseModel):
    cabinet: str
    completed: int


class PlanPipelineItem(BaseModel):
    status: str
    count: int


class Productivity(BaseModel):
    """Completed-appointment productivity + plan pipeline snapshot."""

    completed_total: int
    by_professional: list[ProductivityProfessional]
    by_cabinet: list[ProductivityCabinet]
    plan_pipeline: list[PlanPipelineItem]


class ProductionEntry(BaseModel):
    id: UUID
    performed_date: date
    patient_reference: UUID | None
    patient_name: str | None
    treatment_name: str | None
    session_description: str | None
    teeth: list[int]
    amount: Decimal


class ProductionTreatmentSubtotal(BaseModel):
    catalog_item_id: UUID | None
    treatment_name: str | None
    total: Decimal = Decimal("0")


class ProfessionalProduction(BaseModel):
    professional_id: UUID | None
    professional_name: str | None
    total: Decimal
    treatments: list[ProductionTreatmentSubtotal]
    entries: list[ProductionEntry]


class ProductionReport(BaseModel):
    date_from: date
    date_to: date
    total: Decimal
    professionals: list[ProfessionalProduction]


class ReassignPerformerItem(BaseModel):
    """Target ledger row (treatment_id + optional source_session_id) for bulk reassignment."""

    treatment_id: UUID
    source_session_id: UUID | None = None
    performed_by: UUID | None = None


class BulkReassignPerformerRequest(BaseModel):
    """Atomic bulk reassignment request (max 200 items, no duplicates)."""

    items: list[ReassignPerformerItem] = Field(..., min_length=1, max_length=200)
    performed_by: UUID | None = None

    @model_validator(mode="after")
    def validate_unique_items(self) -> "BulkReassignPerformerRequest":
        if any((item.performed_by is None) == (self.performed_by is None) for item in self.items):
            raise ValueError("Provide one professional for the batch or one per row")
        seen: set[tuple[UUID, UUID | None]] = set()
        for item in self.items:
            key = (item.treatment_id, item.source_session_id)
            if key in seen:
                raise ValueError(
                    "Duplicate (treatment_id, source_session_id) pairs are not allowed"
                )
            seen.add(key)
        return self


class BulkReassignPerformerResponse(BaseModel):
    """Result summary for an atomic bulk performer reassignment."""

    batch_id: UUID
    updated_count: int
    skipped_count: int
    total: int


class PerformedTreatmentRow(BaseModel):
    """One row from the earned production ledger for bulk performer review."""

    earned_entry_id: UUID
    treatment_id: UUID
    source_session_id: UUID | None = None
    patient_id: UUID
    patient_name: str
    treatment_name: str
    clinical_type: str
    session_description: str | None = None
    performed_at: datetime
    performed_by: UUID | None = None
    performed_by_name: str | None = None
    performed_by_is_professional: bool = False
    suggested_professional_id: UUID | None = None
    suggested_professional_name: str | None = None
