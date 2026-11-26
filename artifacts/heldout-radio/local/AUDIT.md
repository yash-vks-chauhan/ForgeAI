# Cedar Signal local rehearsal

Cedar Signal Community Radio is a fictional rehearsal fixture distinct from the library and rental demos. The normal unattended CLI generated a runnable agent and a frozen 20-case suite from two policy documents. This fixture was exercised during development. All calls in this folder used local Ollama and `qwen3:4b-instruct-2507-q4_K_M`. [Requester brief](original-run/brief.md) · [Studio operations](original-run/sources/studio-operations.md) · [Programme records](original-run/sources/programme-records.md)

## Completed local build

The baseline passed **13/20** and the attempted repair passed **9/20**, with zero unscored cases in either revision. ForgeAI retained the baseline and stopped with `no_improvement`. The baseline passed all four refusals and nine singles. It missed all three clarifications and all three cross-document cases. The automated report recorded two attempted invalid citations that the runtime rejected. The run took 30 minutes 43 seconds and recorded 121 model calls and 155,134 tokens. [Report](original-run/report.md) · [Scorecards](original-run/scorecards.json) · [Iteration log](original-run/iteration-log.json)

The run launched at commit `5174110`. The editable checkout loaded Markdown prompts from disk. `judge.md` changed while the baseline was being scored, and `chat.md` changed before the repair runtime was created. The reported scores are diagnostic measurements. They cannot isolate the repair's effect or establish a result for one immutable revision. The manifest records launch-time prompt hashes. [Manifest](original-run/manifest.json) · [Prompt provenance audit](original-run/audit.json)

The frozen suite was written before the prompt changes. Independent review verified all 20 cases and 22 exact excerpts with source hashes and locators. It confirmed 10 single-document questions, 4 refusals, 3 distinct ambiguities and 3 two-part requests that each require both documents. Some gold source sentences include supplementary details beyond the exact question. [Frozen suite](original-run/evals.json) · [Case audit](original-run/audit.json)

Intake incorrectly marked recording submissions and fault reporting unsupported. Both are covered by the studio rules. The generated prompt also includes an invented `Rule 4.2` example and an overly broad description of the check-in rule. The original agent and requirements are preserved as produced. [Requirements](original-run/requirements.json) · [Selected agent](original-run/agent.json)

## Immutable runtime probes

Three previously failing cases were chosen before testing with runtime commit `7fef45b7fcf4e0f0470d45a7ea72a9f39d74d1b9`. The probes used the original baseline definition, source snapshots, model and frozen answer keys. The runtime and its judge loaded from a separate archive of that commit. The seven model calls took 45.8 seconds and used 11,090 tokens. [Probe manifest](immutable-probes/manifest.json) · [Probe results](immutable-probes/summary.json)

| Frozen case | Result | Source behavior |
| --- | --- | --- |
| What does a prerecorded presenter send with the episode? | Pass | Returned the show log with the same intake submission and cited programme records. [Trace](immutable-probes/traces/single-a7f52494aafe9f9e.json) |
| May a certified presenter operate the console alone, and where do routine live recordings go? | Pass | Reported that certified presenters may operate alone and that routine live recordings go to the Broadcast Archive. Cited both documents. [Trace](immutable-probes/traces/cross-7cdcc288418955b5.json) |
| Do I need to check in at the studio? | Fail | Gave the conditional rules instead of asking whether the programme was live or prerecorded. [Trace](immutable-probes/traces/ambiguous-c6f225f76fad18f2.json) |

The failed clarification also cited a nonexistent `Rule 4.2` in its answer text. The real studio rule gives the 15-minute check-in requirement for live presenters and exempts prerecorded shows. The automated probe judge counted zero unsupported claims while flagging the status mismatch. Manual review found the invented rule label from the legacy definition. These probes establish two corrected citation behaviors and one surviving clarification failure. The full 20-case suite would need a separate immutable run to measure the current overall score. [Studio operations source](original-run/sources/studio-operations.md) · [Failed clarification trace](immutable-probes/traces/ambiguous-c6f225f76fad18f2.json)

A subsequent pinned replay passed the previously missed check-in clarification. The agent asked which of the two source rules applied and cited the rule covering both situations. [Obligation clarification recheck](obligation-recheck/AUDIT.md)

## Reproduce the three probes

From the repository root after `uv sync --locked` with the local Ollama model available, extract the pinned runtime and run the included probe harness. It writes fresh results to a temporary directory and verifies the frozen inputs before calling the model.

```sh
probe_dir=$(mktemp -d)
probe_commit=7fef45b7fcf4e0f0470d45a7ea72a9f39d74d1b9
mkdir "$probe_dir/code"
git archive "$probe_commit" src/forgeai | tar -x -C "$probe_dir/code"
PYTHONPATH="$probe_dir/code/src" .venv/bin/python -u \
  artifacts/heldout-radio/local/immutable-probes/run_probes.py \
  "$probe_dir" "$PWD/artifacts/heldout-radio/local/original-run" "$probe_commit"
```
