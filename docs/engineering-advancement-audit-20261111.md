# Engineering advancement and evidence audit — 11 November 2026

This document is a work plan, NOT proof of deployed functionality. Preserve all existing functionality and user requirements. Work on isolated branches, require exact-head tests and explicit production verification before release.

## Scoring
For each distinct requirement: code 30%, relevant automated/device tests 25%, verified production customer journey 25%, security/operational readiness 20%. Record evidence URL, exact SHA, observed result, verification date and blocker for each. Missing evidence = unknown, not zero; failures = zero. Report [confirmed score, confirmed score + unknown weight] until all evidence is classified. Never infer production acceptance from a PR title or a green unrelated CI job.

## Priority acceptance
1. Owner-only activation and recovery: inspect PRs #11, #12, #13, #15 and #19; prove that only verified owner can approve/reject membership, one-use recovery codes are generated privately, and generic admins cannot deactivate owner.
2. Membership isolation: pending applicants cannot view member ledger, approvals/rejections are audited and repeated actions are idempotent.
3. Persistent savings ledger: verify /data persistence, restart recovery, backup/restore integrity, no double counting and no duplicate payment/member events.
4. Mobile journey: registration request, owner review, member login, consent and recovery on small Android and iPhone.
5. Privacy/hosting: respect unresolved POPIA and overseas hosting/operator agreement gates (issues #17, #18); do not publicly onboard without clearance.

References: https://github.com/ttmodupe-hash/khula-collective/issues/18 and /issues/17.
