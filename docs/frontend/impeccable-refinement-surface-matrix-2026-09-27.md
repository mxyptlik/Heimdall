# Current-screen source coverage

2026-09-27. Generated from actual page sources and the 63 retained DOM observations. Counts are visited destinations, not executed live flows or every visual state. All 51 current destinations have a measured 320px observation; desktop is intentionally representative. Final native capture/state/theme evidence is separately enumerated in the refinement verification and capture-dimensions.json. Protected data are nonpersistent fixtures, writes fail 501.

| Route pattern                   | Source under apps/web/src/app           | 320px DOM visits | 1280px DOM visits |
| ------------------------------- | --------------------------------------- | ---------------- | ----------------- |
| `/admin/budget`                 | `admin/budget/page.tsx`                 | 1                | 1                 |
| `/admin/flags`                  | `admin/flags/page.tsx`                  | 1                | 1                 |
| `/admin`                        | `admin/page.tsx`                        | 1                | 0                 |
| `/admin/registration`           | `admin/registration/page.tsx`           | 1                | 0                 |
| `/admin/support/[ticketId]`     | `admin/support/[ticketId]/page.tsx`     | 1                | 0                 |
| `/admin/support`                | `admin/support/page.tsx`                | 1                | 0                 |
| `/changelog`                    | `changelog/page.tsx`                    | 1                | 0                 |
| `/console/applications`         | `console/applications/page.tsx`         | 1                | 0                 |
| `/console/billing`              | `console/billing/page.tsx`              | 1                | 1                 |
| `/console/connections`          | `console/connections/page.tsx`          | 1                | 0                 |
| `/console/keys`                 | `console/keys/page.tsx`                 | 1                | 1                 |
| `/console/models`               | `console/models/page.tsx`               | 1                | 0                 |
| `/console`                      | `console/page.tsx`                      | 1                | 0                 |
| `/console/playground`           | `console/playground/page.tsx`           | 1                | 1                 |
| `/console/policies`             | `console/policies/page.tsx`             | 1                | 1                 |
| `/console/requests/[requestId]` | `console/requests/[requestId]/page.tsx` | 1                | 1                 |
| `/console/requests`             | `console/requests/page.tsx`             | 1                | 0                 |
| `/console/routes`               | `console/routes/page.tsx`               | 1                | 1                 |
| `/console/settings`             | `console/settings/page.tsx`             | 1                | 0                 |
| `/console/support/[ticketId]`   | `console/support/[ticketId]/page.tsx`   | 1                | 0                 |
| `/console/support`              | `console/support/page.tsx`              | 1                | 0                 |
| `/console/team`                 | `console/team/page.tsx`                 | 1                | 0                 |
| `/console/tools`                | `console/tools/page.tsx`                | 1                | 0                 |
| `/console/usage`                | `console/usage/page.tsx`                | 1                | 0                 |
| `/docs/[...slug]`               | `docs/[...slug]/page.tsx`               | 12               | 1                 |
| `/docs`                         | `docs/page.tsx`                         | 1                | 0                 |
| `/docs/reference`               | `docs/reference/page.tsx`               | 1                | 0                 |
| `/legal/[doc]`                  | `legal/[doc]/page.tsx`                  | 2                | 0                 |
| `/models`                       | `models/page.tsx`                       | 1                | 0                 |
| `/`                             | `page.tsx`                              | 1                | 1                 |
| `/platform-access`              | `platform-access/page.tsx`              | 1                | 0                 |
| `/product`                      | `product/page.tsx`                      | 1                | 1                 |
| `/self-host`                    | `self-host/page.tsx`                    | 1                | 0                 |
| `/setup`                        | `setup/page.tsx`                        | 1                | 0                 |
| `/signin`                       | `signin/page.tsx`                       | 1                | 0                 |
| `/signup`                       | `signup/page.tsx`                       | 1                | 1                 |
| `/status`                       | `status/page.tsx`                       | 1                | 0                 |
| `/support`                      | `support/page.tsx`                      | 1                | 0                 |
| `/trust`                        | `trust/page.tsx`                        | 1                | 0                 |

39 page sources. Authentication/provider/database/manual-device acceptance remains open.
