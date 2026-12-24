from fastapi import APIRouter, Depends

from app.security.api_key import require_api_key


router = APIRouter(
    prefix="/api/v1/access",
    tags=["Access Control"],
    dependencies=[Depends(require_api_key)],
)


@router.get("/session")
def get_access_session(role: str = Depends(require_api_key)):
    can_operate = role in {"admin", "operator"}
    return {
        "role": role,
        "can_read": True,
        "can_operate": can_operate,
    }
