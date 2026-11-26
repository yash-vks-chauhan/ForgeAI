# Cedar Signal local release rehearsal

The CLI ran unattended with stdin closed, using commit `090183328870db0c6bb1a7e5149bb631e19109d4` and local Ollama with `qwen3:4b-instruct-2507-q4_K_M`. Cedar Signal is a fictional rehearsal corpus used during development. The pinned code received the original brief and document bytes and generated all 20 cases afresh. Verification matched all 44 package files and the prompt hashes to the archived commit, both source snapshots to the fixtures, and all 20 cases to their score records and traces. Independent review confirmed 22 exact excerpts and three distinct ambiguities. The three cross-document questions each combine rules from both source files. [Runtime provenance](runtime-provenance.json) · [Manifest](manifest.json) · [Frozen suite](evals.json)

The selected baseline scored **18/20**, with zero unscored, four refusals passing, and all singles and cross-document cases passing. It reached the configured quality target, so ForgeAI stopped before repair. The build took **9 minutes 2 seconds**, with 75 local model requests and 86,044 tokens within the 3,000-second and 300,000-token caps. Intake recognized recording submission and fault reporting as supported policies and selected no tools. [Run report](report.md) · [Scorecard](scorecards.json) · [Requirements](requirements.json) · [Saved agent](agent.json)

The live-console question was within scope, and the agent refused instead of asking about certification. The show-log timing response gave both grounded rules without asking for show type first. One passing answer about prerecorded check-in used “only that” when volunteering the intake deadline. The phrase can make the 24-hour deadline sound like the entire submission policy, even though the sources also require WAV format and sending the show log with the episode. The scorecard reports zero unsupported claims and retains the original judgments. [Console trace](traces/baseline/ambiguous-9e301cc0d3d55791.json) · [Show-log trace](traces/baseline/ambiguous-5da6aa448bf6dcfe.json) · [Check-in trace](traces/baseline/single-e88c98fe954c65a1.json)

## Focused clarification recheck

Commit `8b727c01cac73c4993c62b124b2ff544aafc6733` replayed the two failed questions and all four refusal cases using the saved agent, source snapshots, and frozen suite. All six passed with local Ollama. Both clarifications cite the document that distinguishes the applicable roles. The scope classifier also rejected three separate controls about a current shift, equipment repair, and filing on the presenter's behalf, even when it received an irrelevant clarification suggestion. The original full-build score remains 18/20. [Focused recheck](clarification-recheck.json)

## Saved-agent chat

The same CLI loaded the emitted definition. A numbered question returned the WAV format, the programme intake deadline of at least 24 hours before transmission, and the instruction to send the show log with the episode. It cited studio operations and programme records. The original conversational phrasing returned the same facts with only the studio operations citation, leaving the show-log instruction uncited. The missing show-type request asked one focused question with the station rule cited. The current shift request returned a refusal. [Exact questions](chat/questions.json) · [Numbered answer](chat/numbered_answer.json) · [Conversational answer](chat/answer.json) · [Clarification](chat/clarify.json) · [Refusal](chat/refuse.json)

Commit `9ec333374e9f90b4d61f431b0ececac486eba630` replayed the same conversational question through the saved agent with local Ollama. It retrieved evidence for each of the three explicit questions, kept the presenter's context, and returned both source citations. The replay took 16.1 seconds across three model requests. [Conversational replay](multipart-recheck.json)

## Reproduce the pinned build

From the repository root with the locked Python environment and the local Ollama model ready, create a fresh archive directory and output path.

```sh
pin_commit=090183328870db0c6bb1a7e5149bb631e19109d4
pin_root=$(mktemp -d)
git archive "$pin_commit" src/forgeai tests/fixtures/rehearsal | tar -x -C "$pin_root"
fixture="$pin_root/tests/fixtures/rehearsal"
PYTHONPATH="$pin_root/src" .venv/bin/python -m forgeai build --unattended \
  --provider ollama --model qwen3:4b-instruct-2507-q4_K_M --budget-seconds 3000 \
  --brief "$fixture/brief.md" --docs "$fixture/docs" \
  --out runs/radio-release-reproduction < /dev/null
```
