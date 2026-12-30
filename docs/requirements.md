# SaveUp Requirements Document
Version: 2.0

> ## Implementation status (audited 2026-12-21)
>
> The requirements below are the **product intent** and are unchanged. This table records what the
> repository actually delivers, verified by reading the code (nothing has been run end to end).
> Legend: ✅ built · 🟡 partial · ⚠️ built but defective · ❌ not built. "App" = Flutter client.
> `DEF-xx` / `Dxx` refer to `Dev_Map.md`. Scope for v1.0 is decided in `Dev_Map.md` §1 (D2, D6).

| § | Requirement | Backend | App | Notes |
|---|---|---|---|---|
| 3 | Mobile-number login + OTP | ✅ | ✅ | Own OTP implementation; SMS provider is a mock (OTP only in server log / `debug_otp`) |
| 3 | Device verification | ❌ | ❌ | No `devices` table |
| 3 | Session management | 🟡 | ⚠️ | Rotating refresh tokens; no device list/revoke. App refresh is racy (DEF-08) |
| 3 | Profile: name, email, DOB | ✅ | ❌ | API supports editing; the app only displays. DOB (18+) never collected at signup (DEF-17) |
| 3 | Profile picture | ❌ | ❌ | URL string field only; no upload |
| 4 | Dashboard: total savings, active/completed goals, unread notifications | ✅ | ✅ | |
| 4 | Dashboard: current streak | ⚠️ | ✅ | Value can be stale (DEF-11) |
| 4 | Dashboard: monthly savings, upcoming deadlines | ❌ | ❌ | |
| 4 | Dashboard: recent transactions, goal progress cards | 🟡 | ✅ | Via `/transactions` and `/goals` (app shows ACTIVE goals, page 1 only — DEF-14) |
| 5 | Create goals, all listed fields | ✅ | 🟡 | Icon/image = URL string, no upload; category is free text |
| 5 | Edit / pause / resume / archive goal | ✅ | ❌ | No UI (DEF-29) |
| 5 | Delete goal (only if balance is zero) | ✅ | ❌ | No UI |
| 5 | Goal status Active/Completed/Paused/Archived | ✅ | 🟡 | Completed set automatically on reaching target |
| 6 | Deposit via UPI / debit card / net banking | ❌ | ❌ | Mock gateway only; no real payment methods (D1, D4) |
| 6 | Instant / manual deposit, deposit history | ⚠️ | ⚠️ | Flow implemented but app↔server signature contract broken (DEF-01) |
| 6 | Auto-save weekly / monthly | ❌ | ❌ | Not started; needs scheduler + mandates (`Dev_Map.md` 3A) |
| 6 | Suggested deposit amounts | — | ✅ | Quick-amount chips in app |
| 7 | Locked savings until goal reached or emergency approval | 🟡 | 🟡 | Locks enforced for MEDIUM/HARD only; **no release path on goal completion** (DEF-12) |
| 8 | Lock difficulty Easy/Medium/Hard | ⚠️ | ⚠️ | **Deviation:** Easy = instant withdrawal, no contact approval (D3). Medium 24 h / Hard 72 h; Hard irrevocable after approval. App copy says Medium 48 h and Hard "cannot withdraw" (DEF-28) |
| 9 | Emergency withdrawal flow (reason, amount, contact OTP, cooldown, release) | ⚠️ | ⚠️ | State machine built; app reason codes rejected (DEF-26); contact has no approval page (DEF-27); OTP brute-forceable (DEF-03); release moves no real money (DEF-06) |
| 9 | Emergency contact | 🟡 | ✅ | Never verified; can equal user's own number (DEF-04) |
| 9 | Withdrawal history, notifications | 🟡 | 🟡 | API lists requests; notifications are in-app rows only |
| 10 | Savings streak (daily) | ⚠️ | 🟡 | Updated on deposit only (DEF-11) |
| 10 | Weekly / monthly streak | ❌ | ❌ | |
| 11 | Savings calendar | ❌ | ❌ | No endpoint/UI |
| 12 | Achievements | 🟡 | ❌ | Engine for total-saved / streak / goals-completed; **no seed catalogue**, no "one year on SaveUp" metric, no UI |
| 13 | Milestones 25/50/75/100 % (animation, badge, notification) | ❌ | ❌ | `notify_goal_milestone` exists but is never called (DEF-13) |
| 14 | Challenges | ❌ | ❌ | `/challenges` is a stub |
| 15 | Levels / XP | ❌ | ❌ | |
| 16 | Notifications: deposit success, goal completed, withdrawal updates, achievement unlocked | ✅ | ❌ | In-app records created; no inbox UI, dashboard bell inert |
| 16 | Reminders (deposit/weekly/monthly/deadline), streak warning | ❌ | ❌ | Needs scheduler (`Dev_Map.md` 3B) |
| 16 | Push delivery | ❌ | ❌ | Mock provider; no FCM, no device tokens |
| 17 | Transaction history (deposits, withdrawals, refunds) | ✅ | 🟡 | Filters: goal, type. No date filter; refunds have no API route; failed payments aren't listed |
| 18 | Goal / achievement sharing | ❌ | ❌ | |
| 19 | Friends, leaderboards (future) | ❌ | ❌ | |
| 20 | Profile: KYC status | 🟡 | ✅ | Display + admin-manual changes; no documents or provider |
| 20 | Profile: bank account, PAN | ❌ | ❌ | Not modelled; no beneficiary/payout (DEF-06) |
| 20 | Profile: saved goals, achievement collection | 🟡 | ❌ | |
| 21 | Settings: dark/light, PIN, biometric, change phone, notification settings, delete account | ❌ | ❌ | App is dark-only; profile menu rows are inert (DEF-15). No `PUT /settings` |
| 22 | Security: OTP auth, session expiry | ✅ | ✅ | 15 min access / 30 day refresh |
| 22 | Encrypted APIs / secure payment flow | ❌ | ❌ | No HTTPS config; app uses cleartext `http://` (DEF-16); payment flow mocked |
| 22 | Fraud detection (future) | ❌ | ❌ | |
| 23 | Admin: user mgmt, KYC verification, transaction monitoring, withdrawal review, dashboard | ✅ | ❌ | API only, no UI; no first-admin bootstrap |
| 23 | Admin: goal management, reports, analytics, support tickets | ❌ | ❌ | |
| 24 | Premium features (future) | ❌ | ❌ | |

