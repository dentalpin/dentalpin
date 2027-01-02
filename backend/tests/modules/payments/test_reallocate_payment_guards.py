"""Unit tests for reallocate_payment and billing bridge guards (issue #1842).

Covers:
1. Locking the payment row (``FOR UPDATE``) and target budget rows.
2. Validating new allocations against net payment amount (``amount - refunds``),
   rejecting gross-sum reallocation after a partial refund and rejecting any
   reallocation on a fully refunded payment.
3. Validating target budget pending balance (preventing over-allocation,
   including split rows targeting the same budget, while excluding the
   payment's own previous allocations).
4. Protecting linked invoices in the transactional billing bridge:
   manual invoice links cannot be orphaned by moving ``on_account`` money
   to a budget, and historical/cancelled/voided budget invoice links
   cannot be silently unlinked.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.modules.billing.payment_bridge import reconcile_payment
from app.modules.payments.workflow import PaymentWorkflowError, reallocate_payment


def _compile_sql(stmt) -> str:
    return str(
        stmt.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": False},
        )
    )


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one(self):
        return self._value

    def scalar_one_or_none(self):
        return self._value

    def all(self):
        return self._value if isinstance(self._value, list) else [self._value]

    def scalars(self):
        return self


class _RowsResult:
    def __init__(self, rows: list):
        self._rows = rows

    def all(self):
        return self._rows

    def scalars(self):
        return SimpleNamespace(all=lambda: self._rows)


class _FakeSession:
    """Minimal AsyncSession stub that records executed statements."""

    def __init__(self, handler):
        self._handler = handler
        self.executed_sql: list[str] = []
        self.added: list = []
        self.deleted: list = []
        self.refreshed: list[tuple] = []
        self.flushed = 0

    async def execute(self, stmt):
        sql = _compile_sql(stmt)
        self.executed_sql.append(sql)
        return self._handler(sql, stmt)

    def add(self, obj):
        self.added.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def flush(self):
        self.flushed += 1

    async def refresh(self, instance, attribute_names=None):
        self.refreshed.append((instance, tuple(attribute_names or ())))


def _make_payment(
    *,
    clinic_id: UUID,
    amount: Decimal,
    allocations: list | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=uuid4(),
        amount=amount,
        allocations=list(allocations or []),
    )


def _workflow_session(
    *,
    refunded_total: Decimal = Decimal("0"),
    budgets: dict[UUID, SimpleNamespace] | None = None,
    collected_other: dict[UUID, Decimal] | None = None,
) -> _FakeSession:
    budgets = budgets or {}
    collected_other = collected_other or {}

    def _handle(sql: str, _stmt):
        low = sql.lower()
        if "net_allocations" in low:
            rows = [(bid, amt) for bid, amt in collected_other.items()]
            return _RowsResult(rows)
        if "from payments" in low and "for update" in low:
            return _ScalarResult(uuid4())
        if "from refunds" in low and "sum(" in low:
            return _ScalarResult(refunded_total)
        if "from budgets" in low:
            rows = [budgets[bid] for bid in sorted(budgets)]
            return _RowsResult(rows)
        raise AssertionError(f"Unexpected SQL in workflow test: {sql}")

    return _FakeSession(_handle)


@pytest.mark.asyncio
async def test_reallocate_locks_payment_row_for_update() -> None:
    """reallocate_payment must acquire FOR UPDATE on payments before reading refunds or writing."""
    clinic_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("100.00"))
    db = _workflow_session(
        refunded_total=Decimal("0.00"),
        budgets={
            budget_id: SimpleNamespace(
                id=budget_id, clinic_id=clinic_id, total=Decimal("200.00"), status="accepted"
            )
        },
        collected_other={},
    )

    with patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock):
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[
                {"target_type": "budget", "target_id": budget_id, "amount": Decimal("100.00")}
            ],
            changed_by=actor_id,
        )

    assert db.executed_sql, "Expected SQL statements to be executed"
    first_sql = db.executed_sql[0].lower()
    assert "from payments" in first_sql and "for update" in first_sql, (
        f"First query must lock the payment row with FOR UPDATE; got: {db.executed_sql}"
    )
    assert any(
        "from budgets" in s.lower() and "for update" in s.lower() for s in db.executed_sql
    ), f"Expected target budgets to be locked with FOR UPDATE; got: {db.executed_sql}"


@pytest.mark.asyncio
async def test_reallocate_rejects_gross_sum_when_partially_refunded() -> None:
    """Reallocating to gross amount after a partial refund must fail (#1842 repro)."""
    clinic_id = uuid4()
    actor_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("100.00"))
    db = _workflow_session(refunded_total=Decimal("40.00"))

    with (
        patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock),
        pytest.raises(PaymentWorkflowError, match="net"),
    ):
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[{"target_type": "on_account", "amount": Decimal("100.00")}],
            changed_by=actor_id,
        )


