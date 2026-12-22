# Benchmark

`scripts/run_eval.py` sends labeled claims through the same pipeline as the app and compares the verdicts with the labels. Results are shown on the Benchmark page and in [eval/results/latest.md](../eval/results/latest.md).

## The claims

| Set | File | What is in it |
|---|---|---|
| core | `eval/claims.jsonl` | Plain facts, TRUE or FALSE, and some recent news |
| hard | `eval/claims_hard.jsonl` | Common myths, exact numbers and near misses, TRUE or FALSE |
| tough | `eval/claims_tough.jsonl` | All four labels: missing context, cause and effect, scope, several facts in one claim, open questions |

The jury already scores near 100% on core, so that set cannot show whether a change helps. Use tough for that. The page puts the hardest set with a result on top.

**Who made the labels.** One person wrote them with AI help. Nobody else has checked them until `label_status` says so in the claim files. The results and the page count this themselves. How two people check them: [eval/labeling/README.md](../eval/labeling/README.md). An AI check compared the labels with a second opinion, and four tough claims with a doubtful answer were removed because of it (t14, t45, t68 and t72). It does not replace the two people: see [eval/labeling/AI_CHECK.md](../eval/labeling/AI_CHECK.md), and do not show it to them before they have finished.

## Run it

You need `NEBIUS_API_KEY`, `TAVILY_API_KEY`, `MODEL_FAST` and `MODEL_JUDGE` in `.env`. Run from the repository root.

```bash
.venv/bin/python scripts/run_eval.py --set all --dry-run   # what it would use; no keys, no cost
.venv/bin/python scripts/run_eval.py --set tough --limit 3 # a short try, never published
.venv/bin/python scripts/run_eval.py --set core
.venv/bin/python scripts/run_eval.py --set hard
.venv/bin/python scripts/run_eval.py --set tough
```

`--dry-run` works out the search credits from the current claims and settings. With the default settings and the claims of December 2026:

| Set | Claims | Tavily credits | At $0.008 per credit |
|---|---|---|---|
| core | 46 | 147 to 239 | $1.18 to $1.91 |
| hard | 24 | 77 to 125 | $0.61 to $1.00 |
| tough | 76 | 243 to 395 | $1.95 to $3.16 |

The low number is 3 searches and one page read per claim. The high number adds the jury's 2 extra searches for every claim. A failed claim that runs again costs its credits again.

Model calls come on top. This command also runs the single model and the evidence page run. In the runs of 22 December 2026 that made $0.003 per claim for core, $0.004 for hard and $0.012 for tough, and the search credits were 146, 78 and 250. Core and hard ran before the judge was changed, so expect more for them now. The command prints the real bill at the end.

If it stops, it prints the command to continue. `--resume eval/results/run_....jsonl` needs the same options, claims, models, settings and code as before. If one of them changed, it refuses, because mixed results mean nothing.

Other options: `--no-stages` leaves out the evidence page run (about half the model cost). `--reuse-searches` takes searches of the last hours from the cache to save credits while you work on prompts. `--modes jury` runs one mode. `--search news` or `auto` includes news search. `--claims my.jsonl` runs your own file. All results of the last four are for you only and are not published.

## Practice claims

`eval/practice/claims_practice.jsonl` has 47 claims for working on prompts: 18 misleading, 11 true, 10 unverified and 8 false. None of them is about the same fact as a benchmark claim. **Change prompts with these, never with the benchmark claims**, or the score only shows that Verity knows the test. A second AI labeller gave the same label without seeing the first; no person has checked them. A 48th claim, about the ozone layer, was taken out because a newer report contradicts its label.

```bash
.venv/bin/python scripts/run_eval.py --claims eval/practice/claims_practice.jsonl --reuse-searches --no-stages
```

The first run costs about 141 credits. A run in the next hours takes the same searches from the cache, as long as the planned queries stay the same. Results of this file are never published.

## Publish

A set is published when its run is complete: every claim, both modes, fresh web searches, at most 5% of the claims failed. The command then writes the set into `eval/results/latest.json` and `latest.md`, says so, and leaves the other sets as they are. To show it on the site, commit both files and deploy. Never edit them by hand, and publish the numbers whatever they are.

