from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter()


@router.get("/")
def read_root() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)
