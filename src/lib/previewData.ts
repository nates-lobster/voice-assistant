import type {
  AssessmentRun,
  AssessmentScore,
  LiveSnapshot,
  MemoryCandidate,
  PatientFact,
  SessionDetail,
  SessionRecord,
} from '../types';

export const PREVIEW_LIVE: LiveSnapshot = {
  app_name: 'care-assistant',
  state: 'idle',
  message: '',
  session_id: 'demo-20261221',
  notice: '',
  scene: 'idle',
  scene_payload: {
    weather: 'Portland · 61°F · H:67° L:50°',
  },
  visual_prompt: null,
  recent_turns: [
    {
      session_id: 'demo-20261221',
      role: 'user',
      text: 'The robins were out by the back porch feeder again this morning.',
      timestamp: '2026-12-21T16:42:10Z',
    },
    {
      session_id: 'demo-20261221',
      role: 'assistant',
      text: 'That sounds peaceful. Did you get to watch them while having your morning tea?',
      timestamp: '2026-12-21T16:42:14Z',
    },
    {
      session_id: 'demo-20261221',
      role: 'user',
      text: 'Yes, I sat right by the sunroom window with chamomile tea.',
      timestamp: '2026-12-21T16:42:22Z',
    },
    {
      session_id: 'demo-20261221',
      role: 'assistant',
      text: 'What a warm way to start the morning. Would you like to hear a bit about Portland robins or just relax and chat?',
      timestamp: '2026-12-21T16:42:27Z',
    },
  ],
  updated_at: '2026-12-21T16:42:27Z',
};

export const PREVIEW_FACTS: PatientFact[] = [
  {
    fact_key: 'preferred_name',
    category: 'identity',
    fact_value: 'Elena',
    source: 'synthetic_seed',
    updated_at: '2026-12-19T18:00:00Z',
  },
  {
    fact_key: 'favorite_music',
    category: 'preferences',
    fact_value: 'Classical piano and soft folk ballads',
    source: 'synthetic_seed',
    updated_at: '2026-12-19T18:00:00Z',
  },
  {
    fact_key: 'hobbies',
    category: 'preferences',
    fact_value: 'Backyard gardening and watching songbirds',
    source: 'synthetic_seed',
    updated_at: '2026-12-19T18:00:00Z',
  },
  {
    fact_key: 'morning_routine',
    category: 'routine',
    fact_value: 'Chamomile tea near the sunroom window around 8:30 AM',
    source: 'caregiver_dashboard',
    updated_at: '2026-12-20T09:15:00Z',
  },
];

export const PREVIEW_CANDIDATES: MemoryCandidate[] = [
  {
    id: 101,
    session_id: 's-91b4c2',
    proposed_key: 'favorite_dinner',
    category: 'preference',
    proposed_value: 'Mentioned loving cheese pizza on Friday evenings',
    confidence: 'unverified',
    speaker_context: '“Can you remember that I like eating pizza?”',
    status: 'pending',
    caregiver_note: '',
    created_at: '2026-12-21T16:24:00Z',
    reviewed_at: null,
  },
  {
    id: 102,
    session_id: 's-91b4c2',
    proposed_key: 'belief_childhood_dog_visit',
    category: 'unverified_belief',
    proposed_value: 'Expects childhood dog Rex to arrive after dinner tonight',
    confidence: 'needs_context',
    speaker_context: 'Brought up twice cheerfully while looking toward the front door.',
    status: 'pending',
    caregiver_note: '',
    created_at: '2026-12-21T16:21:00Z',
    reviewed_at: null,
  },
  {
    id: 103,
    session_id: 's-74e8a1',
    proposed_key: 'preferred_tea',
    category: 'preference',
    proposed_value: 'Prefers chamomile tea with a spoon of honey',
    confidence: 'unverified',
    speaker_context: 'Shared during morning routine conversation.',
    status: 'approved',
    caregiver_note: 'Confirmed by daughter Maya.',
    created_at: '2026-12-19T14:10:00Z',
    reviewed_at: '2026-12-19T19:00:00Z',
  },
  {
    id: 104,
    session_id: 's-55d209',
    proposed_key: 'belief_train_ticket',
    category: 'unverified_belief',
    proposed_value: 'Asked whether the evening train back to Ohio leaves at six',
    confidence: 'needs_context',
    speaker_context: 'Repeated briefly around dusk; calmed after reminiscing about childhood home.',
    status: 'contextualized',
    caregiver_note: 'Acknowledge warmly without correcting abruptly; ask about favorite memories of Ohio.',
    created_at: '2026-12-18T00:05:00Z',
    reviewed_at: '2026-12-18T01:30:00Z',
  },
];