All three sets were published on 2026-12-22, with Nemotron 3.5 Super VL as the judge. After the first run that day the prompts and the steps of the judge were changed to find misleading claims better, and tough was run once more:

| Tough set, two-model jury | Before | After |
|---|---|---|
| Right (exact), of 76 | 57 (75.0%) | 65 (85.5%) |
| MISLEADING, of 17 | 6 | 13 |
| UNVERIFIED, of 15 | 10 | 11 |
| TRUE, of 22 | 21 | 21 |
| FALSE, of 22 | 20 | 20 |
| Models, per claim | $0.0037 | $0.0066 |
| Time per claim | 13.6 s | 18.6 s |

9 claims became right and 1 became wrong (p = 0.02, exact McNemar test). The single model went from 38 to 47. The first run showed what to work on, so this set is no longer completely unknown to us, but the prompts were only tried on the practice claims, and the changed version ran on tough only once.

Core and hard were not run again, to save search credits, so their numbers are from before the change. Given only the saved evidence page, the jury had 60 of these 70 claims right before the change and 62 after it. The first result (core, 2026-11-03) had Nemotron 3 Ultra as the judge, which Nebius has removed since. It is in the git history.

## New labels

A run file holds what Verity answered, not whether that was right. So after `labels.py apply` you can score the same run again at no cost. Use the same `--set` and other options as in the run:

```bash
.venv/bin/python scripts/run_eval.py --set tough --resume eval/results/run_....jsonl
```

This works while the text and the evidence links of the claims stay the same. If you change those, run the set again. Run files are not in git, so keep them.

## How a verdict is scored

- **Exact** is the main score: the verdict is the label.
- **Lenient** also accepts MISLEADING for a claim labeled FALSE. The first published result used this rule.
- FALSE for a claim labeled MISLEADING is wrong in both, because it denies the part that is true.
- UNVERIFIED is right for a claim labeled UNVERIFIED. For any other claim it is wrong and counts as an abstention.
- Claims that failed with an error are left out and counted separately.

Each score has a 95% interval (Wilson). With 76 claims it is roughly 10 points wide on each side, so a small gain means nothing yet. To compare the single model with the jury, look at the claims that only one of them got right (exact McNemar test). `latest.md` also has the average of the four labels, so that a label with many claims does not hide a weak one.

## Where it goes wrong

Searching and reading happen once per claim, and both modes start from the same quotes. The jury may search once more when its models disagree or find too little; what it finds then counts for the jury only. Each wrong verdict (exact) is put down to one stage, by the first rule that fits:

1. The label is UNVERIFIED: **judging**. It said more than the evidence can.
2. A verified quote pointed to the label: **judging**. For FALSE and MISLEADING this is a quote that refutes the claim or is mixed, for TRUE one that supports it.
3. The evidence page was among the sources, or a quote that pointed to the label was dropped because it is not on its page: **reading**.
4. Anything else: **search**.

This is a rule of thumb. A source we do not know could also have settled the claim, and a refuting quote does not tell FALSE from MISLEADING. For a MISLEADING claim the missing fact can also be in the second quote of a source that supports the claim. The rule does not count that, because many second quotes are only background, so it can blame the search for a judging mistake. The run file has all quotes, to check by hand.

**The evidence page run** is the cleaner check. Verity gets the page we know to settle the claim as its only source, and cannot search. If it is right there but wrong in the normal run, search is the problem. If it is wrong in both, reading or judging is. Pages that cannot be read are left out and counted. For some claims one page does not hold the whole answer, so do not expect 100%.

The claims and labels are public on GitHub. The benchmark removes every page of the repository, of copies of it with the same name and of the Verity website from the search results, and every GitHub page inside an `eval` folder, so that Verity cannot read our answers. Copies on other sites would not be noticed.

## Cost and time

Cost per claim is model calls (Nebius prices in `.env`) plus search (Tavily credits times `PRICE_TAVILY_CREDIT`), shown apart and together. The shared steps count in both modes, as each would need them alone. The evidence page run is not part of these numbers.
