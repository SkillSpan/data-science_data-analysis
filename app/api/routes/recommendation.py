from fastapi import APIRouter, HTTPException, status

from app.schemas.recommendation import (
    RecommendationRequest,
    RecommendationResponse,
)
from app.services.recommendation_service import (
    RecommendationError,
    generate_recommendations,
)


router = APIRouter(
    prefix="/api/v1/recommendations",
    tags=["Recommendations"],
)


@router.post(
    "",
    response_model=RecommendationResponse,
    summary="Generate multi-type learner recommendations",
    description=(
        "Generate deterministic, explainable, diverse learner recommendations "
        "from Laravel-provided eligible project, resource, assessment, and role "
        "candidates."
    ),
)
def generate_recommendations_endpoint(
    request: RecommendationRequest,
) -> RecommendationResponse:
    """Generate ranked multi-type recommendations for one learner."""

    try:
        result = generate_recommendations(request)
    except RecommendationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": exc.code,
                "message": str(exc),
            },
        ) from exc

    return RecommendationResponse.model_validate(result)
