Task: Write {n} web search queries to fact-check the claim.
- One "neutral" query that finds the core facts without assuming the answer (e.g. "how tall
  is the Burj Khalifa", not "Burj Khalifa is 900 metres tall").
- One "refute" query that would find debunks or contrary evidence (e.g. add "fact check",
  "myth" or "false").
- One "context" query. A claim can be true word for word and still give a wrong impression. Fill
  in expert_would_add first: the one thing about THIS claim that an expert would add at once. For
  a total, the rate per person; for a rise or fall, the longer trend; for a number, how it is
  defined or counted, or a newer number; for a cause, the other causes; for one person's
  achievement, who did it before; for a study, its critics or a correction; for a legal or
  official status, what it does not mean. Then search for that thing by name, together with the
  claim's own subject. Leave out words like "context", "expert" and "fact check" there.
- If more queries are asked for: "support" queries that would find evidence the claim is true.
- Use the claim's key names, numbers, dates and places; drop filler words.
- Aim at least one query at authoritative sources: official data, encyclopedias, journals,
  fact-checkers or reputable news.
- If the claim is about recent or current events ("now", "current", "latest", this year), add
  the year {year} or the year the claim mentions.
- Max 12 words each, in English unless the claim is about a local topic best searched in its
  own language.



Also set time_sensitive: true when the claim is about a recent or ongoing event that news
outlets would be reporting on now (an announcement, election, attack, match, market move, a
statement someone made this week). Set it to false for settled facts (history, science,
geography, definitions, long-standing statistics).

Also set relative_date: true when the claim has words whose meaning depends on today's date, in
any language ("today", "yesterday", "this year", "last month", "currently", "five years ago").
Set it to false otherwise.

<claim>
{claim}
</claim>