**Not in the requirements but needed for a real launch** (tracked in `Dev_Map.md`): payout rail,
KYC/AML provider, regulatory structure, account deletion, legal pages, store listing, CI/CD,
monitoring, backups, security testing.

---

---

# 1. Overview

SaveUp is a goal-based savings platform designed to help users achieve financial goals by encouraging disciplined saving habits.

Unlike a normal bank account where money can be withdrawn anytime, SaveUp allows users to lock their savings until they reach a predefined goal or meet specific withdrawal conditions.

The objective is to reduce impulsive spending and help users consistently achieve financial goals.

---

# 2. Target Users

- Students
- Working Professionals
- Freelancers
- Parents
- Couples
- Anyone saving for a specific goal

---

# 3. User Authentication

## Login

- Mobile Number Login
- OTP Verification
- Device Verification
- Session Management

## Profile

- Name
- Email (Optional)
- Profile Picture
- Date of Birth (Optional)

---

# 4. Dashboard

Dashboard should display

- Total Savings
- Active Goals
- Completed Goals
- Current Saving Streak
- Monthly Savings
- Recent Transactions
- Upcoming Goal Deadlines
- Goal Progress Cards

---

# 5. Savings Goals

Users can create unlimited goals.

Examples

- Laptop
- Bike
- Mobile
- Vacation
- College Fees
- Wedding
- Emergency Fund
- House
- Investments
- Custom Goal

Each Goal Contains

- Goal Name
- Goal Category
- Goal Icon/Image
- Target Amount
- Saved Amount
- Remaining Amount
- Progress Percentage
- Deadline (Optional)
- Monthly Saving Target (Optional)
- Goal Status

Goal Status

- Active
- Completed
- Paused
- Archived

Users can

- Create Goal
- Edit Goal
- Pause Goal
- Resume Goal
- Archive Goal
- Delete Goal (Only if balance is zero)

---

# 6. Deposit Money

Supported Methods

- UPI
- Debit Card
- Net Banking

Features

- Instant Deposit
- Manual Deposit
- Auto Save (Weekly)
- Auto Save (Monthly)
- Suggested Deposit Amounts
- Deposit History

---

# 7. Locked Savings

Money deposited into a goal remains locked until

- Goal amount is reached

OR

- Emergency Withdrawal is approved