@pytest.mark.asyncio
async def test_reallocate_accepts_net_sum_when_partially_refunded() -> None:
    """Reallocating to amount - refunds succeeds when partially refunded."""
    clinic_id = uuid4()
    actor_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("100.00"))
    db = _workflow_session(refunded_total=Decimal("40.00"))

    with patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock) as pub:
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[{"target_type": "on_account", "amount": Decimal("60.00")}],
            changed_by=actor_id,
        )

    assert len(payment.allocations) == 1
    assert payment.allocations[0].amount == Decimal("60.00")
    assert pub.await_count == 1


@pytest.mark.asyncio
async def test_reallocate_rejects_fully_refunded_payment() -> None:
    """A fully refunded payment (net == 0) cannot be reallocated."""
    clinic_id = uuid4()
    actor_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("100.00"))
    db = _workflow_session(refunded_total=Decimal("100.00"))

    with (
        patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock),
        pytest.raises(PaymentWorkflowError, match="refunded"),
    ):
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[{"target_type": "on_account", "amount": Decimal("100.00")}],
            changed_by=actor_id,
        )


@pytest.mark.asyncio
async def test_reallocate_rejects_over_allocating_target_budget() -> None:
    """Target budget pending balance is enforced: cannot allocate more than total - other collected."""
    clinic_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("50.00"))
    db = _workflow_session(
        refunded_total=Decimal("0.00"),
        budgets={
            budget_id: SimpleNamespace(
                id=budget_id, clinic_id=clinic_id, total=Decimal("100.00"), status="accepted"
            )
        },
        collected_other={budget_id: Decimal("60.00")},  # pending = 40.00
    )

    with (
        patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock),
        pytest.raises(PaymentWorkflowError, match="pending"),
    ):
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[
                {"target_type": "budget", "target_id": budget_id, "amount": Decimal("50.00")}
            ],
            changed_by=actor_id,
        )


@pytest.mark.asyncio
async def test_reallocate_rejects_split_rows_exceeding_budget_pending() -> None:
    """Two allocation rows targeting the same budget are summed before checking pending balance."""
    clinic_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("60.00"))
    db = _workflow_session(
        refunded_total=Decimal("0.00"),
        budgets={
            budget_id: SimpleNamespace(
                id=budget_id, clinic_id=clinic_id, total=Decimal("100.00"), status="accepted"
            )
        },
        collected_other={budget_id: Decimal("50.00")},  # pending = 50.00
    )

    with (
        patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock),
        pytest.raises(PaymentWorkflowError, match="pending"),
    ):
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[
                {"target_type": "budget", "target_id": budget_id, "amount": Decimal("30.00")},
                {"target_type": "budget", "target_id": budget_id, "amount": Decimal("30.00")},
            ],
            changed_by=actor_id,
        )


@pytest.mark.asyncio
async def test_reallocate_allows_within_budget_pending_and_remainder_on_account() -> None:
    """Allocating up to the budget's pending balance with remainder on_account succeeds."""
    clinic_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()
    payment = _make_payment(clinic_id=clinic_id, amount=Decimal("50.00"))
    db = _workflow_session(
        refunded_total=Decimal("0.00"),
        budgets={
            budget_id: SimpleNamespace(
                id=budget_id, clinic_id=clinic_id, total=Decimal("100.00"), status="accepted"
            )
        },
        collected_other={budget_id: Decimal("60.00")},  # pending = 40.00
    )

    with patch("app.modules.payments.workflow._publish_allocated", new_callable=AsyncMock):
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=[
                {"target_type": "budget", "target_id": budget_id, "amount": Decimal("40.00")},
                {"target_type": "on_account", "amount": Decimal("10.00")},
            ],
            changed_by=actor_id,
        )

    assert len(payment.allocations) == 2


