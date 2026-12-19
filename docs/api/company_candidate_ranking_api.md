# Company Candidate Ranking API (Sprint 6)

This internal FastAPI endpoint ranks only the consented candidate snapshots that
Laravel supplies. Laravel remains responsible for authentication of the company,
organization scope, current consent, visibility, and contact limits. The service
does not query learner records or make hiring decisions. It accepts no names,
emails, demographic traits, evaluator notes, or free-text candidate evidence.

```http
POST /api/v1/company-candidate-ranking
Authorization: Bearer <DATA_SCIENCE_SERVICE_TOKEN>
Content-Type: application/json
```

## Request

```json
{
  "request_id": "company-rank-1",
  "algorithm_version": "company-candidate-ranking-v1",
  "configuration_version": "company-candidate-ranking-config-v1",
  "as_of": "2026-12-19T12:00:00Z",
  "organization_id": 9,
  "job": {
    "project_id": 30,
    "title": "Backend Developer",
    "domain": "backend",
    "required_skills": [
      {"skill_id": 1, "skill_name": "Python", "minimum_level": 3, "is_critical": true}
    ],
    "work_mode": "remote",
    "schedule": "full_time",
    "min_verified_projects": 1
  },
  "candidates": [
    {
      "candidate_id": 10,
      "consent_confirmed": true,
      "permitted_sections": ["profile", "skill", "project", "evaluation"],
      "eligible": true,
      "skills": [{"skill_id": 1, "level": 4, "verified": true, "evidence_count": 2}],
      "projects": [{"project_id": 40, "domain": "backend", "verified": true}],
      "readiness_score": 80,
      "availability": "full_time",
      "preferred_work_type": "remote"
    }
  ],
  "options": {"limit": 20, "minimum_score": 0}
}
```

`consent_confirmed: true` and the `profile` section are required for every
candidate. Skill, project, and readiness data require the corresponding
`skill`, `project`, and `evaluation` visibility sections. The schema rejects
extra candidate fields, including identity and protected traits. Laravel must
perform the real-time consent and organization checks before constructing the
request and recheck visibility before presenting results. The flag alone does
not prove consent.

## Ranking

The versioned factors are verified skill match (50%), verified projects in the
job domain (25%), readiness (15%), and availability/work-mode fit (10%). Only
verified skills and project evidence contribute. A factor that cannot be used
because evidence was not permitted or supplied receives a neutral score of 50,
marked `applicable: false`; missing private evidence is never scored as zero.
When a permitted section is present but has no verified evidence, the relevant
factor can score zero. Skill gaps lower the score but do not automatically
reject a person. Results are sorted by score descending, then candidate ID
ascending. `minimum_score` and `limit` are applied after scoring. A fixed
`as_of` makes identical requests deterministic, including `computed_at`.

## Response

```json
{
  "request_id": "company-rank-1",
  "algorithm_version": "company-candidate-ranking-v1",
  "configuration_version": "company-candidate-ranking-config-v1",
  "computed_at": "2026-12-19T12:00:00Z",
  "configuration": {
    "weights": {"skill_match": 0.5, "verified_projects": 0.25, "readiness": 0.15, "availability_fit": 0.1},
    "missing_factor_score": 50.0,
    "limit": 20,
    "minimum_score": 0.0
  },
  "results": [
    {
      "candidate_id": 10,
      "rank": 1,
      "score": 97.0,
      "reasons": ["Verified evidence meets 1 required skill."],
      "limiting_factors": [],
      "matched_skills": [{"skill_id": 1, "skill_name": "Python", "candidate_level": 4.0, "required_level": 3.0, "verified": true}],
      "gaps": [],
      "verified_project_count": 1,
      "score_components": {
        "skill_match": {"score": 100.0, "weight": 0.5, "contribution": 50.0, "applicable": true},
        "verified_projects": {"score": 100.0, "weight": 0.25, "contribution": 25.0, "applicable": true},
        "readiness": {"score": 80.0, "weight": 0.15, "contribution": 12.0, "applicable": true},
        "availability_fit": {"score": 100.0, "weight": 0.1, "contribution": 10.0, "applicable": true}
      }
    }
  ],
  "no_results": null,
  "diagnostics": {"received": 1, "excluded_ineligible": 0, "scored": 1, "returned": 1}
}
```

For an empty result, `results` is `[]` and `no_results` has reason codes
`NO_CANDIDATES`, `ALL_CANDIDATES_INELIGIBLE`, or
`NO_CANDIDATES_ABOVE_MINIMUM_SCORE` plus suggested steps. Duplicate candidate
IDs and unsupported version strings return HTTP 422 with `detail.code`.
Malformed privacy declarations or unexpected candidate fields return ordinary
Pydantic HTTP 422 validation errors. Authentication is the shared bearer token.
