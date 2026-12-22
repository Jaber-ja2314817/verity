# Checking the labels: two people

Verity is measured against the labels in `eval/`. One person wrote them with AI help. Two people now label every claim again, each on their own. You do not need to know anything about programming.

**Time.** Count the claims (the page shows how many) and allow 2 to 4 minutes for each. For the 146 claims that is about 5 to 10 hours per person. Spread it over a few days.

**The owner prepares the page** (once, and does not change any claim until both people are done):

```bash
.venv/bin/python scripts/labels.py make      # writes eval/labeling/label.html
```

**Each of the two people:**

1. Save `label.html` on your computer and open it in Chrome, Edge or Firefox. It works without internet.
2. Enter your initials and read the four labels. "Unverified" means that good sources do not settle the claim. "I am not sure" means that you cannot choose.
3. Look up every claim yourself, choose a label and add your best source. Your answers are saved in the browser.
4. Until both of you are finished: do not talk about the claims, do not look at this repository or at Verity's answers, and do not ask an AI tool.
5. When it says that every claim has an answer, choose **Export my file** and send that file to the owner.

**Then the owner:**

1. `.venv/bin/python scripts/labels.py compare labels_a.json labels_b.json` shows how often they agree and writes `agreement.md` and `disputes.json` here.
2. A third person opens `disputes.json` and replaces each `"decision": null` with `"TRUE"`, `"FALSE"`, `"MISLEADING"` or `"UNVERIFIED"`, after reading both notes and links. Where both people gave the same label but not ours, theirs is already filled in.
3. `.venv/bin/python scripts/labels.py apply labels_a.json labels_b.json --decisions eval/labeling/disputes.json` writes the final labels into the claim files.
4. Score the last benchmark run again with the new labels. This costs nothing: see "New labels" in [docs/BENCHMARK.md](../../docs/BENCHMARK.md).

The `labels_*.json` files hold people's names, so git ignores them. Keep them somewhere safe. `agreement.md` and `disputes.json` call the people A and B and can be committed.
