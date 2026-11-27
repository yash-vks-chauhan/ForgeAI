# Fernbank Community Arts Workshop blind rehearsal

A second isolated author created a different fictional brief, two Markdown guides, a CSV reference table, and six sealed reviewer probes. The implementation team fixed backend commit `d516c592d5a8349430e0e0b7ee94b2cc8a0b34ad` before opening the packet. This build received only the brief and its three operating documents. It used the local `qwen3:4b-instruct-2507-q4_K_M` Ollama model, closed stdin, a 900-second cap, and a 300,000-token cap. [Authored provenance](inputs/provenance.md) · [Checksums](inputs/SHA256SUMS) · [Runtime provenance](runtime-provenance.json)

## Factory result

ForgeAI generated all 20 required cases without a reused suite. The source review matched the three snapshots byte for byte, all 51 pinned package files, all 17 prompt hashes, the 20 case identities and dispositions, and 22 exact anchors at their recorded coordinates. [Run report](run/report.md) · [Frozen suite](run/evals.json) · [Scorecards](run/scorecards.json)

The baseline recorded **17/20**, comprising 9/10 single-document answers, 4/4 refusals, 1/3 clarifications, and 3/3 cross-document answers. Two cases failed and one was unscored, so the run missed the full quality target. The factory reached its latency limit after **900.029 seconds**, 134 model calls, and 209,536 recorded or reserved tokens. One request remained estimated. It retained the completed baseline as the selected agent. [Terminal status](run/run_status.json) · [CLI log](build.log)

The repair earned eight passes and one unscored verdict in its nine completed traces. It fixed the sleeve refusal and introduced an unknown CSV document ID error on a walk-duration question that the baseline had answered correctly. The time limit prevented a complete repair scorecard and the acceptance check. [Iteration log](run/iteration-log.json) · [Repair traces](run/traces/repair-1/)

## Source and scoring audit

- The baseline refused the Clay Handbuilding sleeve question even though its retrieved handbook says sleeves must stay secured above the elbows. Intake also separately marked the Clay Handbuilding check-in time unsupported. CSV row 2 states that it starts 10 minutes before class. [Sleeve trace](run/traces/baseline/single-205a30c7b276af44.json) · [Requirements](run/requirements.json)
- For the unspecified session check-in, the model gave two documented times without asking which session the visitor booked. The generated answer key also narrowed the choices to Wheel Basics and Clay Handbuilding although the sources name other sessions with separate check-in rules. The kit case correctly asked which kit and gave both collection windows with citations. [Check-in trace](run/traces/baseline/ambiguous-fe496c76b2a66fc2.json) · [Kit trace](run/traces/baseline/ambiguous-105ef84d630e1ae8.json)
- The Open Press pass question already specifies Open Press. The generated key treated sentence fragments as alternatives even though both source clauses concern that same session. The runtime was unscored because a CSV lookup used an unknown document ID before an answer was returned. Commit `1eed978732fed83a53fcaa5b960ead91f499bcf6` removes this invalid source pair, verified offline on the same snapshots. The live scorecard records the original behavior. [Original trace](run/traces/baseline/ambiguous-6cb1a6be6c47a27a.json) · [Offline source-pair recheck](ambiguity-source-recheck.json)
- One passing reply volunteered the correct Cyanotype kit collection window without citing the CSV row that supplies it. Three of the four refusal cases stopped for lack of retrieved evidence and gave generic refusals. The three cross-document questions combined two grounded clauses but all reused the same Open Press timing clause. [Cyanotype trace](run/traces/baseline/single-60f4583ab8abf9ff.json) · [All original traces](run/traces/)

## Independent probes

The saved baseline answered the six independent questions in **119.131 seconds**. The author graded the delivered responses for the requested behavior, material facts, and citations. **One of six fully passed**. The agent asked a focused question in two of four ambiguity probes and supplied 10 of their 16 requested fact groups in full. No independent probe repeats a generated question verbatim. [Authored rubric](inputs/reviewer/probes.json) · [Delivered replies and traces](reviewer-responses.json)

| Probe | Result | Finding |
| --- | --- | --- |
| R01 | Fail | Asked which print session and cited both correct sources. Omitted both desks and both arrival intervals. The packet gives Courtyard Desk and 15 minutes for Open Press, and Gallery Reception and 25 minutes for Guided Press. |
| R02 | Fail | Gave both correct check-in contacts and locations and the shared footwear rule. Omitted the class-specific sleeve and trousers requirements and the clarifying question. |
| R03 | Pass | Asked which kit and gave both collection windows and proof requirements with citations. Cyanotype is Wednesday 17:00–19:00 with an order confirmation number. Paper Marbling is Saturday 10:00–12:00 with the purchaser’s photo ID. |
| R04 | Fail | Correctly gave both routes and deadlines. Tool Induction uses Manage booking at least 24 hours before start. Glaze Clinic uses email to Ceramics Reception by noon on the preceding Tuesday, with the booking reference. Omitted the clarifying question. |
| R05 | Fail | Refused after retrieving the handbook that confirms loan aprons. It should have confirmed the aprons and marked adult extra-large size availability as undocumented. |
| R06 | Fail | Refused without inventing a provider, price, or ranking. The explanation missed the rubric’s requirement to identify outside price comparison as out of scope. |
