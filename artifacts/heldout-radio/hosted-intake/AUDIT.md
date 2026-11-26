# Cedar Signal hosted intake probe

Cloudflare Workers AI ran a focused live probe with IBM Granite `@cf/ibm-granite/granite-4.0-h-micro` against the Cedar Signal brief and two source documents. The probe collected requirements, generated a reusable definition, and ran one trainee-clearance chat turn with that exact definition. The recorded runtime revision was `ed88baf7da01a35c319c54e0e859e92019f304e3`. [Provenance and usage](provenance.json)

| Topic | Observed evidence |
| --- | --- |
| Submitting a recording | Intake marked this supported and quoted the WAV format requirement. The selected quote leaves out the 24-hour deadline and destination folder documented in the source. |
| Reporting faults | Intake marked this supported and quoted the instruction to notify the duty coordinator and record the affected input. The source also covers the threshold for filing an incident. |
| Presenter clearance | Intake marked this supported using the certified-presenter solo rule. The live chat retrieved the trainee-specific rule and answered that a certified operator must be present in the studio. The citation resolves to the studio operations source. |

The generated prompt kept all three topics and preserved the restrictions on editing rosters and submitting files. It contained no invented example rule. It allowed up to five clarification questions, which is broader than the brief’s request for a focused question. [Exact requirements](requirements.json) · [Exact generated definition](agent.json) · [Recorded trainee chat](trainee-chat.json)

The probe used 13 provider requests and 15,016 reported tokens over 88.630 seconds. The recorded input and output token counts correspond to an estimated 48.425 Workers AI neurons, with 179.640 neurons reserved across the two stages. [Budget details](provenance.json)

## Replay the chat

With a Workers AI account ID and token configured in the local process environment, run the generic chat command from the repository root. Keep the definition beside its `sources/` directory so the runner can verify the document hashes. [Cloudflare configuration](../../../deploy/README.md)

```bash
uv run --locked forgeai chat \
  --definition artifacts/heldout-radio/hosted-intake/agent.json \
  --question 'Under what condition may a trainee presenter operate the live console?' \
  --json
```
