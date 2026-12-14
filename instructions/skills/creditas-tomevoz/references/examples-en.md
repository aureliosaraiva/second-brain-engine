# Examples — English

## Tone: Direct

❌ "We are pleased to announce that after careful consideration, the engineering leadership team has decided to move forward with a new observability platform that will enhance our monitoring capabilities."

✅ "Starting Monday, we're switching log aggregation to Grafana Loki. All pipeline logs will be in a single dashboard."

---

## Tone: Human

❌ "Dear team members, please be advised that the staging environment will be taken offline. Plan accordingly."

✅ "Hi team!

Staging will be down Friday (12/20) from 10pm to midnight for Kubernetes security patches. Production is not affected.

Wrap up any staging deploys by 9:30pm. Questions? Drop them in #sre-support or ping me directly."

---

## Tone: Innovative

❌ "Unlock the power of next-gen observability!" / "Transform your workflow forever!"

✅ "Access the new logging dashboard here." / "This simplifies how you track pipeline issues."

---

## Inclusive Language

❌ "All employees should inform their bosses about time off."
✅ "Everyone should let their leads know about time off."

❌ "The guys in engineering set up a meeting."
✅ "The engineering team set up a sync."

❌ "The company is hosting an event for employees."
✅ "Creditas is hosting an event for the crew."

---

## Slack Message — Announcement

```
[Update] Runbooks migrated to Confluence

Hi team!

We've finished migrating incident runbooks from Google Docs to Confluence. All incident response documentation is now in a single space.

📍 New space: [Confluence link]
⚠️ Old links will redirect until 12/31

Please update your bookmarks and playbook references.

Questions or suggestions? Ping me on Slack!
```

---

## Slack Message — Incident Resolved

```
[Resolved] Payments API instability

Hi team!

The incident reported at 2:23pm was resolved at 3:47pm. The payments API is operating normally.

What happened: Database timeouts due to an unoptimized query
Impact: ~12% of transactions experienced latency for approximately 1h
Action taken: Rolled back the latest release and deployed a fix

Postmortem will be shared by end of week in Confluence.

Thanks for your patience and help resolving this!
```

---

## Slack Message — Scheduled Maintenance (Technical Team)

```
[Scheduled Maintenance - Staging Environment]

Hi team!

We're performing maintenance on the staging environment to apply Kubernetes security patches.

🗓 When: Friday (12/20), 10pm–midnight
📍 Impact: Staging will be unavailable during the window
✅ Production is not affected

Please wrap up staging deploys by 9:30pm.

Questions? Drop them in #sre-support or ping me directly.
```

---

## Slack Message — New Tool (Technical Team)

```
[New observability tool]

Hi team! 🚀

Starting Monday (12/16), we're switching to Grafana Loki for centralized pipeline log aggregation.

What changes in practice:
- All logs accessible in a single dashboard
- Faster queries for troubleshooting
- Alerts integrated with Slack

➡️ Documentation: [link]

The SRE team has prepared an onboarding session on Tuesday at 2pm. Join us!

Questions? Reach out to @person on Slack.
```

---

## Slack Message — Process Change (Business Team)

```
[Update] New discount approval flow

Hi team!

Starting Monday (12/16), the special discount approval process changes to speed things up.

What's changing:
- Discounts up to 15%: Auto-approved by the system
- Discounts over 15%: Leadership approval within 2 business hours

🎯 Goal: Reduce customer response time.

The new process is documented in the team's Confluence space.

Questions? Reach out to your lead or the Revenue Ops team.
```

---

## Slack Message — All-Hands (Crew)

```
[Update] Time-off request process

Hi everyone!

Starting January, the time-off request process is getting simpler: everything will be handled directly through Workday — no more manual email approvals.

🗓 When: January 2, 2025
📍 What's changing: Fully digital flow with automatic notifications to leads

The Crew Guide has been updated with step-by-step instructions.

Questions? Reach out to the People Ops team or your People Partner.
```

---

## Slack Message — System Downtime (Crew)

```
[Notice] Workday downtime

Hi everyone!

Workday will be unavailable this Saturday (12/21) for scheduled maintenance.

🗓 Window: Saturday, 6am–noon
📍 Impact: Payslips, time-off requests, and profile updates will be inaccessible

We recommend completing any urgent actions by Friday.

The system will be back Saturday afternoon.

Questions? Reach out to the People Ops team on Monday.
```

---

## Slack Message — Technical Knowledge Share

```
[Chat] Terraform best practices

Hi team!

We're holding a knowledge-sharing session on Terraform best practices next Thursday. The goal is to share recent learnings and align standards across teams.

🗓 Thursday (12/19), 3pm
📍 Meet link: [link]
⏱ Duration: ~45 min

Not mandatory, but if you work with IaC you'll find it useful. Bring questions and use cases!

RSVP by reacting with ✅
```

---

## Email — Process Change

**Subject:** New discount approval flow — starting 12/16

Hi team!

Starting Monday (12/16), the special discount approval process changes:

- **Discounts up to 15%:** Auto-approved by the system
- **Discounts over 15%:** Leadership approval within 2 business hours

🎯 Goal: Reduce response time for customers.

The new process is already documented in the team's Confluence space.

Questions? Reach out to your lead or the Revenue Ops team.

---

## Document / Report — Opening

# Runbook Migration to Confluence

**Summary:** Incident response documentation has been centralized in Confluence. This document covers what changed, what each team needs to do, and the transition timeline.

**Why now:** Runbooks were scattered across Google Docs, Notion, and internal wikis. During the November incident, the SRE team took 12 minutes to locate the correct runbook.

---

## Presentation — Slide

**Title:** New discount approval flow
**Subtitle:** Faster turnaround for the sales team

• Up to 15% → auto-approved
• Over 15% → leadership approves within 2h
• Goal: cut customer response time by 60%

---

## Anti-Patterns

| ❌ Don't write | ✅ Just write |
|---|---|
| "We are pleased to announce..." | (start with the announcement) |
| "As previously discussed..." | (state the update directly) |
| "Unlock your potential" | "Access the new dashboard here" |
| "Join us on this exciting journey" | "Here's what's changing and how it affects you" |
| "You guys ready for this?!" | "Here's what's coming and what you need to do" |
