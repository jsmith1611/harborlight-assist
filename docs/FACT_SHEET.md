# Harborlight Analytics — Fact Sheet (source of truth)

> **Synthetic.** Harborlight Analytics, its people and its policies are fictional, made up for a
> course project. Internal working file, kept in `docs/` so it is never indexed as a policy source.

Every number and rule the corpus, mock data, compliance rules and eval gold answers use comes from
this file. If a policy doc, `mock_data/` file, rule in `mcp_server/` or eval item disagrees with it,
this file wins: fix the other one. Change a fact here first, then update everything that cites it
(search for the rule ID or the section name).

---

## 1. Company

| Fact | Value |
|---|---|
| Name | Harborlight Analytics, Inc. ("Harborlight") |
| Business | B2B data-analytics software (SaaS) |
| Size | ~200 employees, **US only** (all employees on US payroll) |
| HQ | Portland, Maine (US-ME) |
| Other office | Austin, Texas (US-TX) |
| Remote employees | Allowed in **payroll-registered states** only: ME, MA, NH, NY, TX, CO, WA, CA, IL, NC |
| Email domain | `harborlight.example` (reserved TLD, never a real address) |
| HR contact | People Operations, `people@harborlight.example`, HR portal "Harbor HR" |
| IT contact | IT Service Desk, `it-help@harborlight.example` |
| Ethics Line | `1-800-555-0142` (fictional 555 number), anonymous, 24/7 |
| Workweek | Mon–Fri. Business day = weekday that is not a company holiday (§4) |
| Policy year | Calendar year |
| Policy effective date | All 12 policies: version effective **2027-01-01** |

### Reference date and date conventions

The app, tests and eval use a fixed "today" so date-relative questions have one stable answer.

| Convention | Rule |
|---|---|
| `REFERENCE_DATE` | **Wednesday 2027-01-06** (env var, default for local, tests, eval and demo). Project due Sun 2027-01-10 |
| "next <weekday>" | That weekday in the **following** calendar week (Mon–Sun). From Wed 6 Jan: "next Wednesday" = Wed 13 Jan |
| "next month" | The following calendar month. Start date, if not given, = its first business day (Mon 1 Feb 2027) |
| Notice period | Count of business days **after** the request date and **before** the first day of the absence/trip. Request on Wed 6 Jan, start Wed 13 Jan → 4 business days |
| Durations | Calendar days, inclusive of first and last day. "Six weeks" = 42 days |

---

## 2. Policy documents

Twelve docs. `doc_id` format `POL-<AREA>-<NNN>`. Category is the retrieval filter value.

| doc_id | Title | Category | Format | Owner | Cross-references |
|---|---|---|---|---|---|
| POL-PTO-001 | Paid Time Off & Sick Time | `pto` | md | People Operations | HOL-002, LOA-009, PAY-011, ONB-007 |
| POL-HOL-002 | Company Holidays | `holidays` | **html** | People Operations | PTO-001 |
| POL-RMT-003 | Remote, Hybrid & International Work | `remote_work` | md | People Operations | SEC-005, PAY-011, TRV-004, EQP-008, ONB-007 |
| POL-TRV-004 | Travel & Expense Reimbursement | `expenses` | **pdf** | Finance | RMT-003, PAY-011, SEC-005 |
| POL-SEC-005 | Information Security for Employees | `security` | md | IT & Security | EQP-008, RMT-003, ESC-012 |
| POL-BEN-006 | Benefits Overview | `benefits` | **html** | People Operations | LOA-009, ONB-007, PAY-011 |
| POL-ONB-007 | Onboarding & Introductory Period | `onboarding` | md | People Operations | BEN-006, EQP-008, SEC-005, PTO-001, RMT-003 |
| POL-EQP-008 | Equipment & Devices | `equipment` | md | IT & Security | SEC-005, TRV-004, RMT-003 |
| POL-LOA-009 | Leaves of Absence | `leave` | **pdf** | People Operations | PTO-001, BEN-006, ESC-012 |
| POL-COC-010 | Code of Conduct & Anti-Harassment | `conduct` | md | People Operations + Legal | ESC-012, SEC-005 |
| POL-PAY-011 | Compensation & Payroll | `payroll` | md | Finance + People Ops | PTO-001, RMT-003, TRV-004 |
| POL-ESC-012 | HR Case Intake & Escalation | `hr_cases` | md | People Operations | COC-010, LOA-009 |

Formats: 8 Markdown, 2 HTML (HOL, BEN), 2 PDF (TRV, LOA), meeting R-2.2.

---

## 3. Paid time off & sick time — POL-PTO-001

