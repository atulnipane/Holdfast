# n8n changes for v0.8.1.1

One change, after the engine is rebuilt to 0.8.1.1 (runbook: [`docs/versions/v0.8.1.1/release.md`](../../docs/versions/v0.8.1.1/release.md), Step 4).

**Files this document refers to**

| File | What it holds |
|---|---|
| [`docs/versions/v0.8.1.1/release.md`](../../docs/versions/v0.8.1.1/release.md) | The runbook this change belongs to |
| `n8n/v0.8/new-workflows/Kite – Weekly Synthesis.json` | The workflow as imported in v0.8 |

**IDs used in this document, and where each is defined**

| ID | Means | Defined in |
|---|---|---|
| FX2 | The Saturday synthesis moves after Google's reset | Requirements [`docs/versions/v0.8.1.1/v0.8.1.1-requirements.md`](../../docs/versions/v0.8.1.1/v0.8.1.1-requirements.md), "Action" |

## Kite – Weekly Synthesis: the Saturday schedule (FX2)

| | |
|---|---|
| **Node** | `Saturday 9:30` (Schedule Trigger) |
| **Field** | Trigger Rules → Interval → **Cron Expression** |
| **Old value** | `30 9 * * 6` |
| **New value** | `0 14 * * 6` |
| **Optional** | Rename the node to `Saturday 14:00` (n8n updates its connections itself) |

Save, and leave the workflow **Active**. The first-Saturday report card is sent by the same run, so it also arrives at 2:00 PM.

**Why:** Google's daily Gemini quota resets at 1:30 PM Indian time. At 9:30 AM on Saturday it is still Google's Friday, whose quota the week's analyses have usually used up (21 Nov: nothing could run until the afternoon). At 2:00 PM the quota is fresh.

**Not changed:** the old 9:00 AM news digest (Kite – Weekly Digest) keeps its time.
