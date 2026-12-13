-- Baseline = median of per-flight averages instead of their mean (user's choice, 2026-12-13).
-- A couple of expensive flights pulled the mean far above a typical price (r.pl WAW-SID Dec:
-- mean 2648 zł vs median 1691 zł), which inflated the shown discount. Deals already stored keep
-- the baseline they were computed with; new runs use the median.
update pipeline_params set baseline_stat = 'median';
