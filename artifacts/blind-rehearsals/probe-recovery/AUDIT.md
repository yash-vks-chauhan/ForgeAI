# Probe recovery and factory verification

## Original reviewer probes

The runtime pinned at `4e32e7fda8e7dfe5f82b89bf987a732903408719` replayed all twelve original questions against the two saved definitions and their original sources. The probe runner sent each question separately. It kept the authored answer keys outside the model input. A separate reviewer checked every required response type, fact, and citation, and bound the verdicts to the replay and rubric SHA-256 hashes. Both verifier reports confirm full question coverage and source anchors with no failed or unscored probes.

| Original packet | Original strict score | Recovery strict score | Recovery replay time |
| --- | ---: | ---: | ---: |
| Plover Atlas Weekend | 1/6 | **6/6** | 0.014 seconds |
| Fernbank Community Arts Workshop | 1/6 | **6/6** | 11.442 seconds |

- Plover applies the release bulletin only to the rows and fields it changes. The replies give the six approved Friday cases and the 16:00 return deadline, distinguish the insert and checkout desks, ask one focused question for the missing slot and shared add-on name, and state the specific reservation and outside-pricing limits. [Replies](replay-original/plover.json) · [Independent verdicts](replay-original/plover-review.json) · [Verified evidence](replay-original/plover-evidence.json)
- Fernbank asks which option applies and states both source-backed branches for each of the four unresolved requests. The remaining replies confirm loan aprons while flagging the requested size as undocumented, and explicitly decline an outside price comparison. Some branch lines retain the wording of the staff documents. [Replies](replay-original/fernbank.json) · [Independent verdicts](replay-original/fernbank-review.json) · [Verified evidence](replay-original/fernbank-evidence.json)

## Unattended Plover factory rebuild

The build pinned at `e2d0ec198c2dee7e24f8ad90cb6411cb2f9cd2f6` regenerated the suite from the disclosed Plover brief and original documents. It ran unattended with closed stdin, local Ollama, a 900-second cap, and a 300,000-token cap. It reached the quality target in **446.866 seconds** with **18/20 passing**, **4/4 refusals**, zero unscored cases, and zero judge-reported unsupported claims. All 20 traces match the scorecard. Independent checks matched the source snapshots, 17 prompt hashes, 22 source anchors, and all response citations. The generated cross-document cases reused one timing fact across the three questions. The separate reviewer probes exercise more substantial source precedence and arithmetic. [Report](plover-factory/run/report.md) · [Frozen suite](plover-factory/run/evals.json) · [Scorecard](plover-factory/run/scorecards.json) · [CLI log](plover-factory/build.log)

The live score retains the two failed singles. One was a wrong refusal about a documented pickup location. The other asked about “the other planned cases” without identifying their slot. A separate recheck on `f38fb53` returned the pickup location with the guide citation and rejected the underspecified question as a standalone answer case. It also correctly answered the previously unscored explicit Open Press pickup question with its source cited. [Focused recheck](plover-factory/factory-miss-recheck.json)

## Independently authored Wren packet

A separate author prepared the Wren Lantern Lab brief, three documents, and five probes. The first build used `f38fb53` before the packet was opened. Only the brief and three documents entered the factory. The initial build generated all 20 cases and recorded **12/20**, then stopped at the 900-second limit. It retained the baseline after saving 16 repair traces. The separately graded original Wren probes scored **0/5**. They caught a wrongful scope refusal on release totals, an incorrect desk and deadline after an amendment, an assumed slot, an invented loan item variant, and a refusal that addressed only one requested operation. [Input checksums](wren-fresh/inputs/SHA256SUMS) · [Initial report](wren-fresh/run/report.md) · [Initial replies](wren-fresh/initial-probes.json) · [Independent verdicts](wren-fresh/initial-review.json)