@pytest.mark.asyncio
async def test_bridge_blocks_reallocating_money_linked_to_manual_invoice() -> None:
    """Moving on_account money to a budget when it is linked to a manual invoice must fail."""
    clinic_id = uuid4()
    payment_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()

    def _handle(sql: str, _stmt):
        low = sql.lower()
        if "from payment_allocations" in low and "group by" in low:
            # objective: 100.00 allocated to budget_id
            return _RowsResult([(budget_id, Decimal("100.00"))])
        if "from invoice_payments" in low and "is null" in low:
            # manual_linked = 100.00
            return _ScalarResult(Decimal("100.00"))
        if "from payment_allocations" in low and "sum(" in low:
            # remaining on_account = 0.00 (< manual_linked 100.00)
            return _ScalarResult(Decimal("0.00"))
        if "from invoice_payments" in low and "is not null" in low:
            return _RowsResult([])
        raise AssertionError(f"Unexpected SQL in bridge test: {sql}")

    db = _FakeSession(_handle)
    with pytest.raises(PaymentWorkflowError, match="manual invoice"):
        await reconcile_payment(
            db,
            clinic_id=clinic_id,
            payment_id=payment_id,
            actor_id=actor_id,
        )


@pytest.mark.asyncio
async def test_bridge_blocks_unlinking_historical_or_cancelled_budget_invoice() -> None:
    """Shrinking a budget allocation must not silently unlink a historical or voided invoice."""
    clinic_id = uuid4()
    payment_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()
    invoice_id = uuid4()
    link = SimpleNamespace(id=uuid4(), invoice_id=invoice_id, amount=Decimal("100.00"))

    def _handle(sql: str, _stmt):
        low = sql.lower()
        if "from payment_allocations" in low and "group by" in low:
            # objective: moved away from budget_id (0 allocated to budgets)
            return _RowsResult([])
        if "from invoice_payments" in low and "is null" in low:
            return _ScalarResult(Decimal("0.00"))
        if "from invoice_payments" in low and "is not null" in low:
            return _RowsResult([(link, budget_id, "issued", True)])
        if "from budgets" in low and "for update" in low:
            return _ScalarResult(budget_id)
        raise AssertionError(f"Unexpected SQL in bridge test: {sql}")

    db = _FakeSession(_handle)
    with pytest.raises(PaymentWorkflowError, match="locked invoice"):
        await reconcile_payment(
            db,
            clinic_id=clinic_id,
            payment_id=payment_id,
            actor_id=actor_id,
        )


@pytest.mark.asyncio
async def test_bridge_allows_reallocation_preserving_manual_invoice_backing() -> None:
    """When remaining on_account covers manual invoice links, moving excess to a budget is allowed."""
    clinic_id = uuid4()
    payment_id = uuid4()
    actor_id = uuid4()
    budget_id = uuid4()

    def _handle(sql: str, _stmt):
        low = sql.lower()
        if "from payment_allocations" in low and "group by" in low:
            # 40.00 moved to budget_id
            return _RowsResult([(budget_id, Decimal("40.00"))])
        if "from invoice_payments" in low and "is null" in low:
            # 60.00 linked to manual invoice
            return _ScalarResult(Decimal("60.00"))
        if "from payment_allocations" in low and "sum(" in low:
            # 60.00 still on_account (>= 60.00)
            return _ScalarResult(Decimal("60.00"))
        if "from invoice_payments" in low and "is not null" in low:
            return _RowsResult([])
        if "from budgets" in low and "for update" in low:
            return _ScalarResult(budget_id)
        if "from payments" in low:
            return _ScalarResult(Decimal("100.00"))
        if "from refunds" in low:
            return _RowsResult([])
        if "from invoices" in low and "for update" in low:
            return _RowsResult([])
        raise AssertionError(f"Unexpected SQL in bridge test: {sql}")

    db = _FakeSession(_handle)
    await reconcile_payment(
        db,
        clinic_id=clinic_id,
        payment_id=payment_id,
        actor_id=actor_id,
    )
