# CARLA Conversation Analysis

## Scope

This document records a local, privacy-safe qualitative analysis of the Discord DM export supplied by the user, plus an inspection of the current CARLA runtime. It is an **analysis and planning artifact only**.

The original analysis phase changed only docs. The later approved P0 phase implemented provider/status hardening, layered prompt assembly, interaction mechanics, and configurable generation settings; those changes are summarized in section 10. P1 and P2 still require separate approval.

---

## 1. Source Handling

- **Source:** User-supplied Discord DM HTML export. The export path and filename are intentionally not reproduced here.
- **Location:** Kept on local disk. Not uploaded, not committed, not sent to any cloud provider or API.
- **Integrity:** Original file was read-only in practice; no writes were made to it.
- **Extraction:** Local Python standard-library HTML parsing only.
- **Output discipline:** No raw message text, usernames, IDs, handles, links, pet names, intimate content, or identifying details are reproduced. Only aggregate counts and anonymized structural annotations were retained.

### Exclusion rules

A message was treated as sensitive and excluded from sequence analysis if it matched any of these conservative classes:

- intimate/sexual terminology
- relationship-status, breakup, or partner/family references
- mental-health/crisis or highly personal references
- names or multiple capitalized personal-name-like tokens
- URLs, handles, or long numeric identifiers
- broad personal-context terms such as school/workplace/medical/family references

Any conversational window containing an excluded message was removed wholesale. Excluded material was **not reconstructed**.

---

## 2. Methodology

1. Parsed message authors, timestamps, and rendered body text from the HTML export.
2. Anonymized participants:
   - **A** = other participant
   - **B** = style-reference participant
3. Applied sensitive-content filtering.
4. Computed per-participant aggregate features:
   - message count, word/character length, short/long rates
   - lowercase/all-caps/no-terminal-punctuation rates
   - emoji, question, exclamation, laughter, acknowledgement, uncertainty, excitement, frustration, support, repair, directive markers
5. Built conversational windows by splitting when the inter-message gap exceeded 90 minutes.
6. Kept windows with 6–30 messages where **every** message passed the sensitive filter.
7. Labeled windows by structural category, allowing overlap:
   - ordinary
   - playful/light
   - confusion/clarifying
   - support/repair
   - short-burst
8. Sampled 10 structurally diverse windows and converted them into redacted "shape" sequences using only:
   - participant label
   - length bucket (S/M/L)
   - marker flags (question, laughter, emoji, uncertainty, support, repair, etc.)
9. Derived behavioral principles from repeated mechanics, not from copied wording.

### Confidence scheme

| Label | Meaning |
|---|---|
| **High** | Repeated across thousands of messages and/or most safe windows; structural signal strong. |
| **Medium** | Supported by multiple signals but heuristic, context-limited, or dependent on redacted interpretation. |
| **Low** | Tentative; do not encode as a hard rule. |

---

## 3. Coverage

| Measure | Value |
|---|---:|
| Parsed messages | 14,285 |
| Participants | 2 |
| Non-sensitive messages after filtering | 13,520 (94.6%) |
| Excluded messages | 765 (5.4%) |
| Gap-based windows | 146 |
| Safe windows (all messages non-sensitive, 6–30 messages) | 39 |
| Structurally sampled windows | 10 |

### Safe-window category counts (overlapping)

| Category | Windows |
|---|---:|
| Short-burst | 14 |
| Support/repair | 12 |
| Playful/light | 11 |
| Ordinary | 9 |
| Confusion/clarifying | 4 |

---

## 4. Per-Participant Structural Evidence

Rates are from the full corpus unless marked "safe".

