"""Create Phase 3D-3b Supplier Payments settings, composite FKs, indexes & direction trigger.

Revision ID: 20261228_0022
Revises: 20261225_0021
Create Date: 2026-12-28 23:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261228_0022"
down_revision: str | None = "20261225_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Independent supplier_payments release gate columns on organization_settings
    op.add_column(
        "organization_settings",
        sa.Column(
            "supplier_payments_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "supplier_payments_activated_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "supplier_payments_default_advance_account_id",
            sa.Uuid(as_uuid=True),
            nullable=True,
        ),
    )
    op.add_column(
        "organization_settings",
        sa.Column(
            "supplier_payments_allow_self_post",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_foreign_key(
        "fk_org_settings_tenant_sup_pay_adv_acct",
        "organization_settings",
        "fin_accounts",
        ["tenant_id", "supplier_payments_default_advance_account_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )

    # 2. Composite tenant-safe FKs for supplier payments & AP bill allocations
    op.create_foreign_key(
        "fk_fin_payments_tenant_supplier",
        "fin_payments",
        "proc_suppliers",
        ["tenant_id", "supplier_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_fin_pay_alloc_tenant_bill",
        "fin_payment_allocations",
        "ap_bills",
        ["tenant_id", "bill_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_fin_doc_settle_ver_tenant_bill",
        "fin_document_settlement_versions",
        "ap_bills",
        ["tenant_id", "bill_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )

    # 3. Indexes for supplier payment reads & bill settlement version uniqueness
    op.create_index(
        "ix_fin_payments_tenant_supplier_date",
        "fin_payments",
        ["tenant_id", "supplier_id", "effective_date"],
    )
    op.create_index(
        "ix_fin_pay_alloc_tenant_bill",
        "fin_payment_allocations",
        ["tenant_id", "bill_id"],
    )
    op.create_index(
        "uq_fin_doc_settle_ver_bill",
        "fin_document_settlement_versions",
        ["tenant_id", "bill_id"],
        unique=True,
        postgresql_where=sa.text("bill_id IS NOT NULL"),
    )

    # 4. Direction-aware DB trigger ensuring receipts allocate to invoices &
    #    supplier payments allocate to bills (no cross-direction allocation possible).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_payment_allocation_direction()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            pay_dir VARCHAR(24);
        BEGIN
            SELECT direction
              INTO pay_dir
              FROM fin_payments
             WHERE tenant_id = NEW.tenant_id
               AND id = NEW.payment_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Parent payment not found for allocation'
                    USING ERRCODE = '23503';
            END IF;
            IF pay_dir = 'receipt' AND (NEW.invoice_id IS NULL OR NEW.bill_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Customer receipt allocations must target an AR invoice only'
                    USING ERRCODE = '23514';
            END IF;
            IF pay_dir = 'supplier_payment'
               AND (NEW.bill_id IS NULL OR NEW.invoice_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Supplier payment allocations must target an AP bill only'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_fin_payment_allocations_direction
            BEFORE INSERT ON fin_payment_allocations
            FOR EACH ROW EXECUTE FUNCTION enforce_payment_allocation_direction();
        """
    )


def downgrade() -> None:
    """Fail-closed downgrade using global DDL CHECK guards (never RLS-filtered counts)."""
    op.execute(
        "ALTER TABLE organization_settings ADD CONSTRAINT ck_os_sup_pay_off_downgrade "
        "CHECK (supplier_payments_enabled = false);"
    )
    op.execute(
        "ALTER TABLE fin_payments ADD CONSTRAINT ck_fp_no_sup_pay_downgrade "
        "CHECK (direction <> 'supplier_payment');"
    )
    op.execute(
        "ALTER TABLE fin_payment_allocations ADD CONSTRAINT ck_fpa_no_bill_downgrade "
        "CHECK (bill_id IS NULL);"
    )
    op.execute(
        "ALTER TABLE fin_document_settlement_versions ADD CONSTRAINT ck_fdsv_no_bill_downgrade "
        "CHECK (bill_id IS NULL);"
    )

    op.execute(
        "DROP TRIGGER IF EXISTS trg_fin_payment_allocations_direction "
        "ON fin_payment_allocations;"
    )
    op.execute("DROP FUNCTION IF EXISTS enforce_payment_allocation_direction();")

    op.drop_index("uq_fin_doc_settle_ver_bill", table_name="fin_document_settlement_versions")
    op.drop_index("ix_fin_pay_alloc_tenant_bill", table_name="fin_payment_allocations")
    op.drop_index("ix_fin_payments_tenant_supplier_date", table_name="fin_payments")

    op.drop_constraint(
        "fk_fin_doc_settle_ver_tenant_bill",
        "fin_document_settlement_versions",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_fin_pay_alloc_tenant_bill",
        "fin_payment_allocations",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_fin_payments_tenant_supplier",
        "fin_payments",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_org_settings_tenant_sup_pay_adv_acct",
        "organization_settings",
        type_="foreignkey",
    )

    op.execute(
        "ALTER TABLE fin_document_settlement_versions DROP CONSTRAINT ck_fdsv_no_bill_downgrade;"
    )
    op.execute("ALTER TABLE fin_payment_allocations DROP CONSTRAINT ck_fpa_no_bill_downgrade;")
    op.execute("ALTER TABLE fin_payments DROP CONSTRAINT ck_fp_no_sup_pay_downgrade;")
    op.execute("ALTER TABLE organization_settings DROP CONSTRAINT ck_os_sup_pay_off_downgrade;")

    op.drop_column("organization_settings", "supplier_payments_allow_self_post")
    op.drop_column("organization_settings", "supplier_payments_default_advance_account_id")
    op.drop_column("organization_settings", "supplier_payments_activated_at")
    op.drop_column("organization_settings", "supplier_payments_enabled")
