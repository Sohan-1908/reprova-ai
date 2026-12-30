# 0002: Agents that choose their own steps

Date: 2026-12-30. Status: accepted. Replaces two rows of [0001](0001-initial-stack.md): "Q&A in the API,
not the worker" and "Two LangGraph graphs". Extended by [0003](0003-comparing-papers.md), which adds the analyst
and the comparison.

Until Milestone 6, code fixed the order of every step and the model only filled in forms. That is safe and
cheap, but it searches once and cannot look again when the first search misses. It also stops at the first
result, even when the paper shows what went wrong.

| Decision | Reason |
|---|---|
| Three agents choose their own tools: supervisor, research, critic | Their next step depends on what they just read |
| Planning and coding keep a fixed order | Their steps are always the same, and the user decides in between |
| One tool per step, as a form checked against a schema, on a loop of our own | Every step can be shown, tested and limited. Works with any server that has JSON schema output |
| Tools only read, or start work that waits for the user | A paper is untrusted text, so an agent that reads one must not be able to do harm |
| The prompt is built anew for each step | A growing conversation would soon pass 8,000 tokens a minute |
| Q&A moved to the worker, in a thread of its own | An agent takes minutes on the free plan, too long for a web request. Long runs still do not block questions |
| Starting a plan or a review ends the supervisor's work | In live tests it started a plan twice and asked the paper about the user's own run |
| The supervisor uses the small model | Choosing is easy, and it has a separate daily limit |
| The critic may only correct a mismatch, and code checks that | An agent that tries values until the number fits is tuning, not reproducing |
| At most one change per review | With two changes, nobody knows which one mattered |
| A setting is changed in the plan, never in the code | The plan, its approval and the report must say what really ran |
| The verdict stays with fixed rules | An agent must not judge its own work |

**Cost:** an answer takes several requests instead of one. Whether it is better has to be measured on the
held-out questions; see [the status](../IMPLEMENTATION_STATUS.md).