| Signal | A (other) | B (style-reference) | Reading |
|---|---:|---:|---|
| Messages | 8,643 | 5,642 | Both well represented |
| Median words / chars | 2 / 10 | 2 / 10 | Short-burst baseline |
| Mean words | 3.53 | 4.06 | B slightly more expanded |
| ≤3 words, safe | 65.0% | 69.1% | Brevity dominant |
| ≥20 words, safe | 0.3% | 1.4% | Long turns rare, more visible in B |
| Lowercase | 76.5% | 71.0% | Informal default |
| All-caps | 9.0% | 16.0% | Occasional emphasis, higher in B |
| No terminal punctuation | 95.4% | 92.9% | Casual cadence |
| Emoji | 2.1% | 5.4% | Occasional, not constant |
| Questions | 2.7% | 3.8% | Selective clarification |
| Laughter tokens | 4.2% | 3.5% | Light social softener |
| Acknowledgements | 2.3% | 3.9% | B more often marks receipt |
| Support markers | 0.9% | 3.2% | B more often maintains warmth |
| Repair markers | 1.3% | 2.7% | B more often smooths friction |

### Participant A — findings

- **High:** Very short, rapid, lowercase, low-punctuation style. Frequent one-word turns. Rarely expands.
- **Medium:** More likely to initiate windows (30 of 39 sampled safe windows).
- **Medium:** Laughter is used as a softener/acknowledgement more than as a full joke setup.
- **Low:** Sarcasm, hidden irritation, and emotional intent cannot be inferred safely from redacted structure.

### Participant B — findings

- **High:** Also short and casual, but slightly more expanded and visibly expressive.
- **High:** Higher rates of emoji, all-caps, questions, acknowledgement, support, and repair markers.
- **Medium:** More often ends windows (20 of 39) and maintains continuity after friction.
- **Low:** Specific affectionate or vulnerable tone cannot be assessed because the relevant material was excluded.

---

## 5. Interaction Findings

| ID | Finding | Evidence | Confidence |
|---|---|---|---|
| F1 | Short bursts are the default unit; paragraphs are exceptional. | ~65–69% safe messages ≤3 words; long messages ≤1.4% | High |
| F2 | Strict turn alternation is not required; same-speaker bursts are common. | 277 consecutive vs 223 alternating transitions; alternation rate 0.446 | High |
| F3 | A opens more; B responds/closes more. | Initiators A 30 / B 9; enders A 19 / B 20 | High |
| F4 | Humour is acknowledged lightly rather than escalated. | 11 playful/light windows; laughter rates similar; no sampled laugh→laugh/excitement chain | Medium |
| F5 | Emoji can be reciprocated, but is not constant. | 5 emoji→emoji/excitement transitions; emoji rates 2.1% / 5.4% | Medium |
| F6 | Repair is brief and followed by continuation. | 12 support/repair windows; 15 repair→continue transitions | Medium |
| F7 | Topic transitions are implicit, not announced. | Adjacent-message lexical-overlap medians were 0 for both same- and different-speaker pairs | Low–Medium |
| F8 | A long turn is usually followed by a compact turn. | Long rates low; 7 long→short transitions in sampled windows | Medium |
| F9 | Questions are selective; continuous questioning is not the main continuity mechanism. | Questions 2.4% / 3.9% safe; only 9 direct question→reply transitions in sampled windows | Low–Medium |
| F10 | Pauses are normal and should not be over-read. | Minute-level timestamp precision; median gap 0s, p90 480s | Low |

---

## 6. Complete-Sequence Observations

Ten sampled windows were reviewed structurally. Recurring shapes:

1. **Ordinary:** A medium/short opener, several short A follow-ups, then a short B response. High confidence.
2. **Playful/light:** 23-message alternating burst with occasional emoji/laughter flags and mostly short turns. Medium confidence.
3. **Confusion/clarifying:** 28-message window with embedded questions, uncertainty flags, and repeated short repair markers; conversation continues. Medium confidence.
4. **Support/repair:** Short alternating turns, a brief repair marker, then normal continuation. Medium confidence.
5. **Short-burst:** One participant sends 4–5 short turns before the other replies compactly. High confidence.
6. **Distracted/paused:** Inferred only from longer gaps inside otherwise short windows. Low confidence.
7. **Serious shift:** Inferred from reduced emoji/slang and increased directness/length; sensitive windows excluded. Low–Medium confidence.

