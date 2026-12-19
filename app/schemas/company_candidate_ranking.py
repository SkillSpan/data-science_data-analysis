"""Purpose-limited contract for ranking consented company candidates."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


ALGORITHM_VERSION = "company-candidate-ranking-v1"
CONFIGURATION_VERSION = "company-candidate-ranking-config-v1"
SECTIONS = Literal["profile", "skill", "project", "evaluation", "achievement"]


class JobSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: int = Field(..., gt=0)
    skill_name: str | None = Field(default=None, max_length=100)
    minimum_level: float = Field(..., ge=0, le=5)
    is_critical: bool = False


class CompanyJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: int | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, max_length=200)
    domain: str | None = Field(default=None, max_length=150)
    required_skills: list[JobSkill] = Field(default_factory=list)
    work_mode: str | None = Field(default=None, max_length=100)
    schedule: str | None = Field(default=None, max_length=100)
    min_verified_projects: int = Field(default=1, ge=0, le=20)

    @model_validator(mode="after")
    def unique_skills(self):
        ids = [skill.skill_id for skill in self.required_skills]
        if len(ids) != len(set(ids)):
            raise ValueError("Job required_skills must have unique skill_id values.")
        return self


class CandidateSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: int = Field(..., gt=0)
    level: float = Field(..., ge=0, le=5)
    verified: bool
    evidence_count: int = Field(default=0, ge=0)


class CandidateProjectEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: int = Field(..., gt=0)
    domain: str | None = Field(default=None, max_length=150)
    verified: bool


class CompanyCandidate(BaseModel):
    """Contains only identifiers and job-relevant evidence already permitted by Laravel."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: int = Field(..., gt=0)
    consent_confirmed: Literal[True]
    permitted_sections: list[SECTIONS] = Field(..., min_length=1)
    eligible: bool = True
    skills: list[CandidateSkill] = Field(default_factory=list)
    projects: list[CandidateProjectEvidence] = Field(default_factory=list)
    readiness_score: float | None = Field(default=None, ge=0, le=100)
    availability: str | None = Field(default=None, max_length=100)
    preferred_work_type: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def permitted_evidence_only(self):
        sections = set(self.permitted_sections)
        if "profile" not in sections:
            raise ValueError("Candidates must consent to profile discovery.")
        if self.skills and "skill" not in sections:
            raise ValueError("Skill evidence was supplied without skill visibility.")
        if self.projects and "project" not in sections:
            raise ValueError("Project evidence was supplied without project visibility.")
        if self.readiness_score is not None and "evaluation" not in sections:
            raise ValueError("Readiness evidence was supplied without evaluation visibility.")
        skill_ids = [skill.skill_id for skill in self.skills]
        project_ids = [project.project_id for project in self.projects]
        if len(skill_ids) != len(set(skill_ids)) or len(project_ids) != len(set(project_ids)):
            raise ValueError("Candidate evidence identifiers must be unique.")
        return self


class RankingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=100)
    minimum_score: float = Field(default=0, ge=0, le=100)


class CompanyCandidateRankingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(..., min_length=1, max_length=100)
    algorithm_version: str = ALGORITHM_VERSION
    configuration_version: str = CONFIGURATION_VERSION
    as_of: datetime | None = None
    organization_id: int = Field(..., gt=0)
    job: CompanyJob
    candidates: list[CompanyCandidate] = Field(default_factory=list, max_length=1000)
    options: RankingOptions = Field(default_factory=RankingOptions)


class RankingScoreComponent(BaseModel):
    score: float = Field(..., ge=0, le=100)
    weight: float = Field(..., ge=0, le=1)
    contribution: float = Field(..., ge=0, le=100)
    applicable: bool


class RankingScoreComponents(BaseModel):
    skill_match: RankingScoreComponent
    verified_projects: RankingScoreComponent
    readiness: RankingScoreComponent
    availability_fit: RankingScoreComponent


class RankedCandidate(BaseModel):
    candidate_id: int = Field(..., gt=0)
    rank: int = Field(..., ge=1)
    score: float = Field(..., ge=0, le=100)
    reasons: list[str]
    limiting_factors: list[str]
    matched_skills: list[dict[str, object]]
    gaps: list[dict[str, object]]
    verified_project_count: int | None = Field(default=None, ge=0)
    score_components: RankingScoreComponents


class RankingNoResults(BaseModel):
    reasons: list[dict[str, str]]
    suggested_steps: list[dict[str, str]]


class RankingDiagnostics(BaseModel):
    received: int = Field(..., ge=0)
    excluded_ineligible: int = Field(..., ge=0)
    scored: int = Field(..., ge=0)
    returned: int = Field(..., ge=0)


class CompanyCandidateRankingResponse(BaseModel):
    request_id: str
    algorithm_version: str
    configuration_version: str
    computed_at: datetime
    configuration: dict[str, object]
    results: list[RankedCandidate]
    no_results: RankingNoResults | None
    diagnostics: RankingDiagnostics
