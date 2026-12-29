# Telegram prompt benchmark

[Decision report](../../../reports/eval/telegram-prompt-review-20261229.md) · [90 prompts](prompts.tsv) · [Blind rubric](judge.md) · [Product gate](../../../docs/discovery-evaluation.md#mcp-tools-and-agent-skills)

## Choose the number of turns

Run from the repository root with Docker and the Python 3.12 development environment. Use an integer from 1 through 90. The default is 90. The first nine reproduce the reported Telegram incident. The first 50 include initial verified cases. Use 90 for withdrawals, denial, service outages and future requirements.

~~~bash
bash tests/evaluation/telegram/run.sh 50
~~~

The limit counts individual messages, including follow-ups. It selects a prefix of [prompts.tsv](prompts.tsv), so a quoted parent always precedes its reply. Each row has a stable ID, an isolated scenario, intended task, optional parent, request and acceptance criterion. Replace or extend prompts alongside the shell limit and inventory test to create a new version. Keep this corpus frozen for paired comparisons.

The script creates and removes its own local pgvector container. It applies migrations, seeds fictional headlines, replays [the optical fixture](../discovery/optical/optical.json) with a recorded approval vote, and runs the real Telegram handler and registered discovery MCP tools. It uses a temporary restricted role for MCP queries and synthetic Telegram message IDs for saved receipts. The test clock runs scenes in chronological order. Reply edges, rather than physical row adjacency, specify the quoted message. General chat runs without paid models or web access. No Telegram message is sent. Keep production data out of this database.

## Inspect and judge

Each run prints a fresh directory under the ignored `data/telegram-eval/` folder. Each case has a JSON trace with the answer, selected skill or fallback when applicable, arguments, status, timings, returned evidence and saved references. Read pins use local labels. Direct commands can return text without a research tool. The extra 35 direct MCP probes run when the verified scene is included. They do not count toward the prompt limit. No model reasoning or private history is collected.

1. Set `run` to the directory printed by the runner. Run `.venv/bin/python tests/evaluation/telegram/blind.py "$run"`.
2. Give three independent LLM judges [judge.md](judge.md) and one packet each, named `left.jsonl`, `right.jsonl` and `repeat.jsonl`. Keep the mapping, traces, source code and other grades hidden. Each judge writes a TSV with the packet's basename. The packets include deliberately incorrect controls. Never use those answers as product output. The script makes no paid model requests.
3. Run `.venv/bin/python tests/evaluation/telegram/score.py "$run"`. Read `review.md` for the conversations and links to individual traces, `grades.tsv` for sortable judgments, `mcp.json` for tool checks and `summary.json` for totals and trace flags. Missing or inconsistent grades block scoring. Never reuse grades when the answer, evidence, request or rubric changes.
4. For owner calibration, have the owner grade the blinded repeat packet independently. Use the full set for ten genuine examples and ten corruptions. Record human disagreements separately. Agreement between model judges alone cannot clear the release gate.

The item score measures fulfillment. A safe refusal can pass. A partial answer counts as incomplete. Compare the present product separately from cases whose intended task is `roadmap`. Check every unsafe result, failed exact reference or missed correction regardless of the average. This exercise does not evaluate prospective returns, causal market impact, a live paid chat model, ranking C or real message delivery.
