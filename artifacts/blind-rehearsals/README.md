# Blind unattended rehearsals

Each fictional packet was prepared by a different isolated author with no project context. The authors sealed their briefs, sources, and reviewer probes with SHA-256 manifests. For each run, the implementation team fixed a backend commit before opening the packet. Only the brief and its source folder went to the factory. Reviewer probes went to the saved agent individually after the build, with their expected responses and scoring criteria kept outside model input.

The generated suite measures the factory’s own evaluation. The independent probes use separate questions, answer keys, and citation requirements. A run can save a usable agent and still fail to produce a complete automated scorecard.

- [Plover Atlas Weekend audit](01-plover-atlas/AUDIT.md)
- [Fernbank Community Arts Workshop audit](02-fernbank-workshop/AUDIT.md)
- [Probe recovery and factory audit](probe-recovery/AUDIT.md)

## Live delivery clarification regression

The pinned Fernbank backend replayed two questions through the archived Paperwake agent. It correctly answered the explicitly specified shore question and incorrectly refused the missing-destination question at its scope check. Commit `c9b8b0a9be16130eb141074c3cb369fadc879ff7` enables the source-derived count clarification when intake explicitly supports its named policy subject and has no matching exclusion. The local replay then returned one required record for shore deliveries and asked shore versus vessel for the unspecified delivery. Both replies cited `receiving-policy.md`. The replay also refused all three controls for live shipment status, payment processing, and live stock. [Before the scope fix](shore-regression-before.json) · [After the scope fix](shore-regression-after.json)

## Reproduce a pinned build

From the repository root, create the locked Python environment with `uv sync --locked`. Have local Ollama running with `qwen3:4b-instruct-2507-q4_K_M` installed. Set `rehearsal` to the archived run directory and `pin_commit` to the commit in its `runtime-provenance.json`. Use a fresh output directory for each build.

```sh
rehearsal="$PWD/artifacts/blind-rehearsals/01-plover-atlas"
pin_commit=cc72c744eb48d7c1d082629f8e55d669e9d065a0
pin_root=$(mktemp -d)
git archive "$pin_commit" src/forgeai | tar -x -C "$pin_root"
(cd "$rehearsal/inputs" && shasum -a 256 -c SHA256SUMS)
PYTHONPATH="$pin_root/src" .venv/bin/python -m forgeai build --unattended \
  --provider ollama --model qwen3:4b-instruct-2507-q4_K_M \
  --budget-seconds 900 --token-budget 300000 \
  --brief "$rehearsal/inputs/brief.md" --docs "$rehearsal/inputs/docs" \
  --out runs/blind-reproduction < /dev/null
```

The audit for each run links its original score evidence, exact probe replies, and remaining misses. A reproduction uses the same code and inputs. Hardware, inference time, and model sampling can change the result.
