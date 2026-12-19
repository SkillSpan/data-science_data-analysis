"""Deterministic ranking over consented, job-relevant snapshots supplied by Laravel."""

from datetime import datetime, timezone

from app.schemas.company_candidate_ranking import (
    ALGORITHM_VERSION,
    CONFIGURATION_VERSION,
    CompanyCandidate,
    CompanyCandidateRankingRequest,
    CompanyJob,
)


WEIGHTS = {
    "skill_match": 0.50,
    "verified_projects": 0.25,
    "readiness": 0.15,
    "availability_fit": 0.10,
}
MISSING_FACTOR_SCORE = 50.0


class RankingError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _normalize(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip().casefold() or None


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _skill_fit(job: CompanyJob, candidate: CompanyCandidate) -> dict[str, object]:
    if not job.required_skills or "skill" not in candidate.permitted_sections:
        return {"score": MISSING_FACTOR_SCORE, "applicable": False, "matched": [], "gaps": []}

    verified = {skill.skill_id: skill for skill in candidate.skills if skill.verified}
    weighted_total = 0.0
    weight_sum = 0.0
    matched: list[dict[str, object]] = []
    gaps: list[dict[str, object]] = []

    for requirement in sorted(job.required_skills, key=lambda item: item.skill_id):
        evidence = verified.get(requirement.skill_id)
        level = float(evidence.level) if evidence else 0.0
        minimum = float(requirement.minimum_level)
        weight = 2.0 if requirement.is_critical else 1.0
        ratio = (1.0 if evidence else 0.0) if minimum == 0 else min(level / minimum, 1.0)
        weighted_total += weight * ratio
        weight_sum += weight

        detail = {
            "skill_id": requirement.skill_id,
            "skill_name": requirement.skill_name,
            "candidate_level": round(level, 2),
            "required_level": round(minimum, 2),
            "verified": evidence is not None,
        }
        if evidence is not None and level >= minimum:
            matched.append(detail)
        else:
            gaps.append({**detail, "gap": round(minimum - level, 2), "is_critical": requirement.is_critical})

    return {
        "score": round(100.0 * weighted_total / weight_sum, 2),
        "applicable": True,
        "matched": matched,
        "gaps": gaps,
    }


def _project_fit(job: CompanyJob, candidate: CompanyCandidate) -> dict[str, object]:
    if "project" not in candidate.permitted_sections:
        return {
            "score": MISSING_FACTOR_SCORE,
            "applicable": False,
            "verified_count": None,
            "relevant_count": 0,
        }
    verified = [project for project in candidate.projects if project.verified]
    relevant = [
        project for project in verified
        if job.domain is None or _normalize(project.domain) == _normalize(job.domain)
    ]
    if job.min_verified_projects == 0:
        return {
            "score": MISSING_FACTOR_SCORE,
            "applicable": False,
            "verified_count": len(verified),
            "relevant_count": len(relevant),
        }
    return {
        "score": round(min(100.0, 100.0 * len(relevant) / job.min_verified_projects), 2),
        "applicable": True,
        "verified_count": len(verified),
        "relevant_count": len(relevant),
    }


def _availability_fit(job: CompanyJob, candidate: CompanyCandidate) -> dict[str, object]:
    comparisons = []
    if job.work_mode is not None and candidate.preferred_work_type is not None:
        comparisons.append(_normalize(job.work_mode) == _normalize(candidate.preferred_work_type))
    if job.schedule is not None and candidate.availability is not None:
        comparisons.append(_normalize(job.schedule) == _normalize(candidate.availability))
    if not comparisons:
        return {"score": MISSING_FACTOR_SCORE, "applicable": False}
    return {"score": round(100.0 * sum(comparisons) / len(comparisons), 2), "applicable": True}


def _score(job: CompanyJob, candidate: CompanyCandidate) -> dict[str, object]:
    skills = _skill_fit(job, candidate)
    projects = _project_fit(job, candidate)
    readiness = {
        "score": float(candidate.readiness_score) if candidate.readiness_score is not None else MISSING_FACTOR_SCORE,
        "applicable": candidate.readiness_score is not None,
    }
    availability = _availability_fit(job, candidate)
    factor_results = {
        "skill_match": skills,
        "verified_projects": projects,
        "readiness": readiness,
        "availability_fit": availability,
    }
    components = {
        name: {
            "score": float(value["score"]),
            "weight": WEIGHTS[name],
            "contribution": round(float(value["score"]) * WEIGHTS[name], 4),
            "applicable": bool(value["applicable"]),
        }
        for name, value in factor_results.items()
    }
    score = round(sum(component["contribution"] for component in components.values()), 2)

    reasons: list[str] = []
    limitations: list[str] = []
    if skills["matched"]:
        count = len(skills["matched"])
        reasons.append(f"Verified evidence meets {count} required {'skill' if count == 1 else 'skills'}.")
    for gap in skills["gaps"]:
        label = gap["skill_name"] or f"skill {gap['skill_id']}"
        prefix = "Critical skill gap" if gap["is_critical"] else "Skill gap"
        limitations.append(f"{prefix}: {label}.")
    if projects["relevant_count"]:
        reasons.append(f"Has {projects['relevant_count']} verified projects relevant to this job.")
    elif projects["applicable"]:
        limitations.append("No verified project evidence matches the job domain.")
    if readiness["applicable"] and readiness["score"] >= 70:
        reasons.append("Current readiness evidence supports this match.")
    elif not readiness["applicable"]:
        limitations.append("No current readiness score was supplied.")
    if availability["applicable"]:
        if availability["score"] == 100:
            reasons.append("Availability and work preference match the job.")
        elif availability["score"] < 100:
            limitations.append("Availability or work preference differs from the job.")
    if not reasons:
        reasons.append("Ranked using the permitted job-relevant evidence supplied by Laravel.")

    return {
        "candidate_id": candidate.candidate_id,
        "score": score,
        "reasons": reasons,
        "limiting_factors": limitations,
        "matched_skills": skills["matched"],
        "gaps": skills["gaps"],
        "verified_project_count": projects["verified_count"],
        "score_components": components,
    }


def rank_company_candidates(request: CompanyCandidateRankingRequest) -> dict[str, object]:
    """Rank consent-filtered candidates; never make an automated hiring decision."""

    if request.algorithm_version != ALGORITHM_VERSION:
        raise RankingError("UNSUPPORTED_ALGORITHM_VERSION", "Unsupported company ranking algorithm_version.")
    if request.configuration_version != CONFIGURATION_VERSION:
        raise RankingError("UNSUPPORTED_CONFIGURATION_VERSION", "Unsupported company ranking configuration_version.")
    ids = [candidate.candidate_id for candidate in request.candidates]
    if len(ids) != len(set(ids)):
        raise RankingError("DUPLICATE_CANDIDATE_ID", "Candidate identifiers must be unique.")

    eligible = [candidate for candidate in request.candidates if candidate.eligible]
    scored = [_score(request.job, candidate) for candidate in eligible]
    ranked = sorted(
        (item for item in scored if item["score"] >= request.options.minimum_score),
        key=lambda item: (-item["score"], item["candidate_id"]),
    )[:request.options.limit]
    results = [{**item, "rank": rank} for rank, item in enumerate(ranked, 1)]

    no_results = None
    if not results:
        if not request.candidates:
            code, message = "NO_CANDIDATES", "No consented candidate snapshots were supplied."
        elif not eligible:
            code, message = "ALL_CANDIDATES_INELIGIBLE", "No supplied candidate is currently eligible."
        else:
            code, message = "NO_CANDIDATES_ABOVE_MINIMUM_SCORE", "No candidate reached the minimum score."
        no_results = {
            "reasons": [{"code": code, "message": message}],
            "suggested_steps": [{"code": "REVIEW_JOB_CRITERIA", "message": "Review job criteria or permitted candidate evidence."}],
        }

    return {
        "request_id": request.request_id,
        "algorithm_version": ALGORITHM_VERSION,
        "configuration_version": CONFIGURATION_VERSION,
        "computed_at": _utc(request.as_of) if request.as_of else datetime.now(timezone.utc),
        "configuration": {"weights": WEIGHTS, "missing_factor_score": MISSING_FACTOR_SCORE,
                          "limit": request.options.limit, "minimum_score": request.options.minimum_score},
        "results": results,
        "no_results": no_results,
        "diagnostics": {"received": len(request.candidates),
                        "excluded_ineligible": len(request.candidates) - len(eligible),
                        "scored": len(scored), "returned": len(results)},
    }
