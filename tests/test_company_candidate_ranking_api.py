from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app, headers={"Authorization": "Bearer test-service-token"})


def _payload() -> dict[str, object]:
    return {
        "request_id": "company-api-1",
        "as_of": "2026-12-19T12:00:00Z",
        "organization_id": 9,
        "job": {"title": "Backend Developer", "required_skills": [{"skill_id": 1, "minimum_level": 3}]},
        "candidates": [{"candidate_id": 10, "consent_confirmed": True,
                        "permitted_sections": ["profile", "skill"],
                        "skills": [{"skill_id": 1, "level": 4, "verified": True}]}],
    }


def test_service_token_and_deterministic_response() -> None:
    first = client.post("/api/v1/company-candidate-ranking", json=_payload())
    second = client.post("/api/v1/company-candidate-ranking", json=_payload())

    assert first.status_code == 200
    assert first.json() == second.json()
    assert first.json()["results"][0]["candidate_id"] == 10
    assert first.json()["results"][0]["score_components"]["skill_match"]["score"] == 100
    assert first.json()["no_results"] is None


def test_missing_token_is_rejected() -> None:
    response = TestClient(app).post("/api/v1/company-candidate-ranking", json=_payload())
    assert response.status_code == 401


def test_unconsented_candidate_is_rejected() -> None:
    payload = _payload()
    payload["candidates"][0]["consent_confirmed"] = False
    response = client.post("/api/v1/company-candidate-ranking", json=payload)
    assert response.status_code == 422


def test_duplicate_candidate_ids_return_domain_error() -> None:
    payload = _payload()
    payload["candidates"].append(payload["candidates"][0])
    response = client.post("/api/v1/company-candidate-ranking", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "DUPLICATE_CANDIDATE_ID"
