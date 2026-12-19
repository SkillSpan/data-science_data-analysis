from dataclasses import dataclass
from datetime import datetime, timezone

from app.schemas.recommendation import (
    SUPPORTED_ALGORITHM_VERSION,
    SUPPORTED_CONFIGURATION_VERSION,
    RecommendationConfiguration,
    RecommendationDiversityOptions,
    RecommendationLearner,
    RecommendationNoResultReason,
    RecommendationNoResults,
    RecommendationOptions,
    RecommendationRequest,
    RecommendationSuggestedStep,
    RecommendationWeights,
)


ALGORITHM_VERSION = SUPPORTED_ALGORITHM_VERSION
CONFIGURATION_VERSION = SUPPORTED_CONFIGURATION_VERSION

OPTIONAL_FACTOR_FALLBACK_SCORE = 50.0

ITEM_TYPE_ORDER = {
    "project": 0,
    "resource": 1,
    "assessment": 2,
    "role": 3,
}


class RecommendationError(ValueError):
    """Represent a deterministic recommendation validation error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class _LearnerContext:
    skill_levels: dict[int, float]
    current_level: float | None
    target_role_id: int | None
    target_role_title: str | None
    target_role_domain: str | None
    interests: frozenset[str]
    availability: str | None
    preferred_work_type: str | None


def _normalize(value: str | None) -> str | None:
    if value is None:
        return None

    normalized = value.strip().lower()
    return normalized or None


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _skill_label(skill_id: int, skill_name: str | None) -> str:
    if skill_name:
        return skill_name

    return f"skill {skill_id}"


def _build_learner_context(learner: RecommendationLearner) -> _LearnerContext:
    skill_levels = {
        skill.skill_id: float(skill.level)
        for skill in learner.skills
    }

    if learner.current_level is not None:
        current_level = float(learner.current_level)
    elif skill_levels:
        ordered_levels = [
            skill_levels[skill_id]
            for skill_id in sorted(skill_levels)
        ]
        current_level = sum(ordered_levels) / len(ordered_levels)
    else:
        current_level = None

    target_role = learner.target_career_role

    interests = frozenset(
        normalized
        for normalized in (_normalize(interest) for interest in learner.interests)
        if normalized is not None
    )

    return _LearnerContext(
        skill_levels=skill_levels,
        current_level=current_level,
        target_role_id=target_role.id if target_role else None,
        target_role_title=target_role.title if target_role else None,
        target_role_domain=(
            _normalize(target_role.domain) if target_role else None
        ),
        interests=interests,
        availability=_normalize(learner.availability),
        preferred_work_type=_normalize(learner.preferred_work_type),
    )


def _validate_request(request: RecommendationRequest) -> None:
    if request.algorithm_version != ALGORITHM_VERSION:
        raise RecommendationError(
            "UNSUPPORTED_ALGORITHM_VERSION",
            f"Unsupported recommendation algorithm_version: {request.algorithm_version}.",
        )

    if request.configuration_version != CONFIGURATION_VERSION:
        raise RecommendationError(
            "UNSUPPORTED_CONFIGURATION_VERSION",
            f"Unsupported recommendation configuration_version: {request.configuration_version}.",
        )

    candidate_groups = (
        ("project", request.candidates.projects),
        ("resource", request.candidates.resources),
        ("assessment", request.candidates.assessments),
        ("role", request.candidates.roles),
    )

    for item_type, items in candidate_groups:
        item_ids = [item.id for item in items]
        if len(item_ids) != len(set(item_ids)):
            raise RecommendationError(
                "DUPLICATE_ITEM_ID",
                f"Recommendation candidates must not contain duplicate {item_type} id values.",
            )


def _item_validity(item, as_of: datetime) -> str:
    """Classify one candidate as eligible, invalid, or eligible and valid."""

    if not item.eligible or item.status != "active":
        return "ineligible"

    if (
        item.available_from is not None
        and as_of < _to_utc(item.available_from)
    ):
        return "invalid"

    if (
        item.available_until is not None
        and as_of > _to_utc(item.available_until)
    ):
        return "invalid"

    return "ok"


def _evaluate_skill_match(
    item,
    context: _LearnerContext,
    fallback_score: float,
) -> dict[str, object]:
    required_skills = sorted(
        item.required_skills,
        key=lambda skill: skill.skill_id,
    )

    if not required_skills:
        return {
            "score": fallback_score,
            "applicable": False,
            "matched": [],
            "gaps": [],
            "active_count": 0,
        }

    weighted_ratio_total = 0.0
    weight_total = 0.0
    matched: list[dict[str, object]] = []
    gaps: list[dict[str, object]] = []

    for requirement in required_skills:
        learner_level = context.skill_levels.get(requirement.skill_id, 0.0)
        minimum_level = float(requirement.minimum_level)

        if minimum_level <= 0:
            match_ratio = 1.0
        else:
            match_ratio = min(learner_level / minimum_level, 1.0)

        weight = 2.0 if requirement.is_critical else 1.0
        weighted_ratio_total += weight * match_ratio
        weight_total += weight

        if minimum_level <= 0:
            continue

        skill_entry = {
            "skill_id": requirement.skill_id,
            "skill_name": requirement.skill_name,
            "learner_level": round(learner_level, 2),
            "required_level": round(minimum_level, 2),
        }

        if learner_level >= minimum_level:
            matched.append(skill_entry)
        else:
            gaps.append(
                {
                    **skill_entry,
                    "gap": round(minimum_level - learner_level, 2),
                    "is_critical": bool(requirement.is_critical),
                }
            )

    score = round(100.0 * weighted_ratio_total / weight_total, 2)

    return {
        "score": score,
        "applicable": True,
        "matched": matched,
        "gaps": gaps,
        "active_count": len(matched) + len(gaps),
    }


def _evaluate_career_relevance(
    item,
    item_type: str,
    context: _LearnerContext,
    fallback_score: float,
) -> dict[str, object]:
    if context.target_role_id is None:
        return {"score": fallback_score, "applicable": False, "status": "fallback"}

    role_ids = set(item.role_ids)
    if item_type == "role":
        role_ids.add(item.id)

    if context.target_role_id in role_ids:
        return {"score": 100.0, "applicable": True, "status": "matched"}

    item_domain = _normalize(item.domain)

    if (
        context.target_role_domain is not None
        and item_domain is not None
        and context.target_role_domain == item_domain
    ):
        return {"score": 70.0, "applicable": True, "status": "domain"}

    if role_ids or (
        context.target_role_domain is not None and item_domain is not None
    ):
        return {"score": 20.0, "applicable": True, "status": "mismatched"}

    return {"score": fallback_score, "applicable": False, "status": "fallback"}


def _evaluate_interest_match(
    item,
    context: _LearnerContext,
    fallback_score: float,
) -> dict[str, object]:
    tags = sorted(
        {
            normalized
            for normalized in (_normalize(tag) for tag in item.tags)
            if normalized is not None
        }
    )

    if not tags or not context.interests:
        return {
            "score": fallback_score,
            "applicable": False,
            "matched_tags": [],
        }

    matched_tags = [tag for tag in tags if tag in context.interests]
    score = round(100.0 * len(matched_tags) / len(tags), 2)

    return {
        "score": score,
        "applicable": True,
        "matched_tags": matched_tags,
    }


def _evaluate_level_fit(
    item,
    context: _LearnerContext,
    fallback_score: float,
) -> dict[str, object]:
    if item.difficulty is None or context.current_level is None:
        return {"score": fallback_score, "applicable": False}

    distance = abs(float(item.difficulty) - context.current_level)
    score = round(max(0.0, 100.0 - 25.0 * distance), 2)

    return {
        "score": score,
        "applicable": True,
        "direction": (
            "above"
            if float(item.difficulty) > context.current_level
            else "below"
        ),
    }


def _evaluate_availability_fit(
    item,
    context: _LearnerContext,
    fallback_score: float,
) -> dict[str, object]:
    comparisons: list[bool] = []

    if context.preferred_work_type is not None and item.work_mode is not None:
        comparisons.append(
            context.preferred_work_type == _normalize(item.work_mode)
        )

    if context.availability is not None and item.schedule is not None:
        comparisons.append(
            context.availability == _normalize(item.schedule)
        )

    if not comparisons:
        return {"score": fallback_score, "applicable": False}

    score = round(100.0 * sum(comparisons) / len(comparisons), 2)

    return {"score": score, "applicable": True}


def _build_reasons_and_limits(
    item,
    item_type: str,
    context: _LearnerContext,
    skill_result: dict[str, object],
    career_result: dict[str, object],
    interest_result: dict[str, object],
    level_result: dict[str, object],
    availability_result: dict[str, object],
) -> tuple[list[str], list[str]]:
    reasons: list[str] = []
    limiting_factors: list[str] = []

    matched = skill_result["matched"]
    gaps = skill_result["gaps"]
    active_count = int(skill_result["active_count"])

    if active_count > 0:
        if matched:
            reasons.append(
                f"Matches {len(matched)} of {active_count} required skills."
            )
        elif skill_result["applicable"] and not gaps:
            reasons.append("Meets all required skills.")

    if career_result["status"] == "matched":
        role_label = context.target_role_title or f"role {context.target_role_id}"
        reasons.append(f"Aligned with your target career role: {role_label}.")
    elif career_result["status"] == "domain":
        reasons.append("Related to your target career role domain.")
    elif career_result["status"] == "mismatched":
        limiting_factors.append(
            "Limited alignment with your target career role."
        )

    if interest_result["applicable"]:
        matched_tags = interest_result["matched_tags"]
        interest_score = float(interest_result["score"])
        if interest_score >= 80.0 and matched_tags:
            reasons.append(
                f"Matches your interests: {', '.join(matched_tags)}."
            )
        elif interest_score <= 0.0:
            limiting_factors.append("Does not match your listed interests.")

    if level_result["applicable"]:
        level_score = float(level_result["score"])
        if level_score >= 80.0:
            reasons.append("Difficulty fits your current skill level.")
        elif level_score < 60.0:
            direction = level_result["direction"]
            limiting_factors.append(
                f"Difficulty is {direction} your current skill level."
            )

    if availability_result["applicable"]:
        availability_score = float(availability_result["score"])
        if availability_score >= 100.0:
            reasons.append("Fits your availability and preferred work mode.")
        else:
            limiting_factors.append(
                "Does not fully match your availability or preferred work mode."
            )

    for gap in gaps:
        label = _skill_label(gap["skill_id"], gap["skill_name"])
        learner_level = float(gap["learner_level"])
        required_level = float(gap["required_level"])

        if gap["learner_level"] == 0.0 and gap["skill_id"] not in context.skill_levels:
            prefix = "Missing critical skill" if gap["is_critical"] else "Missing skill"
            limiting_factors.append(f"{prefix}: {label}.")
        else:
            limiting_factors.append(
                f"Skill gap in {label}: level {learner_level:g} of {required_level:g} required."
            )

    if not reasons:
        reasons.append("Eligible candidate selected by overall fit.")

    return reasons, limiting_factors


def _score_item(
    item,
    item_type: str,
    context: _LearnerContext,
    weights: RecommendationWeights,
    fallback_score: float,
) -> dict[str, object]:
    skill_result = _evaluate_skill_match(item, context, fallback_score)
    career_result = _evaluate_career_relevance(
        item,
        item_type,
        context,
        fallback_score,
    )
    interest_result = _evaluate_interest_match(item, context, fallback_score)
    level_result = _evaluate_level_fit(item, context, fallback_score)
    availability_result = _evaluate_availability_fit(
        item,
        context,
        fallback_score,
    )

    score = round(
        weights.skill_match * float(skill_result["score"])
        + weights.career_relevance * float(career_result["score"])
        + weights.interest_match * float(interest_result["score"])
        + weights.level_fit * float(level_result["score"])
        + weights.availability_fit * float(availability_result["score"]),
        2,
    )

    factor_results = {
        "skill_match": skill_result,
        "career_relevance": career_result,
        "interest_match": interest_result,
        "level_fit": level_result,
        "availability_fit": availability_result,
    }
    score_components = {
        name: {
            "score": float(result["score"]),
            "weight": float(getattr(weights, name)),
            "contribution": round(float(result["score"]) * float(getattr(weights, name)), 4),
            "applicable": bool(result["applicable"]),
        }
        for name, result in factor_results.items()
    }

    reasons, limiting_factors = _build_reasons_and_limits(
        item,
        item_type,
        context,
        skill_result,
        career_result,
        interest_result,
        level_result,
        availability_result,
    )

    category = (
        _normalize(item.category)
        or _normalize(item.domain)
        or item_type
    )

    return {
        "item_id": item.id,
        "item_type": item_type,
        "category": category,
        "score": score,
        "reasons": reasons,
        "matched_skills": skill_result["matched"],
        "gaps": skill_result["gaps"],
        "limiting_factors": limiting_factors,
        "score_components": score_components,
    }


def _sort_key(candidate: dict[str, object]) -> tuple[float, int, int]:
    return (
        -float(candidate["score"]),
        ITEM_TYPE_ORDER[str(candidate["item_type"])],
        int(candidate["item_id"]),
    )


def _select_diverse(
    ranked: list[dict[str, object]],
    options: RecommendationOptions,
) -> list[dict[str, object]]:
    diversity: RecommendationDiversityOptions = options.diversity
    max_per_type = diversity.max_per_type
    max_per_category = diversity.max_per_category

    selected: list[dict[str, object]] = []
    deferred: list[dict[str, object]] = []
    type_counts: dict[str, int] = {}
    category_counts: dict[str, int] = {}

    for candidate in ranked:
        if len(selected) >= options.limit:
            break

        item_type = str(candidate["item_type"])
        category = str(candidate["category"])

        type_blocked = (
            max_per_type is not None
            and type_counts.get(item_type, 0) >= max_per_type
        )
        category_blocked = (
            max_per_category is not None
            and category_counts.get(category, 0) >= max_per_category
        )

        if type_blocked or category_blocked:
            deferred.append(candidate)
            continue

        selected.append(candidate)
        type_counts[item_type] = type_counts.get(item_type, 0) + 1
        category_counts[category] = category_counts.get(category, 0) + 1

    if len(selected) < options.limit:
        for candidate in deferred:
            if len(selected) >= options.limit:
                break
            selected.append(candidate)

    return sorted(selected, key=_sort_key)


def _build_no_results(
    received: int,
    excluded_ineligible: int,
    excluded_invalid: int,
    scored: int,
) -> RecommendationNoResults:
    reasons: list[RecommendationNoResultReason] = []
    suggested_steps: list[RecommendationSuggestedStep] = []

    if received == 0:
        reasons.append(
            RecommendationNoResultReason(
                code="NO_CANDIDATES",
                message="No candidate items were provided for recommendation.",
            )
        )
        suggested_steps.append(
            RecommendationSuggestedStep(
                code="PROVIDE_ELIGIBLE_CANDIDATES",
                message=(
                    "Provide eligible projects, resources, assessments, or roles "
                    "before requesting recommendations."
                ),
            )
        )
        return RecommendationNoResults(
            reasons=reasons,
            suggested_steps=suggested_steps,
        )

    if scored == 0:
        if excluded_invalid > 0 and excluded_ineligible == 0:
            reasons.append(
                RecommendationNoResultReason(
                    code="ALL_CANDIDATES_INVALID",
                    message="All candidate items are outside their availability window.",
                )
            )
            suggested_steps.append(
                RecommendationSuggestedStep(
                    code="REVIEW_CANDIDATE_VALIDITY",
                    message=(
                        "Check available_from and available_until dates for the "
                        "submitted items."
                    ),
                )
            )
        elif excluded_ineligible > 0 and excluded_invalid == 0:
            reasons.append(
                RecommendationNoResultReason(
                    code="ALL_CANDIDATES_INELIGIBLE",
                    message="All candidate items are ineligible or inactive.",
                )
            )
            suggested_steps.append(
                RecommendationSuggestedStep(
                    code="REVIEW_CANDIDATE_ELIGIBILITY",
                    message=(
                        "Review eligibility flags and item statuses before "
                        "requesting recommendations."
                    ),
                )
            )
        else:
            reasons.append(
                RecommendationNoResultReason(
                    code="ALL_CANDIDATES_EXCLUDED",
                    message=(
                        "All candidate items were excluded by eligibility or "
                        "validity checks."
                    ),
                )
            )
            suggested_steps.append(
                RecommendationSuggestedStep(
                    code="REVIEW_CANDIDATE_ELIGIBILITY_AND_VALIDITY",
                    message=(
                        "Review eligibility flags, item statuses, and availability "
                        "windows before requesting recommendations."
                    ),
                )
            )

        return RecommendationNoResults(
            reasons=reasons,
            suggested_steps=suggested_steps,
        )

    reasons.append(
        RecommendationNoResultReason(
            code="NO_CANDIDATES_ABOVE_MINIMUM_SCORE",
            message="No eligible candidate reached the minimum score threshold.",
        )
    )
    suggested_steps.append(
        RecommendationSuggestedStep(
            code="IMPROVE_OR_LOWER_THRESHOLD",
            message=(
                "Add more learner skills or interests, or lower the minimum "
                "score threshold."
            ),
        )
    )

    return RecommendationNoResults(
        reasons=reasons,
        suggested_steps=suggested_steps,
    )


def generate_recommendations(
    request: RecommendationRequest,
    weights: RecommendationWeights | None = None,
) -> dict[str, object]:
    """Generate deterministic, explainable, diverse multi-type recommendations."""

    _validate_request(request)

    effective_weights = weights or RecommendationWeights()
    options = request.options
    fallback_score = OPTIONAL_FACTOR_FALLBACK_SCORE

    computed_at = (
        _to_utc(request.as_of)
        if request.as_of is not None
        else datetime.now(timezone.utc)
    )

    context = _build_learner_context(request.learner)

    candidate_groups = (
        ("project", request.candidates.projects),
        ("resource", request.candidates.resources),
        ("assessment", request.candidates.assessments),
        ("role", request.candidates.roles),
    )

    received = 0
    excluded_ineligible = 0
    excluded_invalid = 0
    scored_candidates: list[dict[str, object]] = []

    for item_type, items in candidate_groups:
        for item in items:
            received += 1

            validity = _item_validity(item, computed_at)
            if validity == "ineligible":
                excluded_ineligible += 1
                continue
            if validity == "invalid":
                excluded_invalid += 1
                continue

            scored_candidates.append(
                _score_item(
                    item,
                    item_type,
                    context,
                    effective_weights,
                    fallback_score,
                )
            )

    scored_total = len(scored_candidates)

    scored_candidates = [
        candidate
        for candidate in scored_candidates
        if float(candidate["score"]) >= options.minimum_score
    ]

    ranked = sorted(scored_candidates, key=_sort_key)
    selected = _select_diverse(ranked, options)

    results: list[dict[str, object]] = []
    for rank, candidate in enumerate(selected, start=1):
        results.append(
            {
                "item_id": candidate["item_id"],
                "item_type": candidate["item_type"],
                "rank": rank,
                "score": candidate["score"],
                "reasons": candidate["reasons"],
                "matched_skills": candidate["matched_skills"],
                "gaps": candidate["gaps"],
                "limiting_factors": candidate["limiting_factors"],
                "score_components": candidate["score_components"],
            }
        )

    no_results = None
    if not results:
        no_results = _build_no_results(
            received=received,
            excluded_ineligible=excluded_ineligible,
            excluded_invalid=excluded_invalid,
            scored=scored_total,
        )

    configuration = RecommendationConfiguration(
        algorithm_version=ALGORITHM_VERSION,
        configuration_version=CONFIGURATION_VERSION,
        weights=effective_weights,
        optional_factor_fallback_score=fallback_score,
        diversity=options.diversity,
        limit=options.limit,
        minimum_score=options.minimum_score,
    )

    return {
        "request_id": request.request_id,
        "algorithm_version": ALGORITHM_VERSION,
        "configuration_version": CONFIGURATION_VERSION,
        "computed_at": computed_at,
        "configuration": configuration.model_dump(),
        "results": results,
        "no_results": no_results.model_dump() if no_results is not None else None,
        "diagnostics": {
            "received": received,
            "excluded_ineligible": excluded_ineligible,
            "excluded_invalid": excluded_invalid,
            "scored": scored_total,
            "returned": len(results),
        },
    }
