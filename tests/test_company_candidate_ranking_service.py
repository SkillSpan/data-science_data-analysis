from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.schemas.company_candidate_ranking import CompanyCandidateRankingRequest
from app.services.company_candidate_ranking_service import RankingError, rank_company_candidates


AS_OF = "2026-12-19T12:00:00Z"


def _candidate(candidate_id: int, **overrides: object) -> dict[str, object]:
    candidate = {
        "candidate_id": candidate_id,
        "consent_confirmed": True,
        "permitted_sections": ["profile", "skill", "project", "evaluation"],
        "skills": [{"skill_id": 1, "level": 4, "verified": True, "evidence_count": 2}],
        "projects": [{"project_id": candidate_id + 100, "domain": "backend", "verified": True}],
        "readiness_score": 80,
        "availability": "full_time",
        "preferred_work_type": "remote",
    }
    candidate.update(overrides)
    return candidate


def _payload() -> dict[str, object]:
    return {
        "request_id": "company-rank-1",
        "as_of": AS_OF,
        "organization_id": 9,
        "job": {
            "project_id": 30,
            "title": "Backend Developer",
            "domain": "backend",
            "required_skills": [
                {"skill_id": 1, "skill_name": "Python", "minimum_level": 3, "is_critical": True},
                {"skill_id": 2, "skill_name": "Docker", "minimum_level": 3},
            ],
            "work_mode": "remote",
            "schedule": "full_time",
        },
        "candidates": [
            _candidate(10, skills=[
                {"skill_id": 1, "level": 4, "verified": True},
                {"skill_id": 2, "level": 3, "verified": True},
            ]),
            _candidate(11, skills=[{"skill_id": 1, "level": 1, "verified": False}],
                       projects=[], readiness_score=35, availability="part_time"),
        ],
        "options": {"limit": 10},
    }


def _rank(payload: dict[str, object]) -> dict[str, object]:
    return rank_company_candidates(CompanyCandidateRankingRequest.model_validate(payload))


def test_ranks_verified_job_evidence_and_explains_each_factor() -> None:
    output = _rank(_payload())
    first, second = output["results"]

    assert [first["candidate_id"], second["candidate_id"]] == [10, 11]
    assert first["score"] > second["score"]
    assert first["rank"] == 1
    assert first["verified_project_count"] == 1
    assert [entry["skill_id"] for entry in first["matched_skills"]] == [1, 2]
    assert [entry["skill_id"] for entry in second["gaps"]] == [1, 2]
    assert second["gaps"][0]["candidate_level"] == 0
    assert set(first["score_components"]) == {
        "skill_match", "verified_projects", "readiness", "availability_fit"
    }
    assert round(sum(row["contribution"] for row in first["score_components"].values()), 2) == first["score"]
    assert output["algorithm_version"] == "company-candidate-ranking-v1"
    assert output["computed_at"].isoformat().startswith("2026-12-19T12:00:00")
    assert "name" not in first and "email" not in first


def test_identical_requests_are_deterministic_and_ties_use_candidate_id() -> None:
    payload = _payload()
    payload["candidates"] = [_candidate(22), _candidate(21)]
    first = _rank(deepcopy(payload))
    second = _rank(deepcopy(payload))

    assert first == second
    assert [item["candidate_id"] for item in first["results"]] == [21, 22]


def test_hidden_sections_use_neutral_factors_not_zero_evidence() -> None:
    payload = _payload()
    payload["candidates"] = [_candidate(12, permitted_sections=["profile"], skills=[], projects=[], readiness_score=None)]
    output = _rank(payload)
    result = output["results"][0]

    assert result["verified_project_count"] is None
    assert result["score_components"]["skill_match"]["applicable"] is False
    assert result["score_components"]["skill_match"]["score"] == 50
    assert result["score_components"]["verified_projects"]["applicable"] is False
    assert result["score_components"]["readiness"]["applicable"] is False


def test_zero_minimum_skill_still_requires_verified_evidence() -> None:
    payload = _payload()
    payload["job"]["required_skills"] = [{"skill_id": 3, "minimum_level": 0}]
    payload["candidates"] = [_candidate(10, skills=[])]

    result = _rank(payload)["results"][0]
    assert result["matched_skills"] == []
    assert result["score_components"]["skill_match"]["score"] == 0


def test_only_permitted_evidence_and_no_personal_fields_are_accepted() -> None:
    payload = _payload()
    payload["candidates"] = [_candidate(10, email="private@example.test")]
    with pytest.raises(ValidationError):
        CompanyCandidateRankingRequest.model_validate(payload)

    payload["candidates"] = [_candidate(10, consent_confirmed=False)]
    with pytest.raises(ValidationError):
        CompanyCandidateRankingRequest.model_validate(payload)

    payload["candidates"] = [_candidate(10, permitted_sections=["profile"], projects=[], readiness_score=None)]
    with pytest.raises(ValidationError):
        CompanyCandidateRankingRequest.model_validate(payload)

    payload["candidates"] = [_candidate(10, permitted_sections=["profile", "skill"], projects=[], readiness_score=80)]
    with pytest.raises(ValidationError):
        CompanyCandidateRankingRequest.model_validate(payload)


def test_duplicate_ids_and_unsupported_versions_have_stable_errors() -> None:
    payload = _payload()
    payload["candidates"] = [_candidate(10), _candidate(10)]
    with pytest.raises(RankingError) as error:
        _rank(payload)
    assert error.value.code == "DUPLICATE_CANDIDATE_ID"

    payload = _payload()
    payload["algorithm_version"] = "unknown"
    with pytest.raises(RankingError) as error:
        _rank(payload)
    assert error.value.code == "UNSUPPORTED_ALGORITHM_VERSION"


def test_no_candidates_ineligible_and_minimum_score_have_distinct_reasons() -> None:
    payload = _payload()
    payload["candidates"] = []
    assert _rank(payload)["no_results"]["reasons"][0]["code"] == "NO_CANDIDATES"

    payload["candidates"] = [_candidate(10, eligible=False)]
    assert _rank(payload)["no_results"]["reasons"][0]["code"] == "ALL_CANDIDATES_INELIGIBLE"

    payload["candidates"] = [_candidate(10, skills=[], projects=[], readiness_score=0,
                                        availability="part_time", preferred_work_type="onsite")]
    payload["options"] = {"minimum_score": 100}
    assert _rank(payload)["no_results"]["reasons"][0]["code"] == "NO_CANDIDATES_ABOVE_MINIMUM_SCORE"


def test_limit_and_excluded_candidate_are_applied_before_output() -> None:
    payload = _payload()
    payload["candidates"] = [_candidate(10), _candidate(11, eligible=False), _candidate(12)]
    payload["options"] = {"limit": 1}
    result = _rank(payload)

    assert len(result["results"]) == 1
    assert result["diagnostics"] == {"received": 3, "excluded_ineligible": 1, "scored": 2, "returned": 1}
    assert result["results"][0]["candidate_id"] == 10
