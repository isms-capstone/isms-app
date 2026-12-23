from fastapi import APIRouter

from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.admin_users import router as admin_users_router
from app.api.v1.endpoints.teams import router as teams_router
from app.api.v1.endpoints.roles import router as roles_router
from app.api.v1.endpoints.assets import router as assets_router
from app.api.v1.endpoints.me import router as me_router
from app.api.v1.endpoints.master_data import router as master_data_router, selection_router as master_data_selection_router
from app.api.v1.endpoints.sla import router as sla_router
from app.api.v1.endpoints.automation_rules import router as automation_rules_router


api_router = APIRouter()


api_router.include_router(
    auth_router,
    prefix="/auth",
    tags=["Authentication"],
)

api_router.include_router(
    admin_users_router,
)

api_router.include_router(
    teams_router,
    prefix="/teams",
    tags=["Teams Management"],
)

api_router.include_router(
    roles_router,
    prefix="/roles",
    tags=["Roles Management"],
)

api_router.include_router(
    assets_router,
    prefix="/assets",
    tags=["Asset Management"],
)

api_router.include_router(
    me_router
)
api_router.include_router(master_data_router)
api_router.include_router(master_data_selection_router)
api_router.include_router(sla_router)

from app.api.v1.endpoints.customers import router as customers_router
from app.api.v1.endpoints.products import router as products_router
from app.api.v1.endpoints.customer_context import router as customer_context_router
from app.api.v1.endpoints.registry import router as registry_router
api_router.include_router(customers_router, prefix="/customers", tags=["Customer Registry"])
api_router.include_router(products_router, tags=["Product Registry"])
api_router.include_router(customer_context_router, prefix="/customers", tags=["Customer Context"])
api_router.include_router(registry_router, tags=["Registry Integration"])
from app.api.v1.endpoints.product_configuration import router as product_configuration_router
api_router.include_router(product_configuration_router, tags=["Product Configuration"])

from app.api.v1.endpoints.tickets import router as tickets_router
api_router.include_router(tickets_router, tags=["Case Capture"])

from app.api.v1.endpoints.customer_cases import router as customer_cases_router
api_router.include_router(customer_cases_router, tags=["Customer Cases"])
api_router.include_router(automation_rules_router)

from app.api.v1.endpoints.routing import router as routing_router
api_router.include_router(routing_router, tags=["Escalation & Routing"])
from app.api.v1.endpoints.sim_support import router as sim_support_router
api_router.include_router(sim_support_router, tags=['Similarity Integration'])
from app.api.v1.endpoints.work_category import router as work_category_router
api_router.include_router(work_category_router, tags=['Work Log and Categorization'])

from app.api.v1.endpoints.portal import router as portal_router
api_router.include_router(portal_router)
from app.api.v1.endpoints.case_search import router as case_search_router
api_router.include_router(case_search_router, tags=['Case Search and Export'])

from app.api.v1.endpoints.case_queue import router as case_queue_router
api_router.include_router(case_queue_router)
from app.api.v1.endpoints.portal_self_service import router as portal_self_service_router
api_router.include_router(portal_self_service_router)

from app.api.v1.endpoints.adoption import router as adoption_router
api_router.include_router(adoption_router)
from app.api.v1.endpoints.line_integration import router as line_integration_router
api_router.include_router(line_integration_router)
from app.api.v1.endpoints.line_features import router as line_features_router
api_router.include_router(line_features_router)
