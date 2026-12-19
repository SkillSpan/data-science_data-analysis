from copy import deepcopy

import pytest

from app.schemas.recommendation import RecommendationRequest
from app.services.recommendation_service import (
    RecommendationError,
    generate_recommendations,
)


AS_OF = "2026-12-19T12:00:00Z"


def _item(
    item_id: int,
    *,
    domain: str = "backend",
    category: str | None = None,
    tags: list[str] | None = None,
    difficulty: float = 3.0,
    required_skills: list[dict[str, object]] | None = None,
    role_ids: list[int] | None = None,
    work_mode: str | None = "remote",
    schedule: str | None = "full_time",
    **overrides: object,
) -> dict[str, object]:
    item: dict[str, object] = {
        "id": item_id,
        "domain": domain,
        "category": category or domain,
        "tags": ["backend", "apis"] if tags is None else tags,
        "difficulty": difficulty,
        "required_skills": required_skills
        if required_skills is not None
        else [
            {"skill_id": 1, "skill_name": "Python", "minimum_level": 3, "is_critical": True},
            {"skill_id": 2, "skill_name": "Docker", "minimum_level": 3, "is_critical": False},
        ],
        "role_ids": [3] if role_ids is None else role_ids,
        "work_mode": work_mode,
        "schedule": schedule,
    }
    item.update(overrides)
    return item


def _payload() -> dict[str, object]:
    return {
        "request_id": "recommendation-test-1",
        "as_of": AS_OF,
        "learner": {
            "user_id": 20,
            "student_profile_id": 15,
            "skills": [
                {"skill_id": 1, "level": 4},
                {"skill_id": 2, "level": 2},
                {"skill_id": 3, "level": 3},
            ],
            "target_career_role": {
                "id": 3,
                "title": "Backend Developer",
                "domain": "backend",
            },
            "interests": ["backend", "apis"],
            "availability": "full_time",
            "preferred_work_type": "remote",
        },
        "candidates": {
            "projects": [
                _item(10),
                _item(
                    11,
                    difficulty=5.0,
                    tags=["backend"],
                    required_skills=[
                        {"skill_id": 1, "skill_name": "Python", "minimum_level": 4, "is_critical": True},
                    ],
                    work_mode="onsite",
                    schedule="part_time",
                ),
            ],
            "resources": [
                _item(
                    20,
                    difficulty=2.0,
                    required_skills=[
                        {"skill_id": 1, "skill_name": "Python", "minimum_level": 3, "is_critical": False},
                    ],
                )
            ],
            "assessments": [
                _item(
                    30,
                    difficulty=3.0,
                    required_skills=[
                        {"skill_id": 2, "skill_name": "Docker", "minimum_level": 3, "is_critical": False},
                    ],
                )
            ],
            "roles": [
                _item(
                    3,
                    difficulty=3.0,
                    tags=[],
                    role_ids=[],
                    required_skills=[
                        {"skill_id": 1, "skill_name": "Python", "minimum_level": 4, "is_critical": True},
                    ],
                )
            ],
        },
        "options": {"limit": 10},
    }


def _generate(payload: dict[str, object]) -> dict[str, object]:
    return generate_recommendations(RecommendationRequest.model_validate(payload))


def test_returns_ranked_results_with_required_fields() -> None:
    result = _generate(_payload())

    assert result["request_id"] == "recommendation-test-1"
    assert result["algorithm_version"] == "recommendation-engine-v1"
    assert result["configuration_version"] == "recommendation-config-v1"
    assert result["configuration"]["weights"]["skill_match"] == 0.35
    assert result["results"]

    ranks = [item["rank"] for item in result["results"]]
    assert ranks == list(range(1, len(ranks) + 1))

    scores = [item["score"] for item in result["results"]]
    assert scores == sorted(scores, reverse=True)

    for item in result["results"]:
        assert set(item) == {
            "item_id",
            "item_type",
            "rank",
            "score",
            "reasons",
            "matched_skills",
            "gaps",
            "limiting_factors",
            "score_components",
        }
        assert item["item_type"] in {"project", "resource", "assessment", "role"}
        assert item["reasons"]
        components = item["score_components"]
        assert set(components) == {
            "skill_match", "career_relevance", "interest_match", "level_fit", "availability_fit"
        }
        assert round(sum(part["contribution"] for part in components.values()), 2) == item["score"]


def test_is_deterministic_for_identical_inputs() -> None:
    payload = _payload()

    first = _generate(deepcopy(payload))
    second = _generate(deepcopy(payload))

    assert first == second


def test_excludes_ineligible_and_invalid_candidates_before_scoring() -> None:
    payload = _payload()
    payload["candidates"]["projects"] = [
        _item(10),
        _item(12, eligible=False),
        _item(13, status="inactive"),
        _item(14, available_until="2026-12-18T00:00:00Z"),
        _item(15, available_from="2026-12-20T00:00:00Z"),
    ]

    result = _generate(payload)
    returned_ids = {item["item_id"] for item in result["results"]}

    assert returned_ids.isdisjoint({12, 13, 14, 15})
    assert result["diagnostics"]["received"] == 8
    assert result["diagnostics"]["excluded_ineligible"] == 2
    assert result["diagnostics"]["excluded_invalid"] == 2
    assert result["diagnostics"]["scored"] == 4


