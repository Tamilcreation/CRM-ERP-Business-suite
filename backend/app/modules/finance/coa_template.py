"""Single generic SMB Chart of Accounts template (Decision #3)."""

from dataclasses import dataclass

from app.modules.finance.models import AccountType


@dataclass(frozen=True, slots=True)
class AccountTemplateSpec:
    """Immutable seed specification for one generic SMB GL account."""

    code: str
    name: str
    account_type: AccountType
    is_group: bool = False
    is_contra: bool = False
    is_system: bool = False
    parent_code: str | None = None
    account_subtype: str | None = None
    description: str | None = None


GENERIC_SMB_COA_TEMPLATE: tuple[AccountTemplateSpec, ...] = (
    # Assets (1xxx)
    AccountTemplateSpec("1000", "Assets", AccountType.ASSET, is_group=True, is_system=True),
    AccountTemplateSpec(
        "1100", "Cash & Bank", AccountType.ASSET, is_group=True, parent_code="1000"
    ),
    AccountTemplateSpec(
        "1110",
        "Cash on Hand",
        AccountType.ASSET,
        parent_code="1100",
        account_subtype="cash",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1120",
        "Operating Bank Account",
        AccountType.ASSET,
        parent_code="1100",
        account_subtype="bank",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1200",
        "Accounts Receivable",
        AccountType.ASSET,
        parent_code="1000",
        account_subtype="accounts_receivable",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1300",
        "Inventory",
        AccountType.ASSET,
        parent_code="1000",
        account_subtype="inventory",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1310",
        "Inventory in Transit",
        AccountType.ASSET,
        parent_code="1000",
        account_subtype="inventory_in_transit",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1400",
        "Prepaid Expenses",
        AccountType.ASSET,
        parent_code="1000",
        account_subtype="prepaid",
    ),
    AccountTemplateSpec(
        "1410",
        "Supplier Advances",
        AccountType.ASSET,
        parent_code="1000",
        account_subtype="supplier_advances",
        is_system=True,
        description="Unallocated supplier payment advance asset (Phase 3D-3b).",
    ),
    AccountTemplateSpec(
        "1450",
        "Input GST Credit",
        AccountType.ASSET,
        is_group=True,
        parent_code="1000",
        account_subtype="input_gst_group",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1451",
        "Input CGST",
        AccountType.ASSET,
        parent_code="1450",
        account_subtype="input_cgst",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1452",
        "Input SGST",
        AccountType.ASSET,
        parent_code="1450",
        account_subtype="input_sgst",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1453",
        "Input IGST",
        AccountType.ASSET,
        parent_code="1450",
        account_subtype="input_igst",
        is_system=True,
    ),
    AccountTemplateSpec(
        "1500",
        "Fixed Assets",
        AccountType.ASSET,
        is_group=True,
        parent_code="1000",
    ),
    AccountTemplateSpec(
        "1510",
        "Equipment & Machinery",
        AccountType.ASSET,
        parent_code="1500",
        account_subtype="fixed_asset",
    ),
    AccountTemplateSpec(
        "1590",
        "Accumulated Depreciation",
        AccountType.ASSET,
        is_contra=True,
        parent_code="1500",
        account_subtype="accumulated_depreciation",
    ),
    # Liabilities (2xxx)
    AccountTemplateSpec(
        "2000", "Liabilities", AccountType.LIABILITY, is_group=True, is_system=True
    ),
    AccountTemplateSpec(
        "2100",
        "Accounts Payable",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="accounts_payable",
        is_system=True,
    ),
    AccountTemplateSpec(
        "2150",
        "Goods Received Not Invoiced (GRNI)",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="grni",
        is_system=True,
    ),
    AccountTemplateSpec(
        "2200",
        "Accrued Liabilities",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="accrued_liability",
    ),
    AccountTemplateSpec(
        "2300",
        "Taxes Payable",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="tax_payable",
        is_system=True,
    ),
    AccountTemplateSpec(
        "2310",
        "Output CGST",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="output_cgst",
        is_system=True,
    ),
    AccountTemplateSpec(
        "2320",
        "Output SGST",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="output_sgst",
        is_system=True,
    ),
    AccountTemplateSpec(
        "2330",
        "Output IGST",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="output_igst",
        is_system=True,
    ),
    AccountTemplateSpec(
        "2341",
        "RCM Output CGST Payable (Reserved)",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="rcm_output_cgst",
        is_system=True,
        description="Reserved for future RCM posting (deferred pending CA review).",
    ),
    AccountTemplateSpec(
        "2342",
        "RCM Output SGST Payable (Reserved)",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="rcm_output_sgst",
        is_system=True,
        description="Reserved for future RCM posting (deferred pending CA review).",
    ),
    AccountTemplateSpec(
        "2343",
        "RCM Output IGST Payable (Reserved)",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="rcm_output_igst",
        is_system=True,
        description="Reserved for future RCM posting (deferred pending CA review).",
    ),
    AccountTemplateSpec(
        "2400",
        "Customer Deposits & Deferred Revenue",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="deferred_revenue",
    ),
    AccountTemplateSpec(
        "2410",
        "Customer Advances",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="customer_advances",
        is_system=True,
        description="Unallocated customer receipt liability (Phase 3D-3a).",
    ),
    AccountTemplateSpec(
        "2500",
        "Loans & Borrowings",
        AccountType.LIABILITY,
        parent_code="2000",
        account_subtype="loan",
    ),
    # Equity (3xxx)
    AccountTemplateSpec("3000", "Equity", AccountType.EQUITY, is_group=True, is_system=True),
    AccountTemplateSpec(
        "3100",
        "Owner Capital / Share Capital",
        AccountType.EQUITY,
        parent_code="3000",
        account_subtype="share_capital",
        is_system=True,
    ),
    AccountTemplateSpec(
        "3200",
        "Retained Earnings",
        AccountType.EQUITY,
        parent_code="3000",
        account_subtype="retained_earnings",
        is_system=True,
    ),
    AccountTemplateSpec(
        "3300",
        "Opening Balance Equity",
        AccountType.EQUITY,
        parent_code="3000",
        account_subtype="opening_balance_equity",
        is_system=True,
    ),
    # Revenue (4xxx)
    AccountTemplateSpec("4000", "Revenue", AccountType.REVENUE, is_group=True, is_system=True),
    AccountTemplateSpec(
        "4100",
        "Sales Revenue",
        AccountType.REVENUE,
        parent_code="4000",
        account_subtype="sales_revenue",
        is_system=True,
    ),
    AccountTemplateSpec(
        "4200",
        "Service Revenue",
        AccountType.REVENUE,
        parent_code="4000",
        account_subtype="service_revenue",
    ),
    AccountTemplateSpec(
        "4300",
        "Sales Discounts & Returns",
        AccountType.REVENUE,
        is_contra=True,
        parent_code="4000",
        account_subtype="sales_contra",
    ),
    AccountTemplateSpec(
        "4900",
        "Other Income",
        AccountType.REVENUE,
        parent_code="4000",
        account_subtype="other_income",
    ),
    AccountTemplateSpec(
        "4950",
        "Round-Off Income",
        AccountType.REVENUE,
        parent_code="4000",
        account_subtype="round_off_income",
        is_system=True,
    ),
    # Expenses (5xxx)
    AccountTemplateSpec("5000", "Expenses", AccountType.EXPENSE, is_group=True, is_system=True),
    AccountTemplateSpec(
        "5100",
        "Cost of Goods Sold",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="cogs",
        is_system=True,
    ),
    AccountTemplateSpec(
        "5150",
        "Purchase Price Variance",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="purchase_price_variance",
        is_system=True,
    ),
    AccountTemplateSpec(
        "5200",
        "Salaries & Wages",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="payroll",
    ),
    AccountTemplateSpec(
        "5300",
        "Rent & Facilities",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="operating_expense",
    ),
    AccountTemplateSpec(
        "5400",
        "Utilities & Communications",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="operating_expense",
    ),
    AccountTemplateSpec(
        "5500",
        "Software & Subscriptions",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="operating_expense",
    ),
    AccountTemplateSpec(
        "5600",
        "Inventory Adjustment Expense",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="inventory_adjustment",
        is_system=True,
    ),
    AccountTemplateSpec(
        "5650",
        "Ineligible / Blocked ITC Expense",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="blocked_itc_expense",
        is_system=True,
        description="Blocked input GST credit expense (Sec 17(5); CA review for capitalization).",
    ),
    AccountTemplateSpec(
        "5900",
        "Miscellaneous Expense",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="other_expense",
    ),
    AccountTemplateSpec(
        "5950",
        "Round-Off Expense",
        AccountType.EXPENSE,
        parent_code="5000",
        account_subtype="round_off_expense",
        is_system=True,
    ),
)