export const PREVIEW_SESSIONS: SessionRecord[] = [
  {
    session_id: 's-91b4c2',
    started_at: '2026-12-21T16:15:00Z',
    ended_at: '2026-12-21T16:26:00Z',
    trigger_source: 'wakeword:hey_jarvis',
    model_name: 'gemini-live',
    prompt_version: 'markdown-v1',
    status: 'completed',
    summary: {
      session_id: 's-91b4c2',
      summary_text:
        'Calm 11-minute conversation covering morning birdwatching, music preferences, and a brief word-recall activity. Speaker shared a food preference and mentioned expecting a childhood pet; both items were queued for caregiver review without modifying verified profile facts. (Non-diagnostic observational summary only.)',
      highlights: [
        'Engaged warmly with songbird and classical piano topics',
        'Completed optional word-recall prompt smoothly',
        '2 unverified notes queued for caregiver context review',
      ],
      indicators: { user_turns: 8, assistant_turns: 8 },
      analyzer_model: 'gemini-helium',
      created_at: '2026-12-21T16:26:12Z',
    },
  },
  {
    session_id: 's-74e8a1',
    started_at: '2026-12-19T14:02:00Z',
    ended_at: '2026-12-19T14:13:00Z',
    trigger_source: 'wakeword:hey_jarvis',
    model_name: 'gemini-live',
    prompt_version: 'markdown-v1',
    status: 'completed',
    summary: {
      session_id: 's-74e8a1',
      summary_text:
        'Pleasant midday chat focused on garden hydrangeas, chamomile tea, and recalling three everyday words. Tone remained steady and unhurried throughout. (Non-diagnostic observational summary only.)',
      highlights: [
        'Mentioned chamomile tea with honey preference',
        'Completed gentle orientation check-in',
      ],
      indicators: { user_turns: 6, assistant_turns: 6 },
      analyzer_model: 'gemini-helium',
      created_at: '2026-12-19T14:13:09Z',
    },
  },
  {
    session_id: 's-55d209',
    started_at: '2026-12-17T23:54:00Z',
    ended_at: '2026-12-18T00:08:00Z',
    trigger_source: 'terminal',
    model_name: 'gemini-live',
    prompt_version: 'markdown-v1',
    status: 'completed',
    summary: {
      session_id: 's-55d209',
      summary_text:
        'Evening conversation began with mild restlessness around catching a train, then settled after discussing childhood memories and favorite folk songs. (Non-diagnostic observational summary only.)',
      highlights: [
        'Responded positively to empathetic reminiscence prompts',
        'Note queued for evening reassurance guidance',
      ],
      indicators: { user_turns: 9, assistant_turns: 9 },
      analyzer_model: 'gemini-helium',
      created_at: '2026-12-18T00:08:15Z',
    },
  },
];

export const PREVIEW_SESSION_DETAILS: Record<string, SessionDetail> = {
  's-91b4c2': {
    session: PREVIEW_SESSIONS[0],
    summary: PREVIEW_SESSIONS[0].summary ?? null,
    checkins: [
      {
        id: 1,
        session_id: 's-91b4c2',
        category: 'mood',
        question_label: 'How are you feeling today?',
        response_text: 'Relaxed after watching the birds outside.',
        notes: 'Upbeat conversational tone',
        recorded_at: '2026-12-21T16:17:00Z',
      },
    ],
    turns: [
      {
        session_id: 's-91b4c2',
        role: 'user',
        text: 'Good afternoon. Can we chat for a little bit?',
        timestamp: '2026-12-21T16:15:10Z',
      },
      {
        session_id: 's-91b4c2',
        role: 'assistant',
        text: 'Of course, Elena. It is lovely to hear your voice. How has your afternoon been?',
        timestamp: '2026-12-21T16:15:15Z',
      },
      {
        session_id: 's-91b4c2',
        role: 'user',
        text: 'Can you remember that I like eating pizza on Fridays?',
        timestamp: '2026-12-21T16:23:55Z',
      },
      {
        session_id: 's-91b4c2',
        role: 'assistant',
        text: 'I have saved a note about pizza on Fridays so your caregiver can review and add it to your profile.',
        timestamp: '2026-12-21T16:24:01Z',
      },
      {
        session_id: 's-91b4c2',
        role: 'user',
        text: 'Do you think Rex will come by the porch after dinner tonight?',
        timestamp: '2026-12-21T16:20:52Z',
      },
      {
        session_id: 's-91b4c2',
        role: 'assistant',
        text: 'It sounds like you have really fond memories of Rex. Tell me about the games he loved most.',
        timestamp: '2026-12-21T16:20:58Z',
      },
    ],
    assessment_runs: [],
  },
  's-74e8a1': {
    session: PREVIEW_SESSIONS[1],
    summary: PREVIEW_SESSIONS[1].summary ?? null,
    checkins: [],
    turns: [
      {
        session_id: 's-74e8a1',
        role: 'user',
        text: 'My tea tastes wonderful today with a little honey.',
        timestamp: '2026-12-19T14:04:10Z',
      },
      {
        session_id: 's-74e8a1',
        role: 'assistant',
        text: 'Honey pairs so nicely with chamomile. Did you sit by the sunroom window this morning?',
        timestamp: '2026-12-19T14:04:15Z',
      },
    ],
    assessment_runs: [],
  },
  's-55d209': {
    session: PREVIEW_SESSIONS[2],
    summary: PREVIEW_SESSIONS[2].summary ?? null,
    checkins: [],
    turns: [
      {
        session_id: 's-55d209',
        role: 'user',
        text: 'Is it almost six? I feel like I need to catch the train.',
        timestamp: '2026-12-17T23:55:10Z',
      },
      {
        session_id: 's-55d209',
        role: 'assistant',
        text: 'You are safe and cozy right here at home for the evening. What do you remember most fondly about those train rides?',
        timestamp: '2026-12-17T23:55:16Z',
      },
    ],
    assessment_runs: [],
  },
};

