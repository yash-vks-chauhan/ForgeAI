# Run evidence

The replacement walkthrough is pending the final UI. The reports below document earlier development runs. [Final demo checklist](../FORGEAI_PLAN.md#final-ui-and-demo-checklist)

The [completed library demo](library-completed/AUDIT.md) scored 19/20 with all four refusals passing and zero unscored cases. It reused a reviewed frozen suite of previously generated cases. The audit records a judge error and unsupported details that the judge missed.

A [separate unattended library build](library-direct/AUDIT.md) generated all 20 cases from scratch. Both its baseline and targeted repair scored 16/20. It kept the baseline on the tie. The audit verifies the generated evidence and records the remaining clarification, tool-selection, and judging problems.

The [library runtime replay](library-direct/runtime-replay/AUDIT.md) scored 20/20 on that same generated suite after the clarification and availability fixes. The independent audit records a renewal qualifier that the automated check did not require.

The [conditional policy recheck](conditional-policy-recheck/AUDIT.md) passed three focused library and rental questions. The replies retained the due-date condition, the overdue-renewal restriction, and the difference between requesting and confirming a rental extension.

The [earlier local library run](library/report.md) recorded 13 passing cases, six failures, and one unscored case. It reached its 30-minute budget after scoring nine alternate-prompt cases. The library sources leave branch opening hours unspecified.

The [library prompt tournament](library-tournament/tournament.json) scores both prompts on the same 20 frozen cases. The separate continuation reused the nine recorded alternate traces and evaluated the remaining eleven. Each prompt passed 13 cases, so the baseline won the tie.

The [equipment rental demo](rental/report.md) contains the original inputs, generated requirements, agent and variants, audited frozen suite, iteration log, scorecards, and per-case traces. The selected run recorded 14 passing cases, three failures, and three unscored cases. Its [audit](rental/audit.json) describes the tested scope and remaining intake limitations.

A [fresh rental browser build](rental-browser/AUDIT.md) scored 19/20 with one unscored refusal. The browser used a local single-service frontend and API with live Workers AI inference. It downloaded the complete run ZIP and displayed the ₹4,700 itemized quote with its two source locators and calculator citation.

A [rental frozen-suite replay](rental-replay/AUDIT.md) ran the saved agent on the same 20 cases with the updated runtime and judge. The automated score moved from 14/20 to 18/20, with one refusal failure and one unscored clarification. The separate audit also found source-attribution errors in three passing answers. The replay missed the full quality target.

A [live scope check](rental-replay/scope-recheck.json) confirmed that the updated runtime asks which light the user means and cites both matching rows. It also refused a room-booking question that a separate test agent was explicitly told to exclude, even though its sources contained booking rules.

The [itemized chat check](rental/itemized-chat-check.json) exercises the saved rental definition with the updated runtime. It records the CSV lookup, all three calculator values, and the two source citations for a three-day, two-unit quote.

The [live tool registry check](tool-registry-live.json) records a time-zone-aware current date and a two-day Open-Meteo forecast through ForgeAI's validated tool contracts.

The [ship-spares rehearsal](ship-spares/AUDIT.md) used one frozen suite across the original approved catalogue, overlapping revisions, and the approved replacement. The three-unit quote moved from USD 360 to a clarification with zero tool calls, then to USD 405. The regression reports identify the stale expectations and retain the original verdicts.

`judge-calibration.json` records a live Granite judge test on four authored calibration fixtures outside the generated suites. The same fact passed in a concise answer and a verbose answer with reordered context. A wrong number and an invented citation failed. The judge receives one answer at a time without the agent version, and the runtime checks quote boundaries and citation IDs in code.

`budget-stop.json` records a real CLI build with a one-token budget. ForgeAI held back the first model request and saved the stop reason and usage.

`requirements-checkpoint.json` records a live interactive build with three clarification responses. The verification operator declined the reviewed requirements, and the build stopped before agent generation and evaluation.

The [checkpoint approval and edit check](checkpoint-approval/AUDIT.md) records a separate live build with a synthetic review operator. ForgeAI rechecked the newly requested shuttle schedule, marked it unsupported, and generated a scoped agent. The agent passed all three focused checks.

`rental-regression.json` records a live replay of a development suite after the LED Work Light rate changed from INR 450 to INR 465. The regenerated agent cited the new rate. ForgeAI replayed the exact frozen questions and identified the cases with stale evidence, along with regressions against still-current expectations.

The [Cedar Signal rehearsal](heldout-radio/local/AUDIT.md) exercised the unattended factory on a different fictional corpus. The local build generated 20 validated cases, kept its 13/20 baseline, and rejected a weaker repair. The audit documents prompt edits during that live run and a separate immutable replay of three failed cases. The [hosted intake and chat check](heldout-radio/hosted-intake/AUDIT.md) verifies fault reporting, recording submission, and a cited answer about trainee clearance.

The [pinned Cedar Signal release rehearsal](heldout-radio/local-pinned/AUDIT.md) generated and scored 20 cases in a fresh unattended Ollama build from one fixed commit. It finished in 9 minutes 2 seconds and scored 18/20 with all four refusals passing. A [focused recheck](heldout-radio/local-pinned/clarification-recheck.json) verified fixes for both missed clarifications and replayed all four refusals. A [separate chat replay](heldout-radio/local-pinned/multipart-recheck.json) verified both citations in the original three-part conversational question.

The [blind unattended rehearsals](blind-rehearsals/README.md) use independently authored synthetic briefs and source packets sealed until the backend commits were fixed. Each audit distinguishes the factory’s generated suite from separate, sealed reviewer probes and preserves the original replies and misses.
