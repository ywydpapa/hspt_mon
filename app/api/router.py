from fastapi import APIRouter

from app.api.routes import auth, geocode, health, maintenance, projects, root, switchboards, telemetry, users, views

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(projects.router)
api_router.include_router(switchboards.router)
api_router.include_router(telemetry.router)
api_router.include_router(maintenance.router)
api_router.include_router(users.router)
api_router.include_router(geocode.router)
api_router.include_router(views.router)
api_router.include_router(root.router)
api_router.include_router(health.router)
