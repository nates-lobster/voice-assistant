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

## Included Protocols
- `word_recall_example.json`: A generic, synthetic 3-phase immediate free recall,
  category-cued recall, and delayed recall template showing the basic non-gated flow.
- `cvlt_style_v1.json`: A custom, non-copyrighted 16-word CVLT-style protocol
  (`phase_gated: true`) with 5 immediate learning trials, List B interference, short-delay
  free/cued recall, a 20-minute cross-session delay checkpoint (`paused_for_delay`),
  long-delay free/cued recall, and yes/no recognition. Scored deterministically by
  `care_assistant/assessments/cvlt_scorer.py`.
- `story_retell_exercise_v1.json`: A gentle conversational `mode: "exercise"` protocol
  showing how everyday memory exercises reuse the exact same phase-gated runner.
