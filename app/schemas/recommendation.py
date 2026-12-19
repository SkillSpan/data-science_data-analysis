from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


ItemType = Literal["project", "resource", "assessment", "role"]

SUPPORTED_ALGORITHM_VERSION = "recommendation-engine-v1"
SUPPORTED_CONFIGURATION_VERSION = "recommendation-config-v1"


class RecommendationLearnerSkill(BaseModel):
    """Represent one learner skill supplied by Laravel."""

    skill_id: int = Field(..., gt=0)
    level: float = Field(..., ge=0, le=5)


class RecommendationCareerRole(BaseModel):
    """Represent the learner's target career role context."""

    id: int = Field(..., gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=150)
    domain: str | None = Field(default=None, min_length=1, max_length=150)


class RecommendationLearner(BaseModel):
    """Represent only the learner data required for recommendation scoring."""

    user_id: int = Field(..., gt=0)
    student_profile_id: int | None = Field(default=None, gt=0)
    current_level: float | None = Field(default=None, ge=0, le=5)
    skills: list[RecommendationLearnerSkill] = Field(default_factory=list)
    target_career_role: RecommendationCareerRole | None = None
    interests: list[str] = Field(default_factory=list)
    availability: str | None = Field(default=None, min_length=1, max_length=100)
    preferred_work_type: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    @model_validator(mode="after")
    def validate_unique_skill_ids(self):
        skill_ids = [skill.skill_id for skill in self.skills]
        if len(skill_ids) != len(set(skill_ids)):
            raise ValueError(
                "Recommendation learner skills must not contain duplicate skill_id values."
            )
        return self


class RecommendationItemSkill(BaseModel):
    """Represent one skill required by a candidate item."""

    skill_id: int = Field(..., gt=0)
    skill_name: str | None = Field(default=None, min_length=1, max_length=100)
    minimum_level: float = Field(..., ge=0, le=5)
    is_critical: bool = False