def test_ranks_better_fit_above_weaker_fit() -> None:
    payload = _payload()
    payload["candidates"] = {
        "projects": [
            _item(
                40,
                difficulty=5.0,
                tags=["backend"],
                required_skills=[
                    {"skill_id": 1, "skill_name": "Python", "minimum_level": 5, "is_critical": True},
                ],
                work_mode="onsite",
                schedule="part_time",
                role_ids=[],
            ),
            _item(41),
        ],
    }

    result = _generate(payload)
    by_id = {item["item_id"]: item for item in result["results"]}

    assert by_id[41]["rank"] == 1
    assert by_id[40]["rank"] == 2
    assert by_id[41]["score"] > by_id[40]["score"]
    assert by_id[40]["gaps"]
    assert by_id[40]["limiting_factors"]


def test_exposes_matched_skills_and_gaps() -> None:
    result = _generate(_payload())
    project_10 = next(
        item
        for item in result["results"]
        if item["item_type"] == "project" and item["item_id"] == 10
    )

    matched_ids = [skill["skill_id"] for skill in project_10["matched_skills"]]
    gap_ids = [skill["skill_id"] for skill in project_10["gaps"]]

    assert matched_ids == [1]
    assert gap_ids == [2]
    assert project_10["gaps"][0]["gap"] == 1.0
    assert any("Docker" in factor for factor in project_10["limiting_factors"])


def test_applies_diversity_caps_across_types_and_categories() -> None:
    payload = _payload()
    payload["candidates"] = {
        "projects": [
            _item(project_id, category="project-cat")
            for project_id in range(1, 6)
        ],
        "resources": [
            _item(6, category="resource-cat"),
            _item(7, category="resource-cat"),
        ],
    }
    payload["options"] = {
        "limit": 4,
        "diversity": {"max_per_type": 2, "max_per_category": 2},
    }

    result = _generate(payload)
    types = [item["item_type"] for item in result["results"]]

    assert len(result["results"]) == 4
    assert types.count("project") == 2
    assert types.count("resource") == 2


def test_backfills_when_diversity_caps_cannot_fill_limit() -> None:
    payload = _payload()
    payload["candidates"] = {
        "projects": [
            _item(project_id, category="project-cat")
            for project_id in range(1, 6)
        ],
    }
    payload["options"] = {
        "limit": 4,
        "diversity": {"max_per_type": 2, "max_per_category": 2},
    }

    result = _generate(payload)

    assert len(result["results"]) == 4
    assert [item["rank"] for item in result["results"]] == [1, 2, 3, 4]


def test_returns_no_results_guidance_when_no_candidates() -> None:
    payload = _payload()
    payload["candidates"] = {}

    result = _generate(payload)

    assert result["results"] == []
    assert result["diagnostics"]["returned"] == 0
    assert result["no_results"]["reasons"][0]["code"] == "NO_CANDIDATES"
    assert result["no_results"]["suggested_steps"]


def test_returns_no_results_guidance_when_all_candidates_ineligible() -> None:
    payload = _payload()
    payload["candidates"] = {"projects": [_item(1, eligible=False), _item(2, status="archived")]}

    result = _generate(payload)

    assert result["results"] == []
    assert result["no_results"]["reasons"][0]["code"] == "ALL_CANDIDATES_INELIGIBLE"


def test_returns_no_results_guidance_when_all_candidates_invalid() -> None:
    payload = _payload()
    payload["candidates"] = {
        "projects": [
            _item(1, available_until="2026-12-01T00:00:00Z"),
            _item(2, available_from="2026-12-25T00:00:00Z"),
        ]
    }

    result = _generate(payload)

    assert result["results"] == []
    assert result["no_results"]["reasons"][0]["code"] == "ALL_CANDIDATES_INVALID"


def test_returns_no_results_guidance_when_below_minimum_score() -> None:
    payload = _payload()
    payload["options"] = {"limit": 5, "minimum_score": 100.0}

    result = _generate(payload)

    assert result["results"] == []
    assert result["diagnostics"]["scored"] == 5
    assert (
        result["no_results"]["reasons"][0]["code"]
        == "NO_CANDIDATES_ABOVE_MINIMUM_SCORE"
    )


def test_rejects_duplicate_item_ids() -> None:
    payload = _payload()
    payload["candidates"]["projects"] = [_item(1), _item(1)]

    with pytest.raises(RecommendationError) as exc_info:
        _generate(payload)

    assert exc_info.value.code == "DUPLICATE_ITEM_ID"


def test_rejects_unsupported_algorithm_version() -> None:
    payload = _payload()
    payload["algorithm_version"] = "recommendation-engine-v99"

    with pytest.raises(RecommendationError) as exc_info:
        _generate(payload)

    assert exc_info.value.code == "UNSUPPORTED_ALGORITHM_VERSION"
