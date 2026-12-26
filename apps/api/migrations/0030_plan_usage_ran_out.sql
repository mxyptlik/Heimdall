-- Whether the refusal behind this row proved that the plan ran out, judged while its body was
-- still at hand. Used only for what a receipt says. Older rows prove nothing.
ALTER TABLE core.plan_usage ADD COLUMN IF NOT EXISTS ran_out boolean NOT NULL DEFAULT false;