Users cannot normally withdraw locked funds.

---

# 8. Lock Difficulty

Each goal allows the user to choose a lock level.

Easy Lock

- Emergency Contact Approval

Medium Lock

- Emergency Contact Approval
- 24 Hour Cooling Period

Hard Lock

- Emergency Contact Approval
- 72 Hour Cooling Period
- Withdrawal request cannot be cancelled after approval

---

# 9. Emergency Withdrawal

Purpose

Allow users to withdraw money during genuine emergencies while preventing impulsive spending.

Flow

1. User selects Emergency Withdrawal
2. Selects Reason
3. Enters Withdrawal Amount
4. OTP sent to Emergency Contact
5. Emergency Contact Approves
6. Cooling Period Starts
7. Money Released

Emergency Reasons

- Medical
- Family
- Job Loss
- Education
- Other

Features

- Emergency Contact
- OTP Verification
- Cooling Period
- Withdrawal History
- Notifications

---

# 10. Savings Streak

Track user consistency.

Examples

- Daily Streak
- Weekly Streak
- Monthly Streak

Streak breaks if no deposit is made within the required period.

---

# 11. Savings Calendar

GitHub-style contribution calendar.

Every successful deposit marks the day.

Purpose

Help users visualize consistency.

---

# 12. Achievements

Examples

- First Deposit
- ₹1,000 Saved
- ₹10,000 Saved
- 7 Day Streak
- 30 Day Streak
- First Goal Completed
- ₹1 Lakh Saved
- One Year on SaveUp

---

# 13. Milestones

Every goal celebrates

- 25%
- 50%
- 75%
- 100%

Each milestone includes

- Animation
- Badge
- Notification

---

# 14. Challenges

Examples

- Save Every Day for 7 Days
- Save ₹500 This Week
- Save ₹5000 This Month
- Weekend Saving Challenge

Rewards

- Badges
- XP
- Achievement Unlocks

---

# 15. Levels

Users gain experience through saving.

Example

Bronze

↓

Silver

↓

Gold

↓

Platinum

↓

Diamond

---

# 16. Notifications

Users receive

- Deposit Reminder
- Weekly Reminder
- Monthly Reminder
- Goal Deadline Reminder
- Goal Completed
- Deposit Successful
- Withdrawal Updates
- Achievement Unlocked
- Streak Warning

---

# 17. Transaction History

Store

- Deposits
- Withdrawals
- Failed Payments
- Refunds

Filters

- Goal
- Date
- Type

---

# 18. Goal Sharing

Users can

- Share Goal Progress
- Share Goal Completion
- Share Achievements

---

# 19. Friend System (Future)

- Add Friends
- Compare Savings Progress
- Leaderboards

---

# 20. Profile

Contains

- Personal Information
- Bank Account
- PAN
- KYC Status
- Emergency Contact
- Saved Goals
- Achievement Collection

---

# 21. Settings

- Dark Mode
- Light Mode
- PIN Lock
- Biometric Lock
- Change Phone Number
- Notification Settings
- Delete Account

---

# 22. Security

- OTP Authentication
- Device Verification
- Session Expiry
- Encrypted APIs
- Secure Payment Flow
- Fraud Detection (Future)

---

# 23. Admin Panel

Admin Features

- Dashboard
- User Management
- Goal Management
- Transaction Monitoring
- KYC Verification
- Reports
- Analytics
- Support Tickets

---

# 24. Premium Features (Future)

- Family Savings
- Group Savings
- Goal Templates
- Unlimited Goal Themes
- Statement Export
- Priority Support

---

# 25. Tech Stack

Frontend

- Flutter

Backend

- FastAPI

Database

- PostgreSQL

Cache

- Redis

Authentication

- Firebase OTP

Notifications

- Firebase Cloud Messaging

Storage

- AWS S3

Hosting

- Docker
- Linux VPS
- Nginx

---

# 26. Success Metrics

- Total Users
- Monthly Active Users
- Total Money Saved
- Total Locked Amount
- Goals Completed
- Average Goal Completion Time
- User Retention
- Daily Active Users

---

# 27. Future Roadmap

Phase 1

- Authentication
- Goal Creation
- Deposits
- Locked Savings
- Emergency Withdrawal

Phase 2

- Auto Save
- Streaks
- Calendar
- Achievements
- Notifications

Phase 3

- Leaderboards
- Premium
- Family Savings
- Group Goals