class RecommendationItem(BaseModel):
    """Represent the common fields shared by every candidate item type."""

    id: int = Field(..., gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    eligible: bool = True
    status: Literal["active", "inactive", "archived"] = "active"
    available_from: datetime | None = None
    available_until: datetime | None = None
    domain: str | None = Field(default=None, min_length=1, max_length=150)
    category: str | None = Field(default=None, min_length=1, max_length=150)
    tags: list[str] = Field(default_factory=list)
    difficulty: float | None = Field(default=None, ge=0, le=5)
    required_skills: list[RecommendationItemSkill] = Field(default_factory=list)
    role_ids: list[int] = Field(default_factory=list)
    work_mode: str | None = Field(default=None, min_length=1, max_length=100)
    schedule: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_item_integrity(self):
        skill_ids = [skill.skill_id for skill in self.required_skills]
        if len(skill_ids) != len(set(skill_ids)):
            raise ValueError(
                "Recommendation item required_skills must not contain duplicate skill_id values."
            )

        if (
            self.available_from is not None
            and self.available_until is not None
            and self.available_until < self.available_from
        ):
            raise ValueError(
                "Recommendation item available_until must not be earlier than available_from."
            )

        return self


class RecommendationProjectItem(RecommendationItem):
    """Represent one eligible project candidate supplied by Laravel."""

    project_type: Literal["simulation", "company_sponsored"] | None = None
    organization_id: int | None = Field(default=None, gt=0)
    confidentiality: Literal["public", "restricted"] | None = None


class RecommendationResourceItem(RecommendationItem):
    """Represent one eligible learning resource candidate supplied by Laravel."""

    resource_type: Literal[
        "course",
        "article",
        "video",
        "documentation",
        "practice",
    ] | None = None
    estimated_hours: float | None = Field(default=None, gt=0)


class RecommendationAssessmentItem(RecommendationItem):
    """Represent one eligible assessment candidate supplied by Laravel."""

    assessment_type: Literal["baseline", "skill_check", "quiz"] | None = None
    estimated_minutes: int | None = Field(default=None, gt=0)


class RecommendationRoleItem(RecommendationItem):
    """Represent one eligible career role candidate supplied by Laravel."""

    role_family: str | None = Field(default=None, min_length=1, max_length=150)


class RecommendationCandidates(BaseModel):
    """Represent the eligible candidate lists supplied by Laravel per item type."""

    projects: list[RecommendationProjectItem] = Field(default_factory=list)
    resources: list[RecommendationResourceItem] = Field(default_factory=list)
    assessments: list[RecommendationAssessmentItem] = Field(default_factory=list)
    roles: list[RecommendationRoleItem] = Field(default_factory=list)


class RecommendationWeights(BaseModel):
    """Represent the configurable, versioned recommendation factor weights."""

    skill_match: float = Field(default=0.35, ge=0, le=1)
    career_relevance: float = Field(default=0.20, ge=0, le=1)
    interest_match: float = Field(default=0.10, ge=0, le=1)
    level_fit: float = Field(default=0.20, ge=0, le=1)
    availability_fit: float = Field(default=0.15, ge=0, le=1)

    @model_validator(mode="after")
    def validate_total_weight(self):
        total = (
            self.skill_match
            + self.career_relevance
            + self.interest_match
            + self.level_fit
            + self.availability_fit
        )
        if abs(total - 1.0) > 1e-9:
            raise ValueError("Recommendation scoring weights must total 1.0.")
        return self


class RecommendationDiversityOptions(BaseModel):
    """Represent deterministic diversity caps applied during result selection."""

    max_per_type: int | None = Field(default=3, ge=1, le=50)
    max_per_category: int | None = Field(default=2, ge=1, le=50)


class RecommendationOptions(BaseModel):
    """Represent request-level recommendation controls."""

    limit: int = Field(default=10, ge=1, le=50)
    minimum_score: float = Field(default=0.0, ge=0, le=100)
    diversity: RecommendationDiversityOptions = Field(
        default_factory=RecommendationDiversityOptions
    )


class RecommendationRequest(BaseModel):
    """Represent the Laravel-to-FastAPI multi-type recommendation payload."""

    request_id: str = Field(..., min_length=1, max_length=100)
    algorithm_version: str = Field(
        default=SUPPORTED_ALGORITHM_VERSION,
        min_length=1,
        max_length=100,
    )
    configuration_version: str = Field(
        default=SUPPORTED_CONFIGURATION_VERSION,
        min_length=1,
        max_length=100,
    )
    as_of: datetime | None = None
    learner: RecommendationLearner
    candidates: RecommendationCandidates = Field(
        default_factory=RecommendationCandidates
    )
    options: RecommendationOptions = Field(default_factory=RecommendationOptions)


class RecommendationConfiguration(BaseModel):
    """Represent the effective, versioned configuration used for a calculation."""

    algorithm_version: str
    configuration_version: str
    weights: RecommendationWeights
    optional_factor_fallback_score: float = Field(..., ge=0, le=100)
    diversity: RecommendationDiversityOptions
    limit: int = Field(..., ge=1, le=50)
    minimum_score: float = Field(..., ge=0, le=100)


class RecommendationMatchedSkill(BaseModel):
    """Represent one required skill the learner already meets."""

    skill_id: int = Field(..., gt=0)
    skill_name: str | None = None
    learner_level: float = Field(..., ge=0, le=5)
    required_level: float = Field(..., ge=0, le=5)


class RecommendationSkillGap(BaseModel):
    """Represent one required skill the learner does not yet meet."""

    skill_id: int = Field(..., gt=0)
    skill_name: str | None = None
    learner_level: float = Field(..., ge=0, le=5)
    required_level: float = Field(..., ge=0, le=5)
    gap: float = Field(..., gt=0, le=5)
    is_critical: bool


class RecommendationScoreComponent(BaseModel):
    """Show the factor score and its weighted contribution to the total."""

    score: float = Field(..., ge=0, le=100)
    weight: float = Field(..., ge=0, le=1)
    contribution: float = Field(..., ge=0, le=100)
    applicable: bool


class RecommendationScoreComponents(BaseModel):
    skill_match: RecommendationScoreComponent
    career_relevance: RecommendationScoreComponent
    interest_match: RecommendationScoreComponent
    level_fit: RecommendationScoreComponent
    availability_fit: RecommendationScoreComponent


class RecommendationResult(BaseModel):
    """Represent one ranked, explainable recommendation result."""

    item_id: int = Field(..., gt=0)
    item_type: ItemType
    rank: int = Field(..., ge=1)
    score: float = Field(..., ge=0, le=100)
    reasons: list[str] = Field(default_factory=list)
    matched_skills: list[RecommendationMatchedSkill] = Field(default_factory=list)
    gaps: list[RecommendationSkillGap] = Field(default_factory=list)
    limiting_factors: list[str] = Field(default_factory=list)
    score_components: RecommendationScoreComponents


class RecommendationNoResultReason(BaseModel):
    """Represent one deterministic reason why no recommendations were returned."""

    code: str
    message: str


class RecommendationSuggestedStep(BaseModel):
    """Represent one actionable step when no recommendations are available."""

    code: str
    message: str


class RecommendationNoResults(BaseModel):
    """Represent the empty-result explanation payload."""

    reasons: list[RecommendationNoResultReason] = Field(default_factory=list)
    suggested_steps: list[RecommendationSuggestedStep] = Field(default_factory=list)


class RecommendationDiagnostics(BaseModel):
    """Represent deterministic candidate processing counters."""

    received: int = Field(..., ge=0)
    excluded_ineligible: int = Field(..., ge=0)
    excluded_invalid: int = Field(..., ge=0)
    scored: int = Field(..., ge=0)
    returned: int = Field(..., ge=0)


class RecommendationResponse(BaseModel):
    """Represent the deterministic multi-type recommendation API response."""

    request_id: str = Field(..., min_length=1, max_length=100)
    algorithm_version: str
    configuration_version: str
    computed_at: datetime
    configuration: RecommendationConfiguration
    results: list[RecommendationResult] = Field(default_factory=list)
    no_results: RecommendationNoResults | None = None
    diagnostics: RecommendationDiagnostics