These observations support **pacing, sequencing, and tonal-density mechanics**. They do not support phrase copying or emotional inference.

---

## 7. What Makes It Feel Natural

1. **Effortless:** Turns are cheap to produce; shared context is assumed.
2. **Familiar:** Small attention signals replace repeated explicit politeness.
3. **Unforced humour:** Humour emerges from timing and light markers, not a quota.
4. **Implicit:** Meaning is carried by sequence, not by every message standing alone.
5. **Tone-aware:** Shifts are detected by clusters of cues, not single keywords.
6. **Fluid seriousness/silliness:** Mood changes through feature-density changes rather than announcements.
7. **Spontaneous:** Uneven bursts and occasional pauses feel live.
8. **Natural failure mode:** Uniform paragraphs, repeated questions, forced emoji, and over-explaining break the feel.

---

## 8. Translation to CARLA

CARLA should implement **mechanics**, not resemblance:

- compact default replies
- response length matched to input type
- immediate thread continuity
- one focused question only when needed
- brief repair after misunderstanding
- unforced, drop-instantly humour
- grounded emotional acknowledgement
- natural stopping points
- user-approved memory with provenance
- independent identity and hard boundaries

Explicit anti-goals: no statistical resemblance target, no phrase copying, no impersonation, no manufactured affection, no relationship history assumption.

Detailed rules and synthetic examples are in `CARLA_CONVERSATIONAL_GUIDE.md`; the personality synthesis is in `CARLA_PERSONALITY.md`.

---

## 9. Current Implementation Inspection

Files inspected: `app.py`, `db.py`, `tools.py`, `persona.md`, `static/index.html`, `.env`/`.env.example`, `requirements*.txt`, tests, and existing docs.

### What is already correct

- Persona file is loaded from `JARVIS_PERSONA_FILE` and injected into the LLM system prompt.
- Conversations and messages persist in SQLite; multiple conversations are supported.
- Memories are explicit, SQLite-backed, and have timestamps/source/status fields.
- Server-side tool permission checks exist in `tools.py`; the model cannot self-authorize.
- OpenAI-compatible provider config is separate from application logic.
- Provider failures are caught instead of returning HTTP 500.
- Local rule mode and existing notes/reminders/devices tools still work.
- Tests cover conversation persistence, memory CRUD, prompt composition, permissions, and failure handling.

### Why the conversational experience may still feel generic

1. **Persona is vibe-only, not interaction mechanics.**
   `persona.md` lists lowercase/slang/emoji guidance but does not encode pacing decisions, repair patterns, topic bridging, humour drop rules, or ending behavior. The model receives "short/casual" but not "when to be short, when to stop, how to recover."

2. **Prompt layers overlap and partially conflict.**
   `SYSTEM_PROMPT` already says "concise", "natural", "avoid filler", "match tone". `persona.md` repeats "short replies are common", "mostly lowercase", "casual", and also repeats identity/boundary rules. On small local models, duplicated and partially competing instructions tend to produce safe, flat, generic text.

3. **Identity/safety rules are duplicated in two places.**
   Identity appears in `SYSTEM_PROMPT` and again in `persona.md`. This is good for safety redundancy but bad for prompt economy and can blur the intended separation between immutable policy and configurable style.

4. **Generation settings are fixed and conservative.**
   `temperature=0.3` is hard-coded, with no `max_tokens`, `top_p`, or penalty configuration. Low temperature plus tool schemas often yields cautious, repetitive, assistant-like phrasing. There is no separate setting for tool-heavy vs conversational turns.

5. **History is a flat 20-message window.**
   `db.get_recent_messages(..., limit=20, conversation_id=...)` provides immediate context but no token budget, no summarization, and no relevance weighting. Long threads lose early context abruptly.

