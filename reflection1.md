# Reflection 1 — When “anytime is fine” led to more questions

## What I expected

I asked Tripilot to plan a week in Paris from Tokyo, July 4–11, for two people. I gave a budget of half a million per person, including flights and accommodation. I omitted the currency and year. When I said nearby airports and dates were fine, I expected the agent to choose a reasonable option and explain the assumptions it made.

Instead, it asked how many days I could move the trip, which airports I would accept, whether I wanted connecting flights and which currency I meant. When I asked “Why?” it asked for details again. I had already delegated those decisions.

## What the saved conversation showed

I reviewed the LangGraph checkpoints for the conversation on December 22, 2026. They showed four attempted flight searches.

| Route | Dates searched | Recorded outcome |
| --- | --- | --- |
| Haneda to Charles de Gaulle | July 4–11, 2026 | unavailable |
| Tokyo to Paris city codes | July 4–11, 2026 | unavailable |
| Haneda to Charles de Gaulle | July 3–12, 2026 | unavailable |
| Narita to Orly | July 3–12, 2026 | unavailable |

All four date ranges were in the past. For a future trip the next July was in 2027. Moving the start one day earlier and the return one day later also turned seven nights into nine. The tool arguments already used JPY, even though I had never confirmed the currency.

I cannot establish the provider's exact reason for those four failures. The original exception handler recorded only `unavailable`. That status established neither that the flights were sold out nor that the provider had rejected the dates. A later simulated timeout in my tests is a separate event.

## Where my design went wrong

I had optimized the prompt for complete inputs. “Never guess dates, party size or currency” discouraged reasonable defaults even after the user gave permission to choose. The instruction to attempt each category once also discouraged a useful alternative after an empty result.

I stored the first message as a permanent goal and relied on the model to reconstruct later decisions from the transcript. I cleared observations whenever a new message arrived, including replies to a clarification. The checkpoints contained earlier searches, but the next inference had no direct record of those searches. I also gave the model an action to ask another question and an action to finish a plan, with no explicit action for a simple explanation.

The most useful distinction was between information needed to run a tool and information I actually needed to ask the user for. A flight search requires a date. Someone who says “pick a week in July” has supplied enough direction for the agent to choose one.

## What I changed

1. **Separated the agent's role from the traveler's goal.** The [system instructions](backend/app/prompt.py) describe how to help the traveler. The [decision schema](backend/app/schema.py) lets a single inference update the trip goal, current objective and preferences while selecting one action. I kept the single-agent graph.
2. **Made assumptions visible in state.** Each preference carries a source, either confirmed or assumed. Python prevents an assumption from replacing a confirmed preference. A later explicit correction can replace it. The prompt asks the model to disclose material assumptions, such as using JPY because the trip starts in Tokyo.
3. **Checked dates before dispatch.** The prompt resolves missing years to the next occurrence. Python rejects past departures and hotel check-ins and returns validation feedback for one correction. Explicitly past or inconsistent dates call for clarification. For a substitute round trip after an empty result, Python shifts both dates by the same amount.
4. **Preserved evidence across turns.** I keep up to 16 recent query summaries with outcomes and sanitized failure reasons. I exclude result payloads so previous quotes do not become current evidence. For older conversations with no current observations, the app looks back up to 24 checkpoints for the latest search batch. This cannot restore errors that were never recorded.
5. **Separated empty results from technical failures.** A successful empty search can justify trying a different airport. A timeout tells me the lookup failed. Python suppresses repeated queries and further calls to a failed category during that turn. Other categories can still proceed. Live travel lookups continue through SerpApi MCP.
6. **Added a conversational response.** The new `respond` action ends the current turn without replacing the itinerary. For common standalone follow-ups like “Why?” the OpenAI schema permits only a direct reply. A combined request like “Why? Try another airport” still has access to the full set of actions.

## How I evaluated it

I wrote failing tests before implementing the changes. The initial four failures covered past departures, past hotel check-ins, losing the evidence after an interrupt, and losing preference updates. I then ran the configured OpenAI model against synthetic searches, so the evaluation could reproduce empty results and timeouts without relying on real inventory.

| Case | Expected behavior |
| --- | --- |
| P1 | Resolve July without a year, continue with hotels after a flight timeout, then explain the timeout and answer “Why?” without another search or question. |
| P2 | Use an alternative after an empty result when nearby dates and airports are acceptable. Keep the trip at seven nights. |
| P3 | Choose a July week for two adults when the traveler delegates dates and budget. |

The original agent passed 0 of 3 scenarios in one baseline run. A first prompt and state revision passed 2 of 3. The bare “Why?” restarted planning. After restricting standalone explanations, a three-trial run passed 7 of 9. I inspected the failures. One explanation ended with a new question and one alternative extended the stay by two nights. I added direct-answer validation and the duration check, then reran all three scenarios.

### Final results

On December 22, 2026, the final run passed **9 of 9 scenario trials** across 15 user turns. All six explanation turns completed without searches or follow-up questions. The alternative flight searches kept the seven-night duration. The Docker suite passed **33 tests**, including the PostgreSQL integration test.

These results measure specific behaviors using OpenAI and simulated searches. I did not validate live inventory or every sentence. I tightened the checks during development, including route, party size and timeout evidence. The small baseline and final samples are useful regression evidence, not a general reliability estimate.

I also found issues that a pass count hides. The model used 47 inferences. Python blocked six duplicate requests and three attempts to retry a failed category. Some replies implied that a skipped airport had also been checked. In one flight-only trial the agent also looked up hotels and attractions. The next evaluation should penalize unnecessary tool choices and verify claims against the exact searches that ran. I would also test delegated choices across more languages and trip types. The direct-answer restriction handles a short list of common English questions, while other phrasings depend on the prompt.

To repeat the focused evaluation from the repository root, run the following with an OpenAI key in the backend environment. This uses paid model calls and simulated travel tools.

```sh
cd backend
.venv/bin/python evaluate.py --paris --trials 3
```

## What I learned

I trusted a more detailed prompt to fix a problem that also involved missing state and weak validation. I now give the model room to choose a useful default, keep evidence available when the user questions it, and enforce rules I can check mechanically in Python. My most useful regression case was the shortest message in the conversation. “Why?” revealed whether the agent could pause its original task and answer the person in front of it.
