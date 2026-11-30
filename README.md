<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/design/forgeai-symbol-dark.svg">
    <img src="web/design/forgeai-symbol.svg" alt="" width="64" height="64">
  </picture>
  <h1>ForgeAI</h1>
  <p><strong>Build and test AI agents with your own documents.</strong></p>
  <p>Give ForgeAI a brief and source files. Get a runnable agent with citations you can open and an evaluation you can review.</p>
  <p>
    <strong><a href="https://forgeai-si16.onrender.com/">Open ForgeAI</a></strong>
    · <a href="#try-it-in-the-browser">Try a sample</a>
    · <a href="#run-locally">Run locally</a>
  </p>
</div>

<a href="https://forgeai-si16.onrender.com/">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/images/sample-workspace-light.webp">
    <img src="docs/images/sample-workspace-dark.webp" alt="ForgeAI's Paperbridge Library sample with a recorded answer alongside the cited borrowing policy." width="1440" height="790">
  </picture>
</a>

## What ForgeAI does

ForgeAI builds document-grounded assistants for jobs such as answering policy questions and looking up prices in a catalogue. It checks what the sources cover, tests how the generated agent answers, and keeps the evidence behind its verdicts.

1. **Build from a brief.** Describe the agent’s job and add Markdown, text, CSV, or searchable PDF files. The Sources view lists indexed documents and flags gaps where the brief calls for information the files do not cover.
2. **Review the checks.** ForgeAI generates a fixed set of evidence-backed test cases for direct answers, cross-document questions, clarifications, and refusals. It scores the agent and can try targeted repairs against the same cases. Build results shows passed, failed, and unscored checks so you can inspect individual outcomes.
3. **Test in chat.** Ask a question and open the cited passage, PDF page, or CSV row behind the answer. In the signed-in workspace, chats are grouped under their agents.
4. **Revise or export.** Update sources to draft a new version and replay earlier checks, then review and approve the revision. Download a run ZIP with the agent definition, source snapshot, evaluation cases, scorecards, and available traces.

<details>
<summary>See the builder, Sources, Test chat, and Build results</summary>

| Build an agent | Sources |
| --- | --- |
| [![Agent brief and uploaded documents](web/design/landing/build-light.webp)](web/design/landing/build-light.webp) | [![Indexed documents and a flagged gap for branch opening hours](web/design/landing/sources-light.webp)](web/design/landing/sources-light.webp) |

| Test chat | Build results |
| --- | --- |
| [![Paperbridge Library answer with an expanded citation](web/design/landing/chat.webp)](web/design/landing/chat.webp) | [![Example evaluation showing a failed check and the ZIP download action](web/design/landing/checks.webp)](web/design/landing/checks.webp) |

These workspace screenshots use the fictional Paperbridge Library example. The results shown are from that example run.

</details>

## Try it in the browser

Open ForgeAI and choose **Examples** in the top navigation. [Open ForgeAI](https://forgeai-si16.onrender.com/)

- **Paperbridge Library** shows cited answers about book returns and overdue charges. Choose the branch-hours question to see how the sample handles a gap in the supplied policy.
- **Ship spares** shows catalogue lookup, quantity-based quotes, and what happens when two approved revisions disagree about the price.

The samples replay recorded answers without requiring an account or uploads. Sign in with Google to build with your own documents. Saved agents and chats belong to your account in that browser profile. Download a run ZIP for a portable copy. The hosted app may take a moment to wake up.

## Run locally

You’ll need Python 3.12 with SQLite FTS5, Node.js 22.12 or newer, uv, and Ollama. [Install uv](https://docs.astral.sh/uv/) · [Download Ollama](https://ollama.com/download)

Clone the repository, start Ollama, then run the API from the repository root.

```sh
uv sync --locked
ollama pull qwen3:4b-instruct-2507-q4_K_M
uv run --locked forgeai serve
```

In a second terminal, run the web app and open the local URL Vite prints.

```sh
npm --prefix web ci
npm --prefix web run dev
```

The backend is Python and FastAPI, with SQLite FTS5 retrieval and inference through local Ollama or Cloudflare Workers AI. The web app uses React, Vite, Tailwind CSS, shadcn/ui, and Vue Bits.

[CLI and evaluation guide](docs/usage.md) · [Deployment and authentication](deploy/README.md) · [Recorded run evidence](artifacts/README.md)
