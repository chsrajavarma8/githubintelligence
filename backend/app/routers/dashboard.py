"""Home dashboard endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from ..services import intelligence, stats

router = APIRouter(prefix="/api/dashboard")


@router.get("/overview")
def overview() -> dict:
    return stats.overview()


@router.get("/contributions")
def contributions(year: int | None = None) -> dict:
    return stats.contributions(year)


@router.get("/repos")
def repo_overview() -> dict:
    return stats.repo_overview()


@router.get("/health")
def health(repo_id: int | None = None) -> dict:
    """Overall health, or one repository's health with ?repo_id=."""
    return stats.health_overview(repo_id)


@router.get("/attention")
def attention() -> dict:
    return intelligence.attention_data()


@router.get("/insights")
def insights() -> dict:
    return {"insights": intelligence.latest_insights()}


@router.post("/insights")
async def generate_insights() -> dict:
    return {"insights": await intelligence.generate_insights("manual")}