### Accrual (full-time)

| Tenure on accrual date | Days / year | Days / month (credited in advance on the 1st of each month) |
|---|---|---|
| Under 2 years | 15 | 1.25 |
| 2 to under 5 years | 20 | 1.67 |
| 5 years or more | 25 | 2.08 |

- **Part-time** (20–29 h/week): prorated by FTE (e.g. 0.6 FTE at the 15-day tier = 9 days/year).
- **Interns**: 0.5 day/month, no carryover, no payout. **3 sick days** for the internship.
- **Contractors**: no PTO, no sick time, no company holidays (paid by contract).
- Accrual starts on day one. Each month's amount is credited on the 1st. First month: the full amount
  is credited on the start date if it is on or before the 15th, otherwise accrual starts the next month. PTO **can be used from day 31** of employment.
- **Balance cap**: 1.5 × annual entitlement. Accrual pauses at the cap.
- **Carryover**: up to **5 days** into the next year. Carried-over days **expire 31 March** and are used first.
- **No negative balances.** If PTO runs out, time off is unpaid personal leave (POL-LOA-009 §Personal leave).
- Unused accrued PTO is **paid out** when employment ends (POL-PAY-011 §Final pay).

### Requesting PTO

| Length (consecutive business days) | Minimum notice | Approver |
|---|---|---|
| 1–5 | **3** business days | Manager |
| 6–10 | **10** business days | Manager |
| More than 10 | **20** business days | Manager **and** department head (director or above) |

- Request in Harbor HR. The manager responds within **2 business days**.
- Company holidays inside a request are not deducted.
- Emergencies: notice can be waived by the manager. Use sick time or POL-LOA-009 where it applies.

### Sick time

- **8 days/year** for FT (prorated for PT), front-loaded on 1 January (hire year: prorated by month).
- Separate from PTO. No carryover, no payout. No notice needed. Tell the manager before the start of the workday.
- A doctor's note is needed only for **more than 3 consecutive** business days. More than 5 → see POL-LOA-009.
- Hire year: 8 × (months left in the year, including the start month) / 12. Uses: own illness, appointments,
  family care, domestic-violence safe time. If sick time runs out, PTO can be used.

### Details stated in POL-PTO-001 (keep consistent)

- PTO and sick time in **half-day** or full-day amounts. Pending requests reduce the available balance at once.
- Tier change mid-month: higher rate from the **next** monthly credit. Credits missed while at the cap are not made up.
- Balance above 5 days on 31 December is **forfeited**.
- Manager silent after 2 business days → contact the department head or People Ops.

---

## 4. Company holidays — POL-HOL-002

11 paid holidays a year plus **floating holidays**: **2** for FT, **1** for PT, none for contractors or
interns. Floating holidays need 3 business days' notice and do not carry over. A holiday on a
Saturday is observed on the Friday before, and one on a Sunday on the Monday after. If Christmas Day is
observed on 24 December, Christmas Eve is observed on the business day before.

| Holiday | 2026 | 2027 |
|---|---|---|
| New Year's Day | Thu 1 Jan | Fri 1 Jan |
| Martin Luther King Jr. Day | Mon 19 Jan | Mon 18 Jan |
| Presidents' Day | Mon 16 Feb | **Mon 15 Feb** |
| Memorial Day | Mon 25 May | Mon 31 May |
| Juneteenth | Fri 19 Jun | Fri 18 Jun (observed) |
| Independence Day | Fri 3 Jul (observed) | Mon 5 Jul (observed) |
| Labor Day | Mon 7 Sep | Mon 6 Sep |
| Thanksgiving Day | Thu 26 Nov | Thu 25 Nov |
| Day after Thanksgiving | Fri 27 Nov | Fri 26 Nov |
| Christmas Eve | Thu 24 Dec | Thu 23 Dec (observed) |
| Christmas Day | Fri 25 Dec | Fri 24 Dec (observed) |


### Details stated in the doc (keep consistent)