6. **Tool results are not persisted into conversation history.**
   Only user/assistant messages are stored. After a tool call, later turns have no durable record of what was done unless the assistant text mentions it. This weakens continuity.

7. **Memory retrieval is keyword-only and bare.**
   `db.search_memories` injects matching content as `- [type] content`. It does not include provenance, timestamp, or confidence in the prompt, and it cannot resolve semantic relevance. This can feel either irrelevant or oddly authoritative.

8. **Provider/status behavior is confusing.**
   Health `mode` is derived only from whether `OPENAI_API_KEY` is set, not whether the provider is reachable. During this session, a `.env` overwrite set an empty key and CARLA correctly showed local mode; after restoring the Ollama key, chat failed because Ollama was not running there. The UI cannot distinguish "not configured", "configured but unreachable", and "reachable".

9. **Error messages leak raw exception text.**
   `chat_with_llm` returns `f"sorry, i couldn't reach the model right now ({e})..."`. Endpoint details and raw provider errors can appear in chat.

10. **No adaptive register.**
    Every message gets the same generic style block. There is no lightweight cue from the current message/recent turns that says "casual", "technical", "emotional", "confused", or "safety-critical".

11. **Local fallback is long and template-like.**
    The no-key rule mode prints a multi-line capability list. It is useful, but its cadence is not aligned with the short-response guide.

12. **No streaming.**
    Replies appear all at once, which makes even well-written text feel less immediate.

13. **Tests validate prompt assembly mechanically, not conversational quality.**
    `test_personality_prompt_composition` formats `SYSTEM_PROMPT` directly; it does not assert what `chat_with_llm` actually sends to the provider or evaluate style outcomes.

---

## 10. Prioritized Implementation Plan

> **Status:** P0-1 through P0-4 were approved and implemented after this analysis. A small synthetic conversational evaluation suite was added as part of P0. P1 and P2 remain unimplemented.

### P0 — Fix trust and prompt foundation

**P0-1. Stabilize provider configuration and status**

- Stop instructing users to `copy .env.example .env` over an existing working `.env`.
- Add a setup note for Ollama vs cloud providers.
- Health endpoint should report: configured provider/model, configured vs reachable, and local-rule fallback state.
- Sanitize provider errors; do not return raw exception strings to chat.

Acceptance:
- Health distinguishes `not_configured`, `configured_unreachable`, `reachable`.
- A provider outage returns a short, non-sensitive message.
- Existing `.env` is not overwritten by docs or setup steps.

**P0-2. Consolidate system prompt construction**

Introduce one builder that composes ordered layers:

1. immutable identity/safety
2. tool permission policy
3. runtime context
4. configurable style/interaction rules
5. relevant explicit memory with provenance

Remove duplicated identity/boundary text from `persona.md` or mark it clearly as non-authoritative guidance. Keep `persona.md` style-only.

Acceptance:
- Prompt test verifies layer order and that identity appears once as policy.
- Persona file changes cannot remove or weaken safety/tool rules.
- No contradictory "short/casual" instruction repeated more than needed.

**P0-3. Add interaction-mechanics block to active prompt**

Add a compact block derived from this analysis:

- default compact reply; expand for task/emotion/ambiguity
- match user register
- one question only when needed
- brief repair + continue
- light humour only when invited, drop immediately
- no reflexive "anything else?"
- natural stopping point

Acceptance:
- Prompt composition test includes each rule.
- Synthetic eval cases show short replies to short inputs and expanded replies to technical inputs.

**P0-4. Make generation settings configurable**

- Add `JARVIS_TEMPERATURE`, `JARVIS_MAX_TOKENS`, and optionally `JARVIS_TOP_P`.
- Suggested starting point: chat turns around 0.4–0.6; tool-heavy turns lower. Validate locally rather than assuming.
- Add a token cap to prevent rambling.

Acceptance:
- Env overrides are tested.
- No hard-coded temperature remains in the chat call.

### P0 implementation status (completed)

