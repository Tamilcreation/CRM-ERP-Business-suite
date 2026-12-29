"""Top-level v1 API router aggregating domain module routers."""

from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.modules.aging.router import router as aging_router
from app.modules.ap.router import router as ap_router
from app.modules.ar.router import router as ar_router
from app.modules.audit.router import router as audit_router
from app.modules.authentication.router import router as auth_router
from app.modules.crm.reports.router import router as crm_reports_router
from app.modules.crm.router import router as crm_router
from app.modules.finance.router import router as finance_router
from app.modules.inventory.router import router as inventory_router
from app.modules.inventory_gl.router import router as inventory_gl_router
from app.modules.organizations.router import router as organizations_router
from app.modules.payments.router import router as payments_router
from app.modules.procurement.router import router as procurement_router
from app.modules.rbac.router import (
    permissions_router,
    role_assignments_router,
    roles_router,
)
from app.modules.sales.router import router as sales_router
from app.modules.users.router import (
    invitations_router,
    memberships_router,
    users_router,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(organizations_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(memberships_router)
api_v1_router.include_router(invitations_router)
api_v1_router.include_router(permissions_router)
api_v1_router.include_router(roles_router)
api_v1_router.include_router(role_assignments_router)
api_v1_router.include_router(audit_router)
api_v1_router.include_router(crm_router)
api_v1_router.include_router(crm_reports_router)
api_v1_router.include_router(sales_router)
api_v1_router.include_router(inventory_router)
api_v1_router.include_router(procurement_router)
api_v1_router.include_router(finance_router)
api_v1_router.include_router(ar_router)
api_v1_router.include_router(ap_router)
api_v1_router.include_router(inventory_gl_router)
api_v1_router.include_router(payments_router)
api_v1_router.include_router(aging_router)
