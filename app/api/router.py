from fastapi import APIRouter

from app.api.routes import auth, health, projects, root, views

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(projects.router)
api_router.include_router(views.router)
api_router.include_router(root.router)
api_router.include_router(health.router)
