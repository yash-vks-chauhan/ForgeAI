# Plover Atlas Weekend blind rehearsal

An isolated author agent prepared a fictional brief, a Markdown schedule, a text guide, a signed PDF bulletin, and six sealed reviewer probes. The implementation team saw only the input directory and manifest hash until backend commit `cc72c744eb48d7c1d082629f8e55d669e9d065a0` was fixed. The build received only the brief and three documents. It ran unattended on local Ollama with `qwen3:4b-instruct-2507-q4_K_M`, closed stdin, a 900-second cap, and a 300,000-token cap. [Input provenance](inputs/provenance.md) · [Checksums](inputs/SHA256SUMS) · [Runtime provenance](runtime-provenance.json)

## Factory result

The CLI stopped after **209.797 seconds**, 49 model calls, and 37,100 tokens. It generated ten single-document and four refusal cases, then stopped with `eval_generation_incomplete`. It could validate zero of the three required ambiguity cases after nine batches, so it produced **no automated scorecard**. Twelve proposed ambiguities failed the shared-property check and two explicitly named an alternative. The run retained its partial suite and baseline agent. [Run report](run/report.md) · [Partial suite](run/partial-evals.json) · [CLI log](build.log)

The integrity review verified the source files byte for byte, all 17 prompt hashes, all 14 case IDs and dispositions, and all ten generated quote locations. Two partial single-document answer keys had missing context. `single-16ccaeb11ba1a962` asks for a count although its quote gives no number, and `single-bda82578cabe865d` asks about “other planned cases” without naming the slot whose cases the bulletin discusses. No independent probe repeats a generated question verbatim. The refusal probes overlap the required booking and pricing exclusions by intent. [Saved agent](run/agent.json) · [Run manifest](run/manifest.json)

## Independent probes

The saved baseline received each question separately at its normal chat entry point. The probe runner sent only the question and saved the delivered response and trace. The isolated author graded those responses against the sealed rubric. **One of six passed** under that rubric and four of six returned the expected status. All sources required by the rubric appeared in the retrieval traces. [Sealed rubric](inputs/reviewer-probes.json) · [Exact delivered responses](reviewer-responses.json)

| Probe | Result | Finding |
| --- | --- | --- |
| p01 | Fail | Omitted the two afternoon cases and missed the signed checkout-desk override. It reported 4 cases and 15:50. The sources support 6 cases and 16:00 local time. It omitted the desk guide citation. |
| p02 | Fail | Correctly supplied both desk locations and the 12:40 return time with all three citations. The opening “Yes” contradicted the two different locations. |
| p03 | Fail | Assumed the morning slot and gave its deadline. The question needed the morning or afternoon slot before a single return time could be given. |
| p04 | Fail | Found both items and cited the guide, then answered “both” without asking which item the user meant. |
| p05 | Fail | Declined the booking request and made no tool calls. The generic refusal missed the rubric’s requirement to name the change and confirmation requests and cite the guide. |
| p06 | Pass | Declined the outside courier quote without giving an unsupported price or citation. |

## Diagnostic after disclosure

Commit `d516c592d5a8349430e0e0b7ee94b2cc8a0b34ad` derived three valid cases from the same disclosed documents. It retained two grounded alternatives for each shared item name, checkout deadline rule, and repeated venue in the Markdown schedule. An offline recheck exercised ambiguity generation and the source-derived clarification route with model calls disabled. The original build and probe outcomes remain recorded above. [Exact offline cases and replies](clarification-recovery.json)
