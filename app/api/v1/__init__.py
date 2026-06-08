from fastapi import APIRouter

from app.api.v1 import auth, cloud_accounts, costs, alerts, forecast, recommendations, budgets, reports

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(cloud_accounts.router)
api_router.include_router(costs.router)
api_router.include_router(alerts.router)
api_router.include_router(forecast.router)
api_router.include_router(recommendations.router)
api_router.include_router(budgets.router)
api_router.include_router(reports.router)
