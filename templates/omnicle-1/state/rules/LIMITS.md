# Limits (each number has its reason beside it)

## Tiers
| Tier | Agent tool + model | Use for |
|---|---|---|
| {{TIER_LOW}} | {{TOOL_AND_MODEL_LOW}} | lookups, formatting, simple edits, checklists |
| {{TIER_MID}} | {{TOOL_AND_MODEL_MID}} | ordinary cards, document drafts, scripts |
| {{TIER_HIGH}} | {{TOOL_AND_MODEL_HIGH}} | main session, judges, cutters, hard cards (WHY required) |

Baseline tier for cards: {{TIER_LOW}}. Above it, the card says WHY.

## Numbers
- Max concurrent workers: {{MAX_WORKERS}} (reason: machine and subscription capacity); 2 slots held back for judges.
- Card size: about 8 files (reason: one goal, judgeable in one read).
- Handover at {{CONTEXT_BUDGET}} of the main session's context window (reason: leave room to write the handover).
- Start prompt budget: {{START_PROMPT_KB}} KB (reason: every session pays it).
- Worker wall time by tier: low {{WALL_LOW}} min, mid {{WALL_MID}} min, high {{WALL_HIGH}} min.
- Fix rounds per card: 1.
