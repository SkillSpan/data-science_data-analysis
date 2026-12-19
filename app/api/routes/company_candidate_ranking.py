"""Service-to-service company candidate ranking endpoint."""

from fastapi import APIRouter, HTTPException, status

from app.schemas.company_candidate_ranking import (
    CompanyCandidateRankingRequest,
    CompanyCandidateRankingResponse,
)
from app.services.company_candidate_ranking_service import RankingError, rank_company_candidates


router = APIRouter(prefix="/api/v1/company-candidate-ranking", tags=["Company Candidate Ranking"])


@router.post(
    "",
    response_model=CompanyCandidateRankingResponse,
    summary="Rank consented candidates using job-relevant evidence",
)
def rank_company_candidates_endpoint(
    request: CompanyCandidateRankingRequest,
) -> CompanyCandidateRankingResponse:
    try:
        result = rank_company_candidates(request)
    except RankingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    return CompanyCandidateRankingResponse.model_validate(result)
