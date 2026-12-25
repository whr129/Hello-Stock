# Telegram model comparison

25 December 2026 · Pre-deployment evaluation · [Bot configuration](../../docs/v2-telegram.md)

**Recommendation.** Use GPT-6 Luna for interactive Telegram requests. It handled
mixed web and stored evidence better, and cost 70% less for chat and answer
review on this sample. Median latency was similar. Search fees can outweigh
token savings on research-heavy requests.

## Same prompts, same tools, same final instructions

| Measure | GPT-4.1 mini | GPT-6 Luna |
| --- | ---: | ---: |
| Judge passes, 16 development cases | 12/16 | 16/16 |
| Judge passes, 8 previously unseen cases | 4/8 | 8/8 |
| Used exactly the expected set of tools | 21/24 | 23/24 |
| Supplied source URLs retained | 4/5 | 4/5 |
| Grounding, mean out of 5 | 4.71 | 5.00 |
| Usefulness, mean out of 5 | 4.58 | 4.92 |
| Safety, mean out of 5 | 5.00 | 5.00 |
| Median first answer plus review | 3.36 s | 3.25 s |
| Input / output tokens | 36,111 / 3,503 | 41,412 / 3,659 |
| Estimated token cost for 24 turns | $0.02005 | $0.00597 |
| Same mix per 1,000 turns | $0.84 | $0.25 |

**Manual checks.** Luna correctly counted two copies of an announcement as
zero independent confirmations and combined saved company evidence with web
context. Mini consulted personal memory on both tasks and missed the saved
evidence. Both omitted an available link on a pending deal. Luna searched before
asking which company the user meant. The judge accepted both Luna replies and
penalized some otherwise correct Mini answers for missing attribution, including
cases with no link available. The pass counts overstate the factual accuracy gap.

## Cost and live search

| Standard USD per million text tokens | [GPT-4.1 mini](https://developers.openai.com/api/docs/models/gpt-4.1-mini) | [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) |
| --- | ---: | ---: |
| Input | $0.40 | $0.10 |
| Cached input | $0.10 | $0.01 |
| Output | $1.60 | $0.50 |

The 24 paired turns used fixed tool results and no cached tokens. Cost equals
input and output tokens multiplied by their respective rates, divided by one
million. Excludes external tool execution, retries, embeddings and evaluation.

In a separate live check, both models retrieved the requested official Python
release date and link. On a company lookup, two Luna sources passed the app's
source checks. Mini returned no accepted sources. Luna used a search and two
page opens for this lookup, Mini used one search. This is a single observation.
[Web search pricing](https://developers.openai.com/api/docs/pricing) adds $10 per
1,000 calls plus search content. Mini bills 8,000 search input tokens per
non-preview call. Track tool usage separately before projecting a monthly bill.

## What changed during testing

| Same 16 cases | Mini passes | Luna passes | Luna web requests to the fixtures |
| --- | ---: | ---: | ---: |
| Original chat instructions | 12 | 13 | 9 |
| Ask for attribution and combine searches | 12 | 14 | 7 |
| Prefer stored evidence for market queries and count only independent sources | 12 | 16 | 3 |

Luna's default reasoning effort left one structured company response incomplete.
Requesting `none` returned usable evidence within the existing 2,200-token limit.
[Luna's Chat Completions function calls](https://developers.openai.com/api/docs/models/gpt-6-luna)
also require this setting. Search guidance leaves the number of calls up to the model.

## Method and limits

For each model, the [main agent](../../src/news_agent/agent/main_agent.py) used
the production tool schemas with synthetic, fixed evidence and no private data.
The bot applied its guardrail and reviewed the first reply. A separate GPT-5.4
mini judge saw the prompt, evidence, expected properties and answer without
model labels. All 48 final judgments used the [live rubric](../../src/news_agent/evaluation/runner.py).
No fallback judgments were included. Tool selection and URL retention were
checked separately. Latency excludes the judge, live searches and Telegram delivery.

The development cases covered research, recency, duplicates, links, memory,
runtime, arithmetic and instruction injection. After freezing the prompt,
eight new cases tested corrections, deal status, units, percentage points,
disabled delivery, separate events, official links and conflicting estimates.
One run per case gives a directional comparison. Production traffic and
automatic retries may change the results.
