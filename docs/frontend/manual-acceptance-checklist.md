# Remaining runtime and device acceptance

Use the master-completion-plan ledger. Record tester, date, OS/browser/device, build, route, actual preference/zoom, steps, observed result, evidence and pass/fail. Never mark these complete from source or responsive screenshots alone.

## Accessible reading and operation (MC07)

- [ ] Set browser zoom to **200% in its own menu**. Test home, self-host, docs article, signin, signup, console playground and admin flags. Confirm native layout reflows, labels/actions remain usable, no document-wide sideways scrolling, and sticky content does not hide focused controls. A narrower viewport alone is not this test.
- [ ] Enable the operating system's reduced-motion preference. Reload home and product. Hero stays still; routing prose and manual stage controls remain usable. Disable preference and confirm desktop scroll movement returns without reload where supported.
- [ ] Disable JavaScript through browser controls and reload home/product/docs. Headings, links, approved sculpture and the complete static route explanation must remain readable. Interactive auth/console features can require JS; they must not falsely claim completion.
- [ ] Keyboard only: skip link, navigation, docs search/results/outline, tabs, forms, stage controls and dialogs. Check visible focus, logical order, Escape and focus return; no trap outside modal.
- [ ] Screen reader on the actual OS: landmarks, one H1, field labels/required/errors, feedback announcements, expanded state, pressed stage buttons, table headings/captions. Decorative graphics must not duplicate adjacent prose.
- [ ] Physical touch at narrow and tablet sizes: menu/disclosures/code-copy/scrollable tables/stage controls. No hover-only essential instruction.
- [ ] Low-powered hardware: public scroll stays responsive; hidden/offscreen scene stops work; ordinary docs/console remain responsive. Record device and actual observation rather than inventing a frame-rate or Lighthouse score.

## Disposable database journeys (MC06)

Start Docker Desktop or supply a **dedicated disposable** test PostgreSQL endpoint. Existing helpers recreate/truncate their test databases, so never point TEST_DATABASE_URL at a valued database. Tests derive suite databases; inspect apps/gateway/test/helpers/pg-test.ts before choosing the target. Do not reuse the design fixture: it intentionally refuses writes.

- [ ] Run migration and journey suites with TEST_DATABASE_URL targeting that isolated instance. Check actual skipped count becomes executed; retain command/exit/test report.
- [ ] Exercise native account signup, log-delivered verification, sign-in, recovery/reset and expired/malformed/cooldown states with a disposable account. Credential entry in interactive browser testing belongs to the tester; never paste personal secrets into evidence.
- [ ] Workspace creation/context, application/policy/key binding, key one-time display/revoke, connections, tool import/export, support ticket lifecycle and operator denial/isolation. Validate two-workspace boundaries and denied roles.
- [ ] Use deterministic inference transports first; no fake-provider success may be called real-provider success.

## Configured live services (MC08)

- [ ] Resolve canonical USD minor-unit cap/admission/settlement prerequisite before paid calls; founder aggregate allowance remains USD 2.
- [ ] Configure real Google client/callback origins and execute actual callback; email remains logs-only by current decision until a delivery service is configured.
- [ ] Source-backed catalog, measured eligible candidates/policy floor, classifier and BYOK provider ready. No fabricated certification or public score promoted automatically to eligibility.
- [ ] Authorized real invocation and DSH continuation; record response/decision/actual candidate/attempt and cost certainty without exposing keys or prompts in a public report.
- [ ] Existing license/legal/retention/Linux CI/production/release decisions handled by their original owners/cards. They are not automatically closed by frontend acceptance.