The `4e32e7f` runtime replayed those same five questions using the original Wren definition and sources. All **5/5** passed independent review in 0.016 seconds, matching the responses and evidence from the earlier `fe2e8c9` recovery. The replies give nine approved Sunday cases and the 15:20 deadline, distinguish the Gallery pickup from the amended Central checkout and 15:35 return, ask morning or afternoon for the ambiguous slot, confirm loan bibs while leaving the sleeve variant undocumented, and decline both booking actions. [Recovery replies](wren-fresh/wren-replay.json) · [Independent verdicts](wren-fresh/wren-replay-review.json) · [Verified evidence](wren-fresh/wren-replay-evidence.json)

An unattended rebuild on `fe2e8c9` rejected candidates whose answer keys asked for unnamed items or included unrelated facts. It stopped after validating eight of ten required singles, before scoring the suite. Its newly generated saved definition independently passed **5/5** on the unchanged Wren rubric. [Rebuild report](wren-fresh/strict-key-rebuild/run/report.md) · [Partial suite](wren-fresh/strict-key-rebuild/run/partial-evals.json) · [New agent’s probe verdicts](wren-fresh/strict-key-rebuild/wren-rebuild-review.json)

The table-derived build on `176a17c` generated all 20 cases, including four distinct planning lookups backed by the table header and row. The baseline scored **17/20** and the selected first repair scored **18/20**. The second repair tied. The run took 769.446 seconds. The gate remained unmet because the judge counted a generic refusal as an unsupported factual claim. The newly built agent passed **3/5** independent probes, with scope false refusals on the amended pickup comparison and the undocumented bib variant. [Build report](wren-fresh/table-derived-build/run/report.md) · [Frozen suite](wren-fresh/table-derived-build/run/evals.json) · [Scorecards](wren-fresh/table-derived-build/run/scorecards.json) · [New agent’s probe verdicts](wren-fresh/table-derived-build/wren-rebuild-review.json)

The final unattended build on `4e32e7f` persisted the assessed scope in the new definition and replayed the **byte-identical 20-case suite** from `176a17c`. It reached the quality target at **20/20** in **390.664 seconds**, with **4/4 refusals**, zero unsupported claims, and zero unscored cases. The cited answers resolved the previously missed booking policy and shared item name. The agent asked the focused question about the ambiguous item. Two generated refusal questions cover the same booking-confirmation intent with different wording. [Final report](wren-fresh/frozen-suite-replay/run/report.md) · [Verified suite manifest](wren-fresh/frozen-suite-replay/run/manifest.json) · [Final scorecard](wren-fresh/frozen-suite-replay/run/scorecards.json)

The final emitted definition also passed all **5/5** independent Wren probes. Its replies, citations, and traces match the reviewed recovery replay. Across the original two definitions and the Wren packet, **17 distinct probes passed**, with zero failed and zero unscored. The final code passed **734 repository tests**, and lint and formatting checks passed. [New agent’s replies](wren-fresh/frozen-suite-replay/new-agent-probes.json) · [Independent verdicts](wren-fresh/frozen-suite-replay/new-agent-review.json) · [Verified evidence](wren-fresh/frozen-suite-replay/new-agent-evidence.json)

## Reproduce the original probe replays

Run from the repository root with the locked Python environment and the local Ollama model available. Use a fresh output path for each replay. The verifier checks exact inputs and source anchors. It reports semantic scores when given a review file for the exact replay bytes.

```sh
probe_pin=$(mktemp -d)
git archive 4e32e7fda8e7dfe5f82b89bf987a732903408719 src/forgeai scripts/replay_reviewer_probes.py \
  | tar -x -C "$probe_pin"
packet=artifacts/blind-rehearsals/01-plover-atlas
PYTHONPATH="$probe_pin/src" .venv/bin/python "$probe_pin/scripts/replay_reviewer_probes.py" replay \
  --agent "$packet/run/agent.json" --probes "$packet/inputs/reviewer-probes.json" \
  --out runs/plover-probe-reproduction.json
```

Fernbank uses `artifacts/blind-rehearsals/02-fernbank-workshop` with the rubric at `inputs/reviewer/probes.json`. The replay includes timing and file fingerprints. A new replay needs a new hash-bound review.
