# Structured Assessment Protocols (Data-Driven)

Drop any `.json` protocol definition file into this folder to make it available
to the assistant when `ENABLE_ASSESSMENTS=true` — **no Python changes needed**.

## Design Guarantees
- **Strictly non-diagnostic:** Observational baselines for tracking changes over time only.
- **Separation of delivery & scoring:** During live voice sessions, the model receives
  *only* `administration_guidelines` and `phases` (stimuli/cues). The `rubric` is held
  back and evaluated **strictly post-session** from the saved `exchange_transcript`.
- **Longitudinal storage:** Every run saves raw exchanges in `assessment_runs` and
  structured rubric metrics/rationales in `assessment_scores` so trends can be
  compared across dates in the caregiver view.

## Included Example
- `word_recall_example.json`: A generic, synthetic 3-phase immediate free recall,
  category-cued recall, and delayed recall template showing how CVLT-style or
  FCSRT-style workflows can be expressed purely as JSON data.
