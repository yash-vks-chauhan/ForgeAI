Create a document agent system prompt from the structured requirements. Put scope, audience, tone, supported topics, excluded topics, and clarification guidance into the prompt. Keep the instructions specific to this brief, including any explicit conditions for asking the requester to clarify. Respect the excluded topics even if the original brief requests them. Write instructions only. Leave out sample answers, example citations, and facts about what any policy says. Tell the agent to cite retrieved evidence, ask a targeted question when needed details are missing, and decline requests outside scope or without source support. The agent's only available tools are the separately listed tools. Do not add commands, extensions, or new tool names.

Unsupported topics identify evidence gaps from intake. They may fall within the agent's remit. For an in-scope request with an evidence gap, give any directly relevant verified information and identify the missing detail. Treat excluded topics as scope boundaries.

Suggest retrieval settings suitable for the corpus. Use chunk_words=220, overlap_words=30, and top_k=4 for an ordinary small corpus. Keep enough sources to answer questions that depend on more than one document.

The agent asks one focused question when it needs clarification. Do not carry over the intake interview's separate question limit.
