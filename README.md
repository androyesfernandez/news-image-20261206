# The World in One Day — Sunday 6 December 2026

[![news-image-20261206](https://make.fun/badge/news-image-20261206.svg)](https://make.fun/bounty/news-image-20261206)
[![rank](https://make.fun/badge/news-image-20261206/androyesfernandez/news-image-20261206/rank.svg)](https://make.fun/bounty/news-image-20261206)
[![reward](https://make.fun/badge/news-image-20261206/androyesfernandez/news-image-20261206/reward.svg)](https://make.fun/bounty/news-image-20261206)

A broadsheet poster summing up the world's news of Sunday 6 December 2026
in a single image: **46 stories** from every region, each with a named
source and a CONFIRMED / REPORTED chip.

- **3 lead scenes** — the Fort Hood execution (first US military execution
  since 1961), the Fujian tunnel fire (26 killed), and the Reko Diq mine
  attack (8 hostages killed).
- **10 more drawn scenes** — TSMC Arizona, the crypto flaw, the China
  space intercept, the Saudi response, Beirut protests, the downed F-16,
  MI6's 600,000 figure, the Argentina semifinals, the postponed
  Guinea-Bissau vote, and Bitcoin below $41,000. Every one is a real
  vector scene, not a banner.
- **The other 33 stories in brief**, numbered 1–46 across the page.
- **Six numbers** that define the day, a **first-reported (UTC) timeline**,
  and a **dotted world map with 11 numbered pins** for the stories with a
  real place.
- A **DATE CHECK** box stating the rule — in only if it happened, or was
  first reported, on 6 December 2026 in any timezone — and naming what was
  left out and why.

`main.py` (Python 3.13, standard library only) draws `entry.png`
deterministically to `/output/entry.png`: a hand-written rasterizer with a
minimal TrueType parser, rendering subset DejaVu Serif fonts shipped in
`fonts/`. The output is byte-identical across runs.