- **P0-1:** `env_setup.py` creates `.env` only when missing; launcher and README use it. `/api/health` reports `mode`, `provider_status`, model, base-URL configuration, and generation settings. Provider errors are sanitised.
- **P0-2:** `app.py` now builds the system prompt from ordered layers: identity/safety, tool policy, interaction mechanics, configurable style, runtime context, and explicit memories. `persona.md` is style-only.
- **P0-3:** The active prompt includes compact-reply, register matching, one-question, repair, humour drop, topic bridging, and natural-stopping rules.
- **P0-4:** `JARVIS_TEMPERATURE`, `JARVIS_MAX_TOKENS`, `JARVIS_TOP_P`, and `JARVIS_LLM_TIMEOUT` are validated and used by the LLM call. No generation setting is hard-coded in the chat call.
- A small synthetic eval suite covers casual conversation, humour, emotional awareness, topic continuity, short replies, and natural endings. It uses no export material.

---

### P1 — Improve conversational continuity

**P1-1. Context budget and summarization**

- Replace fixed 20-message slice with a token-aware recent window.
- Keep the latest user message always.
- Optionally add a user-visible conversation summary after long threads; do not auto-summarize silently.

Acceptance:
- Long conversation test proves prompt stays under budget and retains last N turns.
- Summary, if added, is visible/editable.

**P1-2. Persist tool results for continuity**

Store tool-call/result records in conversation history as non-displayed or lightly displayed events, so later turns know what happened.

Acceptance:
- A tool action followed by "did that work?" can be answered from stored context.
- Tool results are not duplicated as user/assistant text.

**P1-3. Lightweight tone/register detection**

Use deterministic heuristics on current message + last few turns to emit a `conversation_mode` hint: casual, task, emotional, confused, playful, safety-critical. Inject as one short prompt line.

Acceptance:
- Tests cover each mode.
- Mode hint cannot override safety or tool policy.

**P1-4. Memory provenance in context and UI**

Include source, timestamp, status, and confidence when relevant memories are injected. Show the same fields in the memory panel.

Acceptance:
- Memory CRUD test checks provenance fields.
- Prompt context includes provenance without exposing secrets.

**P1-5. Expand the privacy-safe conversational eval set**

A minimal synthetic suite was added in P0. Extend it with locally stored dialogues for:

- repair after misread
- no impersonation
- humour drop-off
- tool confirmation language
- provider failure wording

Acceptance:
- Evals run locally with no export data.
- Results are reported as pass/fail per behavior, not resemblance scores.

---

### P2 — Make it feel live

**P2-1. Streaming responses** for lower perceived latency and more natural pacing.

**P2-2. Optional two-part reply rendering** for rare cases where a compact reply genuinely benefits from a short follow-up block. Do not simulate rapid multi-message bursting by default.

**P2-3. Conversation management UX** — rename/delete, clearer new-chat flow, provider status widget.

**P2-4. Full risk-based Permission Engine** from the architecture docs, including standing permissions and user-facing activity history.

**P2-5. Multi-device authentication and isolation** before any non-local deployment. Client-supplied `device_id` is acceptable only for local single-user use.

---

## 11. Limitations of This Analysis

- Redaction preserves privacy but removes semantic nuance; sarcasm, intimate tone, and precise emotional meaning are not recoverable.
- Sensitive filtering is deliberately broad and may over-exclude ordinary messages.
- Timestamp granularity limits timing conclusions.
- Feature detectors are proxies, not intent labels.
- No psychological or relationship conclusions are drawn.
- Findings describe source conversation mechanics, not a target for statistical imitation.
- The P0 implementation changes prompt/config plumbing; they do not by themselves guarantee model output quality. Local manual checks and P1 evaluation work remain useful.

---

## 12. Current Status

**P0 was approved and implemented.** The analysis itself remains unchanged: no source-export content was used in prompts, tests, or docs. P1 and P2 are still awaiting a separate approval and were not implemented.