export const PREVIEW_RUNS: AssessmentRun[] = [
  {
    run_id: 'run-wr-04',
    session_id: 's-91b4c2',
    protocol_id: 'word_recall_template_v1',
    protocol_version: '1.0',
    status: 'scored',
    started_at: '2026-12-21T16:18:00Z',
    ended_at: '2026-12-21T16:20:00Z',
    exchange_transcript: [
      { role: 'assistant', text: 'Let us try a gentle word activity. Please repeat: apple, garden, river.' },
      { role: 'user', text: 'Apple, garden, and river.' },
      { role: 'assistant', text: 'Wonderful. Now, which of those words do you remember?' },
      { role: 'user', text: 'Apple and garden, and… river.' },
    ],
    adherence_notes: 'Prompt delivered verbatim without live scoring cues.',
  },
  {
    run_id: 'run-wr-03',
    session_id: 's-74e8a1',
    protocol_id: 'word_recall_template_v1',
    protocol_version: '1.0',
    status: 'scored',
    started_at: '2026-12-19T14:07:00Z',
    ended_at: '2026-12-19T14:09:00Z',
    exchange_transcript: [
      { role: 'user', text: 'I recall apple and garden.' },
    ],
    adherence_notes: 'Calm delivery; speaker paused thoughtfully.',
  },
];

export const PREVIEW_SCORES: AssessmentScore[] = [
  {
    id: 1,
    run_id: 'run-wr-01',
    protocol_id: 'word_recall_template_v1',
    protocol_version: '1.0',
    scored_at: '2026-12-12T15:10:00Z',
    analyzer_model: 'local-rubric',
    metrics: { immediate_free_recall_count: 2, target_count: 3, matched_targets: ['apple', 'river'] },
    rationale: { scoring_basis: 'Exact/stemmed match against protocol word list outside live loop.' },
    summary_text: '2 of 3 target words recalled during post-session rubric review. Non-diagnostic longitudinal tracking only.',
  },
  {
    id: 2,
    run_id: 'run-wr-02',
    protocol_id: 'word_recall_template_v1',
    protocol_version: '1.0',
    scored_at: '2026-12-15T15:10:00Z',
    analyzer_model: 'local-rubric',
    metrics: { immediate_free_recall_count: 3, target_count: 3, matched_targets: ['apple', 'garden', 'river'] },
    rationale: { scoring_basis: 'Exact/stemmed match against protocol word list outside live loop.' },
    summary_text: '3 of 3 target words recalled during post-session rubric review. Non-diagnostic longitudinal tracking only.',
  },
  {
    id: 3,
    run_id: 'run-wr-03',
    protocol_id: 'word_recall_template_v1',
    protocol_version: '1.0',
    scored_at: '2026-12-19T14:13:20Z',
    analyzer_model: 'gemini-helium',
    metrics: { immediate_free_recall_count: 2, target_count: 3, matched_targets: ['apple', 'garden'] },
    rationale: { scoring_basis: 'Protocol rubric applied post-session to sliced exchange transcript.' },
    summary_text: '2 of 3 target words recalled comfortably. Non-diagnostic observational record only.',
  },
  {
    id: 4,
    run_id: 'run-wr-04',
    protocol_id: 'word_recall_template_v1',
    protocol_version: '1.0',
    scored_at: '2026-12-21T16:26:18Z',
    analyzer_model: 'gemini-helium',
    metrics: { immediate_free_recall_count: 3, target_count: 3, matched_targets: ['apple', 'garden', 'river'] },
    rationale: { scoring_basis: 'Protocol rubric applied post-session to sliced exchange transcript.' },
    summary_text: '3 of 3 target words recalled calmly after a brief pause. Non-diagnostic observational record only.',
  },
];