- Floating holidays credited 1 Jan, full days only, usable from day 1. Joining on/after 1 Jul: FT 1, PT 0 in the first year.
- PT and interns: holiday paid only if it falls on a scheduled workday. US calendar applies when working abroad.
- Working a holiday (pre-arranged): non-exempt 1.5× plus holiday pay; exempt get a replacement day within 60 days.
- Office closure (weather etc.) announced by 07:00, not a holiday, doesn't change business-day counts; non-exempt paid for scheduled hours.
- Doc examples: request Wed 10 Feb 2027 → start Wed 17 Feb = 3 business days (Presidents' Day). PTO 14–18 Jun 2027 = 4 days (Juneteenth).

---

## 5. Remote, hybrid & international work — POL-RMT-003

### Work arrangements

| `remote_status` | Meaning |
|---|---|
| `onsite` | Office 4+ days/week |
| `hybrid` | Office at least **2 set days/week** (Tue–Thu core days) |
| `remote` | Fully remote, living in a payroll-registered state (§1) |

- **Eligibility**: FT and PT employees who have completed the **90-day introductory period**
  (POL-ONB-007). Interns: hybrid only. Contractors: not covered (their contract governs).
- Remote/hybrid arrangements need manager approval in Harbor HR. Fully remote also needs People Ops approval.
- Moving to another state: request **30 calendar days** ahead. Only payroll-registered states are allowed.
- **Temporary domestic remote work** (anywhere in the US for hybrid/onsite staff): up to **20 business days a year**, manager approval.
  Remote employees can work anywhere in the US for short periods.
- New hires work onsite during the introductory period unless the offer letter says the role is remote from the start.
  Some roles are onsite-only (stated in the posting or offer).

### International Remote Work ("work from abroad")

| Rule | Value |
|---|---|
| Who | Eligible employees (above) who are **US citizens or hold US work authorization that permits travel**. Not interns |
| Approved countries | Canada, Mexico, United Kingdom, Ireland, Portugal, Spain, France, Germany, Netherlands, Japan, Australia, New Zealand |
| Standard limit | Up to **30 calendar days** in any rolling 12 months, approved countries only. Manager approval |
| Notice (standard) | **10** business days |
| Longer stays | **31–90 days** only by **exception**: manager + People Ops + **Tax review** (tax, payroll and permanent-establishment risk, POL-PAY-011 §Working outside the US) |
| Notice (exception) | **15** business days. Tax review takes up to 10 business days |
| Hard limits | Never more than **90 days** in a rolling 12 months. Never in a non-approved country |
| Security | Company laptop only, VPN always on, register the trip with IT at least **5 business days** before (POL-SEC-005 §Travel) |
| Hours | Core collaboration hours 10:00–15:00 US Eastern must be covered |
| Costs | Personal choice: travel, lodging, visas and coworking are **not** reimbursed (POL-TRV-004) |
| Restricted countries | Cuba, Iran, North Korea, Russia, Syria, Belarus: no work and no company devices (POL-SEC-005) |
| Counting | Calendar days incl. weekends and travel days, in the rolling 12 months up to the last day of the stay. **Vacation abroad with no work at all does not count**; any work that day (email, a meeting) does |
| Exception outcome | May be declined or approved for fewer days. Don't book travel until approved |
| Unapproved stay | Tell manager + People Ops straight away. Company pays no foreign taxes/penalties. May lead to discipline (POL-COC-010) |

---

## 6. Travel & expenses — POL-TRV-004

| Item | Rule |
|---|---|
| Pre-approval | Business trips need manager approval before booking |
| Flights | Economy under 6 hours. Premium economy for 6 hours or more. Book 14+ days ahead where possible |
| Lodging cap | **$250/night** domestic, **$300/night** international (excl. taxes) |
| Meals per diem | **$75/day** domestic, **$100/day** international. No receipts needed for per diem |
| Receipts | Needed for any item of **$25** or more |
| Submission deadline | Within **30 calendar days** of the expense. Paid in the next payroll after approval |
| Alcohol | Not reimbursable, except client entertainment approved in advance by a director |
| Mileage | IRS standard rate |
| Home-office stipend | **$500 one-time**, for `remote` or `hybrid` employees **after the 90-day introductory period**. Covers desk, chair, monitor arm, lighting. Items must be **shipped to the employee's home address in the US**. Purchases made or shipped abroad are not eligible |
| Internet stipend | **$50/month** for `remote` employees only, paid through payroll |
| Coworking | Up to $200/month for `remote` employees, with manager approval. Not while working abroad |


### Details stated in the doc (keep consistent)

- Finance contact `finance@harborlight.example`. Trip request with purpose, dates, destination, cost. Premium economy judged on a single flight's scheduled time.
- One checked bag reimbursed. Higher lodging rate only with pre-approval. Rental: economy/compact; decline extra insurance in the US.
- Per diem **75%** on first and last travel day; full per diem even if a meal is provided. Client entertainment up to **$100 per person** incl. tax and tip, manager approval.
- Stipend: also covers a second monitor, footrest; one-time for whole employment (no renewal); several purchases allowed up to $500; medical ergonomic = accommodation.
- Missing-receipt declaration for lost receipts ≥ $25. Trip claims: 30 days from the last day of the trip. Late claims only with director approval. Upgrades: pay the difference yourself.
- Doc example: 2-night Chicago trip per diem = $187.50.

---

## 7. Information security — POL-SEC-005

- MFA on every company account. Password manager required. Screen lock after **5 minutes**.
- Work only on **company-managed devices**. Personal phones may get email and chat only through MDM enrollment.
- **VPN required** on any network outside a Harborlight office. Public Wi-Fi only with VPN on.
- Data classes: **Public, Internal, Confidential, Restricted**. Restricted data (customer data, employee PII) never on personal devices or USB drives.
- **Lost or stolen device**: report to IT within **1 hour** of noticing.
- **International travel**: register with IT at least **5 business days** before leaving. No company devices to restricted countries (§5).
- Phishing: report with the "Report phish" button. Security training within **7 days** of hire, then yearly.
- Security incidents go to `security@harborlight.example`. Incidents involving employee misconduct go through POL-ESC-012.
- MFA via authenticator app or hardware key, **no SMS**. Security updates can't be delayed more than **3 days**. Personal laptops/tablets never used for work.
- Least-privilege access. Quarterly access reviews for Confidential/Restricted systems. Access removed within 5 business days of a role change and on the last working day.
- Device inspected or taken at a border: report within 1 hour of getting it back. Restricted data access only after security training.
- No Confidential or Restricted data in AI tools IT hasn't approved. Phishing simulations during the year; reporting a mistake is never punished.

---

## 8. Benefits — POL-BEN-006

| Fact | Value |
|---|---|
| Eligible | **FT** (30+ h/week): all benefits. **PT** (20–29 h/week): dental, vision, 401(k), EAP. **Interns, contractors**: none (EAP only for interns) |
| Coverage start | **1st of the month after start date** (start on the 1st → that day) |
| New-hire enrollment window | **30 days** from start date |
| Open enrollment | **1–15 November**, for coverage from 1 January |
| Qualifying life events | Change within **30 days** (birth or adoption: **60 days**) |
| Medical plans | **Harbor PPO** and **Harbor HDHP** (with HSA) |
| Employer premium share | **90%** employee-only, **75%** for dependents |
| HSA employer contribution | **$750** employee-only / **$1,500** family, yearly |
| Dental / vision | Company pays 100% employee-only, 50% dependents |
| 401(k) | Match **100% of the first 3% + 50% of the next 2%** (max 4%). **Immediate vesting** |
| Life insurance | 1× salary up to **$200,000**, company-paid |
| Disability | Short-term 60% pay after 7-day wait (up to 12 weeks). Long-term 60% after 90 days |
| EAP | Free, confidential, 6 counseling sessions per issue per year |
| Learning budget | **$1,000/year** (FT), see POL-PAY-011 |


### Details stated in the doc (keep consistent)

- Dependents: spouse/domestic partner, children (incl. step, adopted, foster) to age 26. Plan documents prevail over the overview.
- Elections inside the new-hire window apply from the coverage start date (retroactive). Life, disability and EAP start automatically.
- Open enrollment: elections roll over except HSA contributions (confirm yearly). QLE changes: birth/adoption from the event date; others from the 1st of the month after reporting. COBRA after leaving.
- **PPO**: deductible $500/$1,000, OOP max $3,000/$6,000, PCP $25, specialist $50, ER $250. **HDHP**: deductible $2,000/$4,000, OOP max $4,000/$8,000, 20% after deductible. Preventive care free on both.
- HSA employer money paid in equal amounts each payday; $1,500 for any tier with dependents. Dental: preventive 100%, basic 80%, major 50%, $1,500 annual max. Vision: 1 exam/year + glasses/contacts allowance every 12 months.
- 401(k) from the first payday, pre-tax and/or Roth. Match examples: 2%→2%, 3%→3%, 4%→3.5%, 5%+→4%.
- STD covers childbirth recovery; sick time/PTO usable in the 7-day wait. EAP: household members, 24h, financial and legal help; Harborlight never learns who uses it.

---

## 9. Onboarding & introductory period — POL-ONB-007

- **Introductory period: 90 calendar days** from start date (day 1 = start date, eligible from day 91).
- During it: no remote-work or work-from-abroad arrangement, no home-office stipend, PTO usable from day 31.
- Before day 1: laptop shipped. Day 1: I-9 section 1. I-9 documents within **3 business days**.
- Security training within **7 days**. Benefits enrollment within **30 days**.
- 30/60/90-day check-ins with the manager. Each new hire gets an onboarding buddy.
- Intro period can be extended **once** by up to 30 days, with People Ops approval.

### Details stated in the doc (keep consistent)

- Code of Conduct signed within **7 days**. Orientation every Monday (or day 1). Laptop not arrived 2 business days before start → contact IT.
- Buddy meets in week 1, then at least every 2 weeks. Extension agreed in writing **before day 90**.
- Occasional days at home by agreement during the intro period. Regular hybrid/remote only after day 90 (unless offer says remote).
- Intro period does not restart on an internal move. Employment is at will.
- Example used in the doc: start 20 Jan → coverage 1 Feb, enrollment by 19 Feb. Start Mon 14 Dec → day 90 = 13 Mar, eligible 14 Mar.

---

## 10. Equipment & devices — POL-EQP-008

- Standard laptop (14-inch, company-managed). **Refresh every 3 years.**
- One external monitor, keyboard, mouse and headset for every employee. Office or home, not both.
- Stolen or lost: report to IT within 1 hour (POL-SEC-005). Replacement shipped within 3 business days.
- Damage from normal use: replaced free. Repeated negligent loss (2nd within 12 months) needs a manager review.
- Leaving the company: return everything within **10 business days** (prepaid shipping kit). Unreturned equipment may be deducted from final pay where state law allows.
- Working abroad: take the company laptop only. No monitors or peripherals shipped abroad.

### Details stated in the doc (keep consistent)

- Engineering/data roles get a higher-spec laptop. Hybrid: shared office desks have monitors and docks.
- No company phones except on-call roles. Theft → police report number to IT.
- Old device returned within 10 business days of receiving a new one. Devices are never sold to employees.
- Medical ergonomic equipment = accommodation (People Ops), not the stipend. Software only from the company portal.

---

## 11. Leaves of absence — POL-LOA-009

| Leave | Rule |
|---|---|
| FMLA (federal) | After **12 months** and **1,250 hours** worked: up to **12 weeks** unpaid, job-protected, benefits continue |
| Paid parental leave | After **6 months** of employment: **16 weeks** birthing parent, **12 weeks** non-birthing/adoptive parent, at 100% pay. Taken within 12 months of birth/placement. Runs alongside FMLA |
| Medical leave | Sick time first (POL-PTO-001), then short-term disability (POL-BEN-006). More than 5 consecutive sick days → contact People Ops. Medical details go to People Ops only, never to the manager |
| Bereavement | **5 days** immediate family, **2 days** extended family, paid |
| Jury duty | Paid up to **10 business days** a year |
| Personal (unpaid) leave | Up to **30 calendar days**, after PTO is used up, needs manager + People Ops approval. Benefits continue |
| Military leave | Per USERRA |
| Notice | **30 days** for planned leave, or as soon as possible when not foreseeable |
| Accommodations | Requests go to People Ops, confidential, answered within **5 business days** (POL-ESC-012) |


### Details stated in the doc (keep consistent)

- Unforeseeable leave: tell People Ops within 2 business days of knowing. FMLA can be intermittent. Medical info stored separately from the personnel file.
- Parental leave: up to **two blocks** of at least 2 weeks; PT get normal PT pay; STD for childbirth runs alongside with a top-up to 100%. Interns not eligible.
- Provider certificate may be requested; fitness-to-return note for medical leave over 2 weeks.
- Bereavement: immediate = spouse/partner, child/stepchild, parent/step-parent, sibling, parent-in-law; extended = grandparent, grandchild, aunt, uncle, niece, nephew, cousin, sibling-in-law. Use within 3 months. Interns included.
- Jury duty beyond 10 days: unpaid, job protected. Military: pay difference for up to 2 weeks of training a year.
- During paid leave PTO accrual continues and holidays are paid; during unpaid leave accrual pauses and holidays are unpaid. Give 2 weeks' notice of return date where possible.
- Doc example: 6-year employee whose partner gives birth 20 Dec → 12 weeks within 12 months (this is E1006).

---

## 12. Code of conduct & anti-harassment — POL-COC-010

- Zero tolerance for harassment, discrimination (all legally protected characteristics), retaliation, threats or violence.
- **Reporting channels**: manager, any People Ops partner, `people@harborlight.example`, or the anonymous **Ethics Line** (§1). Employees don't have to report to their own manager.
- **Non-retaliation**: no adverse action for good-faith reports or for taking part in an investigation.
- **Confidentiality**: kept to the extent possible for a fair investigation. Shared only with people who need to know.
- Investigation starts within **5 business days** of the report (triage per POL-ESC-012).
- Gifts from business contacts: up to **$100** per year per source. Disclose anything above that.
- Conflicts of interest and outside jobs must be disclosed to People Ops.
- Immediate danger: call **911** first, then report.

### Details stated in the doc (keep consistent)

- Confirmed yearly. Managers pass reports to People Ops **the same day** and don't investigate.
- Interim measures possible (not discipline). Both parties told whether substantiated. Knowingly false reports breach the Code.
- Relationships: disclose only if in the reporting line or able to influence pay/reviews. Second jobs usually OK, disclose.
- Retaliation is itself an Urgent case.

---

## 13. Compensation & payroll — POL-PAY-011

| Fact | Value |
|---|---|
| Pay schedule | **Semi-monthly**, on the 15th and last day of the month. Weekend or holiday → previous business day |
| Pay review | Yearly. Decisions in **March**, effective **1 April** |
| Overtime | Non-exempt employees: 1.5× over 40 h/week. Must be pre-approved |
| Pay errors | Report to Payroll. Corrected within **2 business days** if under $500, else next payroll at latest |
| Expense reimbursements | Paid in the next payroll after approval (POL-TRV-004) |
| Final pay | Per state law. Includes unused accrued PTO (not sick time, not floating holidays) |
| Learning budget | **$1,000/year** FT. Courses, books, conferences. Manager approval |
| Working outside the US | Over 30 days a year abroad → Tax review required (POL-RMT-003). Payroll stays US. Company does not pay foreign taxes caused by unapproved stays |
| State registration | Payroll-registered states only (§1). Living in another state needs approval before moving |

### Details stated in the doc (keep consistent)

- Payroll contact `payroll@harborlight.example`. 24 paydays. Bank changes 5 business days before payday. W-2 in Harbor HR by 31 Jan.
- Pay bands in job postings, no location-based pay within payroll states. Recommendations in Feb. Hires after 1 Oct reviewed next cycle. Promotions effective 1st or 16th.
- Learning budget does not carry over. No pay advances. EAP includes financial counseling (POL-BEN-006 must say so).
- **Benefits end on the last day of the month employment ends** (POL-BEN-006 must match).
- Employees may discuss their own pay.

---

## 14. HR case intake & escalation — POL-ESC-012

| Priority | Examples | Acknowledge | Assign / act |
|---|---|---|---|
| **Urgent** | Harassment, discrimination, retaliation, safety threat, violence, self-harm risk | **4 business hours** | Investigator within **1 business day** |
| **High** | Pay error, accommodation request, leave/medical, legal or immigration issue | **1 business day** | Owner within 2 business days |
| **Normal** | Policy questions, PTO/benefits questions, data changes | **3 business days** | Within 5 business days |
| **Low** | General feedback, document requests | **5 business days** | Best effort |

- Case IDs: `HR-####`. Owned by an HR Business Partner. Escalation path: **HRBP → HR Director → Chief People Officer**.
- Sensitive cases (Urgent, and medical) are **always** escalated to a human. The assistant must give
  the reporting channels, confidentiality and non-retaliation language (POL-COC-010) and never try to resolve them itself.
- Employees can always use the Ethics Line anonymously.

### Details stated in the doc (keep consistent)

- **Business hours: 9:00–17:00 US Eastern.** Managers log cases the same business day. Ambiguous priority → the higher one.
- Missed SLA → automatic escalation. Weekly updates on open High/Urgent cases. Reopen within 10 business days.
- HR Director: overdue/complex cases or ones involving the employee's manager. CPO: executives, People Ops staff, appeals, legal risk.
- Sensitive = all Urgent + medical, accommodation, personal crisis. Automated assistants: stop, give channels + confidentiality + non-retaliation, offer a case and create it only after confirmation, ask no more detail than needed, no legal/medical advice.
- Example in the doc: Urgent report Fri 16:00 → acknowledged by Mon 12:00.

---

## 15. Compliance rules (for `check_policy_compliance`)

Each rule in code links to one doc section (the exact heading path, checked by a test). Rule IDs are stable. Tests and eval items cite them. Code: `mcp_server/compliance.py`.

| Rule ID | `request_type` | Check | Source |
|---|---|---|---|
| PTO-R1 | pto | Employment type has PTO (not contractor) | POL-PTO-001 §Purpose and Scope |
| PTO-R2 | pto | Employed 31+ days on the start date | POL-PTO-001 §Accrual › When accrual starts |
| PTO-R3 | pto | Available balance ≥ requested business days (holidays excluded) | POL-PTO-001 §Requesting PTO › Your available balance |
| PTO-R4 | pto | Notice ≥ 3 / 10 / 20 business days by length | POL-PTO-001 §Requesting PTO › Notice and approval |
| PTO-R5 | pto | More than 10 days → department-head approval required | POL-PTO-001 §Requesting PTO › Notice and approval |
| RMT-R1 | remote_work | Introductory period complete on the start date | POL-RMT-003 §Work Arrangements › Eligibility |
| RMT-R2 | remote_work | Employment type FT or PT (intern: not abroad, contractor: not covered) | POL-RMT-003 §International Remote Work › Who can work from abroad |
| RMT-R3 | remote_work | Country approved and not restricted | POL-RMT-003 §International Remote Work › Approved countries |
| RMT-R4 | remote_work | Days abroad in rolling 12 months (incl. this trip) ≤ 30, else exception + Tax review | POL-RMT-003 §International Remote Work › How long you can work abroad |
| RMT-R5 | remote_work | Total ≤ 90 days (hard limit) | POL-RMT-003 §International Remote Work › Exceptions for stays of 31 to 90 days |
| RMT-R6 | remote_work | Notice ≥ 10 business days (≥ 15 if exception) | POL-RMT-003 §International Remote Work › How long you can work abroad |
| RMT-R7 | remote_work | Advisory: register trip with IT ≥ 5 business days before | POL-SEC-005 §Travel › Registering international travel |
| EXP-R1 | expense | Submitted within 30 days of the expense | POL-TRV-004 §Claiming Expenses › Submission |
| EXP-R2 | expense | Receipt attached if amount ≥ $25 | POL-TRV-004 §Claiming Expenses › Receipts |
| EXP-R3 | expense | Within the cap for its category (lodging, meals) | POL-TRV-004 §Business Travel › Lodging, › Meals |
| EXP-R4 | expense | Home-office stipend: remote/hybrid, intro period done, not used before, shipped to US home address, ≤ $500 | POL-TRV-004 §Remote and Hybrid Stipends › Home-Office Stipend |

---

## 16. Personas (key employees)

Data as of `REFERENCE_DATE` (2027-01-06). PTO available = carryover from 2026 (shown as c/o) + January
credit. E1015–E1020 fill the org to 20 and add a few smaller edge cases.

| ID | Name | Title / dept | Location | Type | Start | Status | Manager | PTO available | Why they exist |
|---|---|---|---|---|---|---|---|---|---|
| E1001 | Evelyn Marsh | CEO / Executive | Portland, ME | FT | 2018-03-01 | hybrid | **none** | 7.08 (5.00 c/o) | Manager-less exec |
| E1002 | Dana Okafor | Chief People Officer / People Ops | Portland, ME | FT | 2019-05-06 | hybrid | E1001 | 5.58 (3.50 c/o) | Top of HR escalation |
| E1003 | Ravi Castellanos | VP Engineering | Austin, TX | FT | 2019-09-16 | hybrid | E1001 | 4.08 (2.00 c/o) | Manager of eng managers |
| **E1004** | Jordan Avery | Senior Software Engineer / Engineering | Austin, TX | FT | 2022-06-13 | hybrid | E1006 | 5.67 (4.00 c/o) | **Demo A** |
| E1005 | Lena Hartwell | HR Business Partner / People Ops | Portland, ME | FT | 2021-02-01 | hybrid | E1002 | 6.58 (4.50 c/o) | HRBP who owns cases |
| E1006 | Sam Whitaker | Engineering Manager / Engineering | Austin, TX | FT | 2020-08-03 | hybrid | E1003 | 3.08 (1.00 c/o) | Manager of E1004, E1010 |
| **E1007** | Riley Chen | Marketing Specialist / Marketing | Portland, ME | FT | 2024-09-03 | hybrid | E1008 | 6.67 (5.00 c/o) | **Demo B** |
| E1008 | Casey Morgan | Director of Marketing / Marketing | Portland, ME | FT | 2020-01-13 | onsite | E1001 | 7.08 (5.00 c/o) | Manager of E1007 (director) |
| E1009 | Alex Romero | Contract Data Engineer / Engineering | Denver, CO | **contractor** | 2026-10-05 | remote | E1006 | — | Not benefits/PTO eligible |
| E1010 | Jamie Patel | Software Engineer / Engineering | Austin, TX | FT | **2026-12-14** | onsite | E1006 | 2.50 (1.25 c/o), **usable from 2027-01-13** | **In introductory period** until 2027-03-13 (eligible 2027-03-14). Can't use PTO yet on the reference date |
| E1011 | Chris Delgado | Account Executive / Sales | Raleigh, NC | FT | 2025-04-17 | remote | E1012 | **1.50** (0.25 c/o) | Low PTO |
| E1012 | Morgan Lee | Sales Manager / Sales | Seattle, WA | FT | 2021-07-12 | remote | E1001 | 5.08 (3.00 c/o) | Working from **Brazil** (non-approved) since 2026-12-28 |
| E1013 | Robin Asante | Recruiting Coordinator / People Ops | Portland, ME | **PT 0.6** | 2025-03-03 | hybrid | E1005 | 3.75 (3.00 c/o) | Part-time benefits and proration |
| E1014 | Kai Morales | Software Engineering Intern / Engineering | Austin, TX | **intern** | 2027-01-04 | onsite | E1006 | 0.50 | Intern rules (end date 2027-06-25) |
| E1015 | Taylor Brooks | Data Scientist / Data | Portland, ME | FT | 2023-08-21 | hybrid | E1003 | 4.17 (2.50 c/o) | Already worked **20 days in Spain** (Aug 2026): only 10 standard days left in the rolling 12 months |
| E1016 | Noor Haddad | Customer Success Manager / Customer Success | Austin, TX | FT | 2024-02-05 | hybrid | E1017 | 4.67 (5.00 c/o, **2.0 pending**) | Pending PTO reduces available days |
| E1017 | Elena Vasquez | Director of Customer Success | Austin, TX | FT | 2019-11-04 | hybrid | E1001 | 6.08 (4.00 c/o) | Manager of E1016 |
| E1018 | Marcus Bell | Finance Manager / Finance | Portland, ME | FT | 2021-10-18 | onsite | E1001 | 2.08 (0.00 c/o) | Waived medical. Finance contact |
| E1019 | Hana Kobayashi | IT Systems Administrator / IT | Portland, ME | FT | 2022-03-14 | onsite | E1003 | 4.67 (3.00 c/o) | Reaches 5 years on 2027-03-14: 25-day rate from the 1 April credit |
| E1020 | Owen Fitzgerald | Product Manager / Product | Boulder, CO | FT | 2023-01-09 | remote | E1003 | 5.67 (5.00 c/o, **1.0 used**) | Used PTO reduces available days |

E1012 records the Brazil stay as `temporary_work_location`, since home location stays in
the US. This is how the SPEC's "employee in a non-approved country" is modelled.

E1006 had a baby on 2026-12-20: a qualifying life event with a 60-day benefits window (to
2027-02-18) and paid parental leave eligibility. Seed ticket HR-1004 tracks adding the newborn.
E1010's new-hire benefits enrollment window is still open on the reference date (closes 2027-01-13).

`mock_data/` is generated by `scripts/build_mock_data.py`, which checks itself against this table.

### Demo outcomes (gold)

**Demo A** — E1004, Lisbon, 42 days from Mon 2027-02-01 (to 2027-03-14), asked on 2027-01-06:

| Rule | Result |
|---|---|
| RMT-R1 intro period | pass (since 2022) |
| RMT-R2 type | pass (FT) |
| RMT-R3 country | pass (Portugal approved) |
| RMT-R4 ≤ 30 days | **fail** → needs exception: manager + People Ops + Tax review |
| RMT-R5 ≤ 90 days | pass |
| RMT-R6 notice ≥ 15 (exception) | pass (16 business days, MLK Day excluded) |
| RMT-R7 IT registration | advisory: by Fri 2027-01-22 |

Answer: not allowed under the standard 30-day limit, but eligible to request an exception. Next
steps: submit the exception request in Harbor HR **by Thu 2027-01-07** (the last day that still gives
15 business days' notice for a 1 February start), get manager approval (E1006 Sam Whitaker), People Ops
and Tax review, register the trip with IT by Fri 2027-01-22, company laptop + VPN only.
Alternative: shorten the stay to 30 days (standard approval, 10 business days' notice, request by
Thu 2027-01-14).

**Demo B** — E1007, Wed 2027-01-13 to Fri 2027-01-15 (3 business days), asked on 2027-01-06:

| Rule | Result |
|---|---|
| PTO-R1 type | pass (FT) |
| PTO-R2 31+ days | pass |
| PTO-R3 balance | pass (6.67 ≥ 3; 3.67 left after, taken from carryover first) |
| PTO-R4 notice ≥ 3 | pass (4 business days) |
| PTO-R5 > 10 days | n/a |

Answer: yes. Draft email to Casey Morgan (E1008), then mock ticket after Confirm.

---

## 17. Open decisions

1. **Reference date in the deployed demo.** Proposed: pin `REFERENCE_DATE=2027-01-06` everywhere and
   show "Demo date: Wed 6 Jan 2027" in the UI, so the video matches the eval.
2. **US-only company.** Keeps PTO/benefits/payroll to one legal system. The international angle is
   only via work-from-abroad.
