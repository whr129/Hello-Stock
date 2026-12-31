# Which stories deserve a full article?

31 December 2026 · Offline decision record · [Anonymized votes](https://github.com/whr129/Hello-Stock/blob/ae969aa4698a72746e6797959a77638735875e9a/reports/eval/headline-importance-20261231.csv) · [Replay](../../tests/evaluation/importance_probe.py)

**Test broader discovery followed by selective model review. Keep automatic downloads off.**
The proposed approach found **36 more useful headlines with 43 fewer proposed opens**
than the current business screen. The bigger problem was earlier in the process.
Reviewers wanted to open **32 of 160** sampled headlines that no proposed rule selected.

## What changed the decision

Two independent blind LLM reviewers marked a headline useful if it reported a specific,
potentially material business development directly involving a hinted company. Both had
to agree. A third blind agent simulated a decision to open or skip each article.
The agents saw only a randomized ID, ticker hints and headline. They share a model
family, which can inflate agreement. **No live Decisions API calls, downloads or sends occurred.**

| Policy | Model reviews | Proposed opens | Useful | Useful per open | Useful retained¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| High priority only | 0 | 90 | 65 | 72.2% | 33.0% |
| Existing business screen | 0 | 257 | 148 | 57.6% | 75.1% |
| Existing screen, review ambiguous | 167 | 167 | 138 | 82.6% | 70.1% |
| Expanded screen, open all candidates | 0 | 344 | 197 | 57.3% | 100% |
| **Expanded screen, review ambiguous** | **254** | **214** | **184** | **86.0%** | **93.4%** |
| Expanded screen, review every candidate | 344 | 185 | 178 | 96.2% | 90.4% |

¹ Retention covers the 197 useful headlines among the 344 candidates. It cannot
establish recall across the feed. The bot does not open these links today.

The baseline uses the B/B2 business filter before ranking or display limits.
High priority requires a business cue, no detected speculation or opinion, and
either a concrete action or a figure from a recognized source. The expanded
screen also checks leadership, financial distress, regulation and other new
cues. Selective review passes high-priority leads directly and sends the rest
of the shortlist to the simulated reviewer.

- **Widen first.** Extra business cues added 87 candidates, including 49 useful ones.
  Reviewing the existing uncertain group lost 10 useful picks. Reviewing the new group
  recovered 46, giving a net gain of 36. The combined approach found more useful picks
  on each of the five days.
- **Choose the tradeoff deliberately.** Reviewing every candidate saved another 29
  proposed opens but required 90 more reviews and lost six useful picks. High priority
  alone was imperfect, with 25 of 90 lacking consensus.
- **Control syndication before spending.** On December 28, 531 titles shared the same
  prefix before a publisher suffix. The local replay counted them separately.
  A retrospective rule setting aside entertainment cancellations reduced the five-day
  review queue from 786 to 254. None of 14 sampled exclusions was useful. Treat this
  as a diagnostic. Group repeated headlines for a single review and retain each source.
  A matching prefix alone cannot merge verified events.

## What the shortlist missed

| Day in December, ET | Ordinary skips | Useful in 32 sampled skips | Useful via current screen | Useful via expanded selective review |
| --- | ---: | ---: | ---: | ---: |
| 25 | 1,324 | 4 | 27 | 29 |
| 26 | 1,035 | 6 | 15 | 23 |
| 27 | 1,004 | 10 | 18 | 22 |
| 28 | 2,135 | 1 | 35 | 37 |
| 29 | 1,663 | 11 | 53 | 73 |
| **Total** | **7,161** | **32 / 160** | **148** | **184** |

Weighting each day's sample by its share of the skipped pool estimates **18.3%**
of those headlines deserved investigation. Daily variation and repeated coverage
make extrapolating to distinct events unreliable. Manual language review found
22 of the 32 misses were primarily outside English. English misses included reported
security incidents and management changes. Preserve skipped leads for search and
audit a random sample each week, including languages outside English.

**Protect urgent alerts.** In a separate stress test of 84 fictional headlines,
the proposed rules left 7 of 28 immediate-alert cases outside the shortlist.
Misses included debt default, injunctions and emergency monetary policy.
Keep official releases, corrections and the existing urgent alert path independent.
These delivery labels test failure modes and do not define article-reading value.

## Design decision and next check

```mermaid
flowchart LR
    A[Cleaned leads] --> B[Group reposts for review]
    B --> C{Company and business change}
    C -->|Specific| D[Check source permissions]
    C -->|Ambiguous| E[Check model permission and budget]
    E -->|Approved| F[One review per story]
    F -->|Useful| D
    C -->|Low or unclear| G[Keep searchable and sample]
    E -->|Blocked| G
    F -->|Skip| G
    D -->|Allowed| H[Fetch once and check evidence]
    D -->|Blocked| G
```

1. Expand multilingual and incident coverage before making low priority a hard exit.
   Compare against the existing screen on fresh dates. Freeze rules before labeling.
2. Run the actual Decisions API in shadow mode only after approval. The 254 reviews
   imply 1,524 assessments per 30 days at this sample's rate. With the existing
   [shared budget](../../docs/discovery-data-design.md#5-models-and-search), optional work
   stops at $4 of $5. Even with no other spend, that allows about **$0.00262 per
   assessment**. This is a ceiling calculation. Actual spend here was **$0 in API charges**.
3. Before automation, compare unique, supported new events per permitted fetch,
   missed important developments, inaccessible articles, latency and cost against
   the deterministic baseline. Have the owner review disagreements. Headline labels
   cannot establish article quality, truth, novelty, price impact or fetch permission.

## Reproduce and audit

The [GDELT Project](https://www.gdeltproject.org/) Article List archive matched the
100-company registry. Five complete Eastern calendar days contained 9,747 observations.
Taking the latest version of each link per day left 9,627. Display checks left 9,624,
company attribution left 9,484 and unique normalized titles with matching ticker hints
left 8,037. The local title-vector pass found no additional matches. The archive
contains hosts and hashed link keys, without original URLs, PostgreSQL lexemes or
dense embeddings. Repeated stories across dates can count again. These holiday dates
overlap the [ranking experiment](discovery-attribution-20261230.md).

The initial blind sample had 346 rows. A second 172-row review completed the candidate
census after the syndication burst. The final 518 include 344 candidates, 160 ordinary
skips and 14 entertainment exclusions. Reviewers agreed on binary usefulness for
484/518 (93.4%). Counting either positive vote gives 201 useful selections for
expanded selective review versus 174 for the current screen. These are exploratory
results. The extra exclusion was chosen after inspecting volumes.

Run from the repository root with Python 3.12 and the project installed.

```bash
PYTHONPATH=src .venv/bin/python tests/evaluation/importance_probe.py score tests/evaluation/benchmarks/headlines.csv
PYTHONPATH=src .venv/bin/pytest -q tests/evaluation/test_importance_probe.py
```

The CSV uses anonymous sequential IDs. Population is the size of a day and band,
repeated on its sampled rows. M means worth opening, I incidental, C commentary,
N routine and U unclear. The independent simulated review is Y or N.
For a new authorized archive, use `freeze ARCHIVE START END data/NEW-RUN` with an
exclusive end date. Keep `blind.tsv` private. Have reviewers label it separately,
join votes to `design.csv` by ID as `a,b,proxy`, then run `score`. The original private
archive SHA-256 was `5eaaa4fd8639109119c3a8770c1f029a52163f1d5d833847e4b8e37dc6d21db0`.
