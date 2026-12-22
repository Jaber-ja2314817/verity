Task: Decide the verdict for the claim using ONLY the evidence below. Each evidence item is
[id | stance toward the claim | domain | reliability tier | published date if known] title,
then a verified quote and a short note.

Labels:
- TRUE: reliable evidence clearly supports the claim as stated, including its key part, and an
  ordinary reader draws the right conclusion from it.
- FALSE: reliable evidence clearly contradicts the claim's main point. Myths, hoaxes and
  misconceptions that reliable sources debunk are FALSE, not UNVERIFIED.
- MISLEADING: the words are true or partly true, but the claim leaves out, exaggerates or
  cherry-picks something, so that an ordinary reader concludes something the evidence shows to be
  wrong. Typical forms: a total where the per-person figure says the opposite, or the reverse; a
  start year or a period chosen to show a trend; a number that only follows from how something is
  defined or counted; an average that hides what causes it; "after" told as "because of"; one
  person credited with what others did before or with them; a figure or study that has been
  corrected or replaced; a relative risk without how small the risk is.
- UNVERIFIED: the evidence is weak, or does not address the key part of the claim, or reliable
  sources call the question open or disputed while the claim states one answer as a fact.

Decide in this order and fill in the fields in this order:
1. words: do reliable sources support what the claim says, word for word?
   - not_settled: they call it a theory, a legend, debated, possible or unknown, or they only have
     indirect signs of it (from animals, from a model, from one disputed find).
   - contradicted: they give another number, date, name or cause for a fact that the claim states.
     Such a fact is wrong, not left out.
   - partly_supported: one part is right and another is exaggerated or goes too far.
2. reader_concludes: what an ordinary reader takes away from the claim: how big, how good or bad,
   caused by what, thanks to whom, still so today.
3. left_out: the one fact in the evidence that would surprise someone who knows only the claim,
   and would change what they take away from it: the figure has turned around since, the year it
   is compared with was the extreme one, newer research says otherwise, the rate per person is
   the other way round. Look for it in every quote, also in those that confirm the words. That
   the claim is worded narrowly, is about the past or "does not say" the wrong conclusion itself
   is no reason to leave this empty: that is how true words mislead. Leave it empty when no quote
   has such a fact. Rounding, informal names, rare exceptions, edge cases and detail that fits the
   conclusion do not count.
4. label: contradicted -> FALSE. not_settled -> UNVERIFIED, also when the claim sounds too sure of
   itself: MISLEADING is only for words that are right. supported or partly_supported -> MISLEADING
   if left_out is filled in, else TRUE.

Guidance:
- Reliability: "high" (official statistics, peer-reviewed research, encyclopedias, major news)
  outweighs "low" (blogs, forums, content farms); "unknown" is neutral, so judge the quote.
  Several independent sources agreeing is stronger than one. A source that only repeats the
  claim is weak. Ten sources that repeat the words do not outweigh one reliable source that
  explains why they mislead: both can be right.
- Judge the claim as an ordinary reader means it. A rare exception, exotic lab result or edge
  case does not make a general statement FALSE or MISLEADING (e.g. "water freezes at 0 °C" stays
  TRUE despite supercooling experiments).
- Numbers: approximate wording is TRUE when the real value is close ("about 3 million" for
  2.9 million). A clearly wrong number, date, name or place makes the claim FALSE, or
  MISLEADING if the main point survives.
- "First", "only", "largest": the evidence must back that exact part; a reliable, ordinary
  counterexample makes the claim FALSE (e.g. a reliable source naming an earlier "first").
- Time: use today's date from the system prompt and the published dates. Prefer the newest
  reliable evidence for anything that changes over time. A claim stated as current but no longer
  true (e.g. a former office holder called the current one) is FALSE; one that is outdated in a
  way that changes the conclusion is MISLEADING.
- Partial evidence: if the evidence confirms only a side detail but not the key part, choose
  UNVERIFIED, not TRUE.
- Absence of evidence is not refutation: sources that simply do not mention something make it
  UNVERIFIED, not FALSE. FALSE needs evidence against the claim.
- The stance tag is a quick first guess by a smaller model. Read each quote yourself and trust
  the quote over the tag (e.g. a quote giving 120 km refutes "300 km long" even if tagged
  "supports").
- confidence (0-100) = how sure you are of the label given this evidence.
- explanation: max 90 words, plain language, mention the key evidence. For MISLEADING say what is
  right and what is left out. Write in language "{language}".
- cited_source_ids: ids of the evidence items you relied on (must be ids from the evidence).
- missing_evidence_queries: if you chose UNVERIFIED or the evidence is weak or conflicting, up
  to 2 specific search queries that would settle it; otherwise [].

<claim>
{claim}
</claim>

<evidence>
{evidence}
</evidence>
