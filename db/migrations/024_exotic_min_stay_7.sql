-- Exotic charters rotate weekly, so most of them are 7- or 14-day trips. With a 9-day minimum every
-- 7-day flight was dropped and the 14-day ones alone were too few for a baseline (e.g. r.pl POZ-ZNZ:
-- 3-4 flights a month), so exotic routes produced no deals at all.
update zones set min_sensible_stay_days = 7 where zone = 'exotic';
