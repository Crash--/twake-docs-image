# Decisions

Decisions taken on the Twake image of Docs (the `twake` app and the front image), oldest first. Append only: a decision that changes gets a new entry that replaces the old one and cites it. Entry format: the `twake-decisions` skill of [linagora/twake-guidelines](https://github.com/linagora/twake-guidelines/blob/main/skills/twake-decisions/SKILL.md).

Categories: UX, UI, Product, Architecture, Infra, Tech.

## 2026-12-01, [Architecture] A move between drives poses the grant entered with the members it carries

- Decision: the move gesture takes `arrived.members` and `arrived.members_as_of`, the members of the drive entered as the stack read them. Docs writes them on the grant of that drive as the complete list at that date, before it takes back the grant of the drive left, in one recompute. Without them it takes the last complete list another document of the drive got.
- Decided by: Crash-- (CTO)
- Why: a member of both drives keeps her access, without a cut nor a second sharing e-mail, also when the drive entered holds no other document yet.
- Scope: `POST /twake/documents/{id}/gestures/apply/`, field `move`. A list older than the one the grant has changes nothing, as for `PUT /twake/grants/{id}/members/`.
