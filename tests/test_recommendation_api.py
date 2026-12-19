from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app, headers={"Authorization": "Bearer test-service-token"})


def _payload() -> dict[str, object]:
    return {
        "request_id": "recommendation-api-1",
        "as_of": "2026-12-19T12:00:00Z",
        "learner": {
            "user_id": 20,
            "student_profile_id": 15,
            "skills": [
                {"skill_id": 1, "level": 4},
                {"skill_id": 2, "level": 2},
            ],
            "target_career_role": {
                "id": 3,
                "title": "Backend Developer",
                "domain": "backend",
            },
            "interests": ["backend"],
            "availability": "full_time",
            "preferred_work_type": "remote",
        },
        "candidates": {
            "projects": [
                {
                    "id": 10,
                    "domain": "backend",
                    "category": "backend",
                    "tags": ["backend"],
                    "difficulty": 3,
                    "role_ids": [3],
                    "work_mode": "remote",
                    "schedule": "full_time",
                    "required_skills": [
                        {
                            "skill_id": 1,
                            "skill_name": "Python",
                            "minimum_level": 3,
                            "is_critical": True,
                        }
                    ],
                }
            ],
            "resources": [
                {
                    "id": 20,
                    "domain": "backend",
                    "category": "resources",
                    "tags": ["backend"],
                    "difficulty": 2,
                    "role_ids": [3],
                    "required_skills": [
                        {
                            "skill_id": 2,
                            "skill_name": "Docker",
                            "minimum_level": 3,
                            "is_critical": False,
                        }
                    ],
                }
            ],
        },
        "options": {"limit": 5},
    }


def test_recommendation_api_returns_deterministic_response() -> None:
    first = client.post("/api/v1/recommendations", json=_payload())
    second = client.post("/api/v1/recommendations", json=_payload())

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()

    body = first.json()
    assert body["request_id"] == "recommendation-api-1"
    assert body["algorithm_version"] == "recommendation-engine-v1"
    assert body["configuration_version"] == "recommendation-config-v1"
    assert body["computed_at"].startswith("2026-12-19T12:00:00")
    assert body["configuration"]["limit"] == 5
    assert body["results"][0]["rank"] == 1
    assert body["results"][0]["item_id"] == 10
    assert body["no_results"] is None


def test_recommendation_api_returns_no_results_guidance() -> None:
    payload = _payload()
    payload["candidates"] = {}

    response = client.post("/api/v1/recommendations", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["results"] == []
    assert body["no_results"]["reasons"][0]["code"] == "NO_CANDIDATES"
    assert body["no_results"]["suggested_steps"]


def test_recommendation_api_rejects_duplicate_ids_with_422() -> None:
    payload = _payload()
    payload["candidates"]["projects"] = [
        payload["candidates"]["projects"][0],
        payload["candidates"]["projects"][0],
    ]

    response = client.post("/api/v1/recommendations", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "DUPLICATE_ITEM_ID"


def test_recommendation_api_rejects_unsupported_algorithm_version() -> None:
    payload = _payload()
    payload["algorithm_version"] = "recommendation-engine-v99"

    response = client.post("/api/v1/recommendations", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "UNSUPPORTED_ALGORITHM_VERSION"


def test_recommendation_api_requires_service_token() -> None:
    anonymous = TestClient(app)

    response = anonymous.post("/api/v1/recommendations", json=_payload())

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
