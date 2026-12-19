# Recommendations API (Sprint 6)

Internal Laravel-to-FastAPI endpoint that generates multi-type learner recommendations.
Authentication is the existing shared bearer token middleware (`DATA_SCIENCE_SERVICE_TOKEN`).

## Endpoint

```http
POST /api/v1/recommendations
Authorization: Bearer <DATA_SCIENCE_SERVICE_TOKEN>
```

## Request

```json
{
  "request_id": "rec-1",
  "algorithm_version": "recommendation-engine-v1",
  "configuration_version": "recommendation-config-v1",
  "as_of": "2026-12-19T12:00:00Z",
  "learner": {
    "user_id": 20,
    "student_profile_id": 15,
    "current_level": 3.0,
    "skills": [{ "skill_id": 1, "level": 4 }],
    "target_career_role": { "id": 3, "title": "Backend Developer", "domain": "backend" },
    "interests": ["backend"],
    "availability": "full_time",
    "preferred_work_type": "remote"
  },
  "candidates": {
    "projects": [],
    "resources": [],
    "assessments": [],
    "roles": []
  },
  "options": {
    "limit": 10,
    "minimum_score": 0,
    "diversity": { "max_per_type": 3, "max_per_category": 2 }
  }
}
```

### Candidate item fields

All item types (`project`, `resource`, `assessment`, `role`) share:

| Field | Meaning |
| --- | --- |
| `id` | Laravel item identifier (unique per type) |
| `eligible` | Laravel eligibility flag (default `true`) |
| `status` | `active` / `inactive` / `archived` |
| `available_from`, `available_until` | Validity window checked against `as_of` |
| `domain`, `category`, `tags` | Used for career relevance, interest match, and diversity category |
| `difficulty` | 0–5, compared with learner level |
| `required_skills` | `skill_id`, `skill_name`, `minimum_level`, `is_critical` |
| `role_ids` | Target career role ids this item is relevant to |
| `work_mode`, `schedule` | Compared with learner preferred work type and availability |

Type-specific optional metadata: `project_type`, `organization_id`, `confidentiality` (project);
`resource_type`, `estimated_hours` (resource); `assessment_type`, `estimated_minutes` (assessment);
`role_family` (role).

## Processing order

1. Validate versions, unique item ids, and item integrity.
2. Exclude ineligible (`eligible = false` or non-active status) and invalid (outside availability window) items.
3. Score remaining items on five weighted factors (weights total 1.0):
   `skill_match` 0.35, `career_relevance` 0.20, `interest_match` 0.10, `level_fit` 0.20, `availability_fit` 0.15.
   Factors that cannot be evaluated use the fallback score `50.0`.
4. Drop items below `options.minimum_score`.
5. Sort deterministically by `(-score, item_type, item_id)`.
6. Apply diversity caps (`max_per_type`, `max_per_category`) with deterministic backfill when caps cannot fill `limit`.
7. Re-sort the selected set by score and assign ranks `1..N`.

`computed_at` is `as_of` when supplied (normalized to UTC), otherwise the current UTC time.
Identical requests (including `as_of`) produce identical responses.

## Response

```json
{
  "request_id": "rec-1",
  "algorithm_version": "recommendation-engine-v1",
  "configuration_version": "recommendation-config-v1",
  "computed_at": "2026-12-19T12:00:00Z",
  "configuration": {
    "algorithm_version": "recommendation-engine-v1",
    "configuration_version": "recommendation-config-v1",
    "weights": {
      "skill_match": 0.35,
      "career_relevance": 0.2,
      "interest_match": 0.1,
      "level_fit": 0.2,
      "availability_fit": 0.15
    },
    "optional_factor_fallback_score": 50.0,
    "diversity": { "max_per_type": 3, "max_per_category": 2 },
    "limit": 10,
    "minimum_score": 0.0
  },
  "results": [
    {
      "item_id": 10,
      "item_type": "project",
      "rank": 1,
      "score": 94.17,
      "reasons": ["Matches 1 of 2 required skills.", "Aligned with your target career role: Backend Developer."],
      "matched_skills": [
        { "skill_id": 1, "skill_name": "Python", "learner_level": 4.0, "required_level": 3.0 }
      ],
      "gaps": [
        {
          "skill_id": 2,
          "skill_name": "Docker",
          "learner_level": 2.0,
          "required_level": 3.0,
          "gap": 1.0,
          "is_critical": false
        }
      ],
      "limiting_factors": ["Skill gap in Docker: level 2 of 3 required."],
      "score_components": {
        "skill_match": {"score": 83.33, "weight": 0.35, "contribution": 29.1655, "applicable": true},
        "career_relevance": {"score": 100.0, "weight": 0.2, "contribution": 20.0, "applicable": true},
        "interest_match": {"score": 100.0, "weight": 0.1, "contribution": 10.0, "applicable": true},
        "level_fit": {"score": 100.0, "weight": 0.2, "contribution": 20.0, "applicable": true},
        "availability_fit": {"score": 100.0, "weight": 0.15, "contribution": 15.0, "applicable": true}
      }
    }
  ],
  "no_results": null,
  "diagnostics": {
    "received": 8,
    "excluded_ineligible": 2,
    "excluded_invalid": 2,
    "scored": 4,
    "returned": 4
  }
}
```

When no results are returned, `results` is empty and `no_results` contains deterministic `reasons`
and `suggested_steps`:

| Reason code | Meaning |
| --- | --- |
| `NO_CANDIDATES` | No candidate items supplied |
| `ALL_CANDIDATES_INELIGIBLE` | Every item was ineligible or inactive |
| `ALL_CANDIDATES_INVALID` | Every item was outside its availability window |
| `ALL_CANDIDATES_EXCLUDED` | Mix of ineligible and invalid items |
| `NO_CANDIDATES_ABOVE_MINIMUM_SCORE` | Eligible items existed but all scored below `minimum_score` |

## Validation errors

Returned as HTTP 422 with `detail: { code, message }`:

- `UNSUPPORTED_ALGORITHM_VERSION`
- `UNSUPPORTED_CONFIGURATION_VERSION`
- `DUPLICATE_ITEM_ID`

## Company ranking

Company candidates are ranked by the separate internal
`POST /api/v1/company-candidate-ranking` endpoint. Laravel must filter for current
company visibility and permitted evidence before sending candidates. See
[`company_candidate_ranking_api.md`](company_candidate_ranking_api.md).
