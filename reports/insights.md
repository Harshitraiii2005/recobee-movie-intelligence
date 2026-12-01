# EDA insights (Part C)

Dataset: 231 US theatrical releases from 2014–2015 (UCI CSM dataset), 183 of them matched to TMDB 5000 metadata.
Every number below is in `reports/eda_stats.json`, produced by `python -m src.eda.run_eda`. The charts are in `reports/figures/`.
Correlations are Spearman rank correlations, because the counts are heavily skewed. With n ≈ 200, anything below |rho| ≈ 0.14 is
indistinguishable from noise. These are associations, not causal effects.

**How to read "hit":** gross ≥ 2× production budget. In CSM, gross is most likely the US domestic gross, so hits are undercounted
for internationally driven titles (see Limitations in the README).

---

### 1. High buzz does not mean high commercial return, and the genres with the most buzz convert worst
*Evidence (Fig. 01, Mongo aggregation query 3):* Sci-Fi (avg buzz 60.3, hit rate 16%), Fantasy (58.4, 17%) and Action (57.6, 12%)
are among the highest-buzz genres yet have the lowest hit rates. Horror has the lowest buzz of any genre (46.4) and the highest
hit rate (56%, n=16). Romance is the exception: high buzz (63.4) and a 50% hit rate (n=22).
*Business implication:* buzz on tentpole genres mostly reflects big marketing spend on big budgets. Recobee should
**normalise buzz by budget or genre** before treating it as a success signal, and should treat low buzz on low-budget horror
as a normal pattern, not a warning sign.

### 2. Trailer engagement tracks audience reception and reach, but only weakly
*Evidence (Fig. 02):* likes per trailer view vs IMDb rating rho = 0.21 (p = 0.002, n = 231). Trailer views vs TMDB vote count
rho = 0.26 (p < 0.001, n = 183). Buzz score vs vote count rho = 0.34. Buzz vs rating rho = 0.09 (not significant).
*Business implication:* buzz tells you **how many people will engage** (reach, vote volume) more than **how much they will like it**.
Use buzz to forecast attention and plan campaigns. Do not use it as a quality proxy. Reception needs other signals
(reviews, sentiment once available).

### 3. Release timing: May and October carry the most buzz, September and Jan–Feb the least, and holiday windows add little
*Evidence (Fig. 03):* average buzz is highest for May (62.1, n=16), October (60.7) and August (59.6), and lowest for September
(46.0, n=11), February (47.1) and January (47.3). Holiday-window releases have slightly higher buzz (55.7 vs 53.5) but a lower
hit rate (28% vs 36%, n=25 vs 158). May has high buzz but only a 19% hit rate, the summer-tentpole effect seen in insight 1.
*Business implication:* compare a title's buzz **against its release-window peers**, not against the whole year. A September
title at 50 is above its cohort, while a May title at 55 is below. The dashboard's month filter supports this comparison. The
holiday flag on its own is not a useful success predictor at this sample size.

### 4. The star-power proxy does not predict buzz, and it is negatively associated with hits
*Evidence (Fig. 04):* star_power vs buzz rho = 0.09 (p = 0.20, n = 183). Only the top tercile has visibly higher buzz (57.4 vs
about 52). Hit rate falls from 54% (Low star power) to 31% (Mid) and 20% (High). Mean star_power is 1.67 for hits vs 2.20 for non-hits.
*Business implication:* established casts come with big budgets, and big budgets need very large grosses to double. Star
power is better read as a **cost/scale indicator** than as a demand signal. The proxy is limited: it counts prior films within
the TMDB 5000 sample only and ignores TV and social fame. A follower-based or search-interest-based star metric is a
recommended next step.

### 5. Under-performers often have strong online buzz but no distribution, so buzz alone misses them
*Evidence (Fig. 05, residuals of log ROI vs buzz):* *13 Sins* (3.3M trailer views, buzz 51) and *Barefoot* (3.9M views, buzz 51)
opened on 45 and 18 screens and recovered almost none of their budgets. *Winter's Tale* ($60M budget, 2,965 screens, buzz 31)
grossed almost nothing relative to its cost.
*Business implication:* online buzz has to be read together with **distribution (screens) and budget**. A "high buzz, limited
release" flag is a concrete product feature for Recobee: these titles are candidates for platform/VOD recommendation, where
interest exists but theatrical supply did not.

### 6. Low-budget horror and faith titles are the over-performers that buzz misses
*Evidence (Fig. 05):* *The Gallows* (buzz 31.9, budget $100k, ROI 226×), *God's Not Dead* (buzz 31.4, ROI 30×), *Dope*
(buzz 16, ROI 24×) and *It Follows* (buzz 2.0, ROI 7×) all had below-median buzz. (*The Woman in Black 2* also appears, but
its $1M budget in CSM is probably a data error, so it is excluded from this conclusion.)
*Business implication:* niche audiences (faith, horror fans) convert from small online footprints. Recobee's buzz score should be
**benchmarked within genre/niche**. The model (Part D) partly captures this through budget, and permutation importance
ranks log_budget first.

### 7. Data coverage is the main constraint on these conclusions
*Evidence:* 20.8% of titles (48) have no TMDB match, so they have no genre, date, language or cast. Social followers are
missing for 15.2% of titles. Every genre slice has n ≤ 74, and several have n < 20.
*Business implication:* before these signals drive spend, Recobee needs (a) an ID-based join (IMDb/TMDB IDs rather than
titles), (b) time-stamped trailer snapshots taken *before* release (CSM provides one snapshot of unknown timing), and (c) more
titles per segment. The pipeline is built so that new sources and snapshots plug in as upserts (see README §Pipeline).
