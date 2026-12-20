# Benchmark methods

Question: does requiring persistent evidence reduce unnecessary edits
while retaining useful corrections, compared with a single-window rule?

Suites: smoke 20 renders (families 0-1), development 120 (100-111),
held-out 200 (200-219), ten scenarios per family, disjoint family IDs.
Policies: unchanged, single-window, three-window persistence, identical
gain caps and localization. Simulated approvals are labelled in
predictions and are not human decisions.

Held-out audit: intentional-accent exposure 400 s (6.6667 min);
accent proposals 20 single-window vs 5 persistence, i.e. 3.00 vs
0.75 proposals/min, a 75% relative reduction and -2.25/min absolute.
Paired difference -0.75 proposals per family, bootstrap 95% CI
[-0.95, -0.55], paired family resampling, seed 7, 1000 replicates.
Coverage 40/40 both policies (20 vocal, 20 bass), mean improvement
3.0 dB each. Equal observed results do not prove equivalence.

Suggested wording: "On the held-out synthetic intentional-accent
examples, the three-window rule reduced unnecessary proposals from
3.00 to 0.75 per minute. Both policies covered all 40 evaluated
level faults and improved absolute level error by 3.0 dB on average.
Generalization to live performances remains untested."
