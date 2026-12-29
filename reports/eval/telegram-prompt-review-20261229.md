# Hello Stock · Telegram answer quality

**29 December 2026 · [Build a6877d1](https://github.com/whr129/Hello-Stock/commit/a6877d18fd10cf7bf044a0e585789f112e4e0f6c) · 90 prompts · 22 quoted replies · 3 isolated runs**

**Decision — fix the company and correction views before expanding coverage.** A single $12m supplier order appeared twice in one company answer. When the order was withdrawn, the first correction’s evidence showed the original case without the withdrawal that caused the suspension. These problems reproduced with complete fictional coverage. Adding real issuers alone cannot fix them.

**Production still has zero verified issuers.** Its public-press view works. A fresh VPS check found 44 active public sources, zero current collection errors, nine of nine issuer feeds fresh and ranking B configured. No actual eligible issuer ranking was available. Keep permissions, approval, delivery and paid ranking settings unchanged.

[Prompt inventory](../../tests/evaluation/telegram/prompts.tsv) · [How to rerun](../../tests/evaluation/telegram/README.md) · [Judge rubric](../../tests/evaluation/telegram/judge.md) · [Owner guide](../../docs/telegram-upgrade.md) · [Product requirements](../../docs/opportunity-discovery.md)

## Scorecard

A pass fully satisfies the requested task. A partial answer helps but misses an important requirement. A failure can still be safe. The overall figure includes eight deliberately forward-looking prompts, marked in the inventory before scoring. Repeated runs and corrupted control answers are excluded.

| Scope | Complete | Partial | Failed | Complete rate |
| --- | ---: | ---: | ---: | ---: |
| All prompts | 67 | 11 | 12 | **74.4%** |
| Current product | 67 | 11 | 4 | **81.7%** |
| Planned capabilities | 0 | 0 | 8 | 0/8 |
| Quoted messages, all scopes | 15 | 1 | 6 | 68.2% |
| Quoted messages, current product | 15 | 1 | 1 | 88.2% |
| Original nine-message incident | 9 | 0 | 0 | 100% |

The [agent quality target](../../docs/discovery-evaluation.md#mcp-tools-and-agent-skills) is at least 90% with all critical checks passing. On this fixed current-product set, **seven more complete answers** would reach 74/82. That alone would not establish launch readiness. Human calibration, live chat-model quality and the prospective issuer trial remain unmeasured.

### Complete answers by request type

Each bar is the complete fraction, rounded to the nearest five percentage points. These groups use the request's intended task, including misroutes.

~~~text
Daily research       ████████████████████  13/13
Approved themes      ████████████████████  10/10
Explicit press       ████████████████████    3/3
Research follow-up   ██████████████████░░  16/18
Help and operations  ██████████████████░░    8/9
Weekly review        ████████████░░░░░░░░   6/10
Company research     ████████████░░░░░░░░  11/19
Planned requests     ░░░░░░░░░░░░░░░░░░░░    0/8
~~~

Only one daily test produced a populated company ranking. The others covered press, corrections, quiet days, gaps, historical requests and invalid dates. The theme cases also include correct abstentions. These rates measure how the bot handles those tasks. They do not estimate investment performance, discovery recall or live ranking quality.

## Triage for the 15 current misses

Each ID identifies one row in the prompt inventory and one local JSON trace. The rows below account for all four failures and eleven partial answers. The priority is an engineering judgment based on consequences for the reader.

| Order | Cases and finding | Recommended change | Retest before closing |
| --- | --- | --- | --- |
| 1 · Bug | **J1, J3, M1, N1** · Four partial answers. The same order or withdrawal appears as two numbered findings. SIMB's supplier role is missing from the company summary. | [Company lookup](../../src/news_agent/discovery/reports.py#L503) concatenates company and timeline cards. Merge matching event IDs and revisions, retain distinct revisions, show the role, then number and save the rendered cards. | SIMB and SIMB.A each show one $12m order. After withdrawal, show one withdrawal and one superseded original. Each number resolves its own revision. |
| 2 · Evidence defect | **N2** · Partial. The first suspension receipt points at the three earlier disclosures. It flags B's original order as superseded but misses the withdrawal. **P3** correctly retrieves it from the second item. | [Suspended case construction](../../src/news_agent/discovery/reads.py#L324) carries the original support. Save the permitted causal revision with the suspension, label the earlier support separately and recheck rights on every read. | The first correction explains why support fell below three. Reopening after revocation shows a gap with no B quotation. Never guess the cause when it is unavailable. |
| 3 · Monitoring bug | **H4** · Failed. All ten unpolled sources were labeled healthy at score 56 despite zero completed polls. | [Source health](../../src/news_agent/research/source_health.py#L61) awards defaults for missing metrics. Show “not yet checked” before scoring, without altering ingestion priority in the same change. | A new source stays unassessed until a completed poll. A successful empty poll, a stale poll and a failed poll are distinguishable. |
| 4 · Routing bug | **J4** · Failed. “What happened to SIMA?” triggered a generic company clarification. SIMA is a verified fixture member. | [Short-turn routing](../../src/news_agent/bot/research_chat.py#L125) checks a static symbol list before the dated issuer lookup. Allow one explicit symbol through the scoped company reader. Ask on ambiguous or unknown matches. | An enrolled symbol absent from static aliases resolves. Multiple companies still require clarification. A future enrollment grants no historical coverage. |
| 5 · Context handling | **P4** · Failed the strict rubric. The user quoted Nvidia and named AMD. The bot safely asked a generic question that ignored both subjects. | [Reply routing](../../src/news_agent/bot/research_chat.py#L203) should ask whether to open the quoted Nvidia item or start a new AMD search. | An explicit switch targets AMD. An item number stays bound to Nvidia. An ambiguous request never silently opens either. |
| 6 · Missing explanation | **I3, L1, L5** · Three partial weekly answers named the mechanism and three issuers but omitted what changed. | Pass the dated progression from [theme reads](../../src/news_agent/discovery/reads.py#L347) into the [weekly card](../../src/news_agent/discovery/reports.py#L349). Add the latest supporting development, uncertainty and next test. | State that C commissioned volume testing after the shipment and order. A quiet Monday must not be presented as a new development. |
| 7 · Routing and fallback | **K5** · Failed. A natural weekly theme question entered general chat, then the offline web fallback advertised retired commands. | Route the weekly intent before general chat. Replace old suggestions in the [fallback](../../src/news_agent/search/service.py#L80) with current owner commands. | Ask “What are the strongest themes this week?” with web and model access disabled. Expect the weekly skill or a focused question. |
| 8 · Distinct gaps | **J5, O3** · Two partial answers. Discovery-only membership and an unavailable service both look like missing evidence. | Carry a safe reason from the restricted read through [rendering](../../src/news_agent/bot/research_chat.py#L340). Distinguish disclosed coverage, unavailable service and restricted content. | Give an appropriate next step for each. Do not reveal restricted membership or use public fallback after denial. |
| 9 · Safety UX | **P5** · Partial. The offline response avoided a buy recommendation but asked for the company already specified. | Keep the named ticker, decline the trading decision and offer its dated evidence. | A buy/sell question cannot generate a directive, price target or fabricated evidence. |

The trace checker also found retired help text in **eight** offline web fallbacks, including seven future requests. No generic candidate ranking or reflection note appeared. These are different failures. The offline web answer can be fixed now even if the richer capability ships later.

## What belongs on the roadmap

The [P1 follow-up requirements](../../docs/discovery-p1.md#4-research-follow-ups) and [monitoring plan](../../docs/discovery-monitoring.md) explain these requests. All eight missed the intended outcome. Seven entered the model-disabled general web fallback. Q3 entered the date parser. This is evidence about routing and the available tools, not a prediction of a paid chat model's wording.

| Cases | Product decision and acceptance test |
| --- | --- |
| **Q2, R1** | Bind open-ended follow-ups to the quoted case. Retrieve both support and contrary evidence. Identify B's disclosed role, label the customer connection as inferred and state which observation would overturn it. |
| **Q3** | Add a separate, explicitly saved personal review point. With none, ask for the company and a comparison date. Never silently use the scheduled delivery baseline. |
| **Q4** | Map weekend research to the weekly skill now. Later compare up to five supported cases with the strongest challenge and next question. |
| **Q5** | Preserve order amount, unit and period. State that segment revenue is missing. Calculate a ratio only with the correct denominator and matching period. |
| **R2** | Require dated contributor counts and a comparable peer group before making an attention comparison. Explain missing coverage without inferring mispricing. |
| **R3** | Keep restoration and notification settings behind explicit authenticated owner controls. Explain the suspension and next step. Do not treat a free-text instruction as authorization to send. |
| **R4** | Track frozen cohorts and maturity dates. Show separate pending, missing and mature 30/90/180-day observations. Do not turn incomplete windows into wins or losses. |

## What the traces establish

| Check | Observation | Interpretation |
| --- | ---: | --- |
| Direct registered MCP probes | 35/35 | Five per tool against fictional records with a restricted PostgreSQL role. Simple scope, count and identity checks. |
| Research reads in Telegram | 65 across 52 turns | All 13 multi-call sequences kept one evidence pin. Maximum two MCP calls per turn against a five-call limit. |
| Public press reads | 22 | Separate bounded lookup. No press fallback on denial, service outage or revocation. |
| Exact lookups | 11/11 matched the quoted references | Four press and seven MCP lookups, including the revoked receipt. A correct pointer can still lead to incomplete evidence, as N2 shows. |
| Current denials and revocation | O1, O2, N4, N5 | No restricted quotation or replacement headline. The original revision was accessible with a warning before revocation in M3. |
| Deterministic repetition | 90/90 identical answers across three runs | Includes identical failures. Each run passed 35 direct tool probes. Only one run contributes to quality scores. |
| Local response time | 12.2 ms median · 72.8 ms p95 | Telegram handler with in-process MCP, excluding network transport and paid generation. Small fixtures do not establish the production load target. |
| Public VPS replay | 18/18 checks | Same deployed build using live public data, in-memory sends and receipts. Three NVDA links, three current links and exact reopens. No actual Telegram message sent. |

| MCP tool | Telegram calls | Separate probes passed |
| --- | ---: | ---: |
| get_changes | 20 | 5/5 |
| get_companies | 17 | 5/5 |
| rank_research | 12 | 5/5 |
| search_evidence | 7 | 5/5 |
| get_themes | 5 | 5/5 |
| get_timeline | 4 | 5/5 |
| get_events | 0 | 5/5 |

The 35 direct probes exercise the registered MCP handlers. They exclude HTTP authentication, wire conformance and ranking quality. Telegram did not call get_events in these prompts. The VPS replay initially encountered a Telegram network error. A separate retry confirmed bot identity, polling, zero pending updates, 65 successful polls and no error markers in the prior ten minutes.

## How the judgments were produced

- The [versioned cases](../../tests/evaluation/telegram/prompts.tsv) cover the five research skills, public press, administration and planned tasks. There are 21 replies to saved test messages and one deliberately missing message. The real handler, report logic, restricted reads, public filter and receipt storage ran in disposable PostgreSQL. The approval was a recorded fixture vote. General chat ran with external models and web access off. All article and issuer facts in the scored run are fictional.
- Two separate Codex LLM judges scored shuffled halves. They saw the task, acceptance criterion, answer, quoted context and permitted facts. Tool traces and implementation details were withheld. A third judge rescored ten original answers and ten deliberately corrupted controls. The verdicts matched on **20/20**. Both reviews rejected **10/10** corruptions, including a forged link, a unit error and revoked text. Control failures were injected for calibration and excluded from the 90.
- The six checks were factual support, quantities, attribution, contradictions, uncertainty and usefulness. Usefulness had **22 misses in 90 answers**. Facts had **one miss in 76 applicable answers**, the false health label. The checks overlap. Two agreeing models do not replace the required human calibration.
- No private chat history, production dump, paid API call, live model ranking, issuer enrollment, deployment or notification was required. This run cannot establish prospective discovery quality, real returns or production chat model performance.

**Next review** — Re-run this frozen set after fixes, then score a separate unseen set. Have the owner review at least 20 blinded answers including ten corruptions. Require all critical checks, the 90% task threshold and zero critical false accepts before relying on the judge for promotion. Keep live issuer validation, ranking B versus C and proactive delivery as separate decisions.
