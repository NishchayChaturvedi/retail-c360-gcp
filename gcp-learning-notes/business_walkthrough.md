# Business Walkthrough: Retail Customer 360 on GCP

Plain-language story of the project for business stakeholders. Updated after every phase.
Figures marked *illustrative* explain a concept; all other figures come from verified runs
(see `ROADMAP.md`).

Last updated: Phase 3 complete (2026-12-07)

---

## The business problem

An omnichannel retailer sells in stores and online. Its customer data is messy: the same
shopper appears several times across systems, so the business cannot answer basic
questions such as "who are our best customers?", "who returns the most?" or "which
products are customers unhappy with?"

**Running example: Maria, one real shopper who looks like three customers** *(illustrative)*

| System | Name | Email | Phone | Loyalty ID |
|---|---|---|---|---|
| Store POS | Maria Lopez | MARIA.LOPEZ42@GMAIL.COM | (408) 555-1234 | LY4417 |
| Website guest checkout | maria lopez | maria.lopez42@gmail.com | none | none |
| Store receipt by text | none | none | 408.555.1234 | none |

Without cleanup, the business sees three small customers instead of one valuable one.

---

## Phase 1: One trusted customer view (done)

**What we did:** collected raw store and online data, cleaned it, and recognized Maria as
one person using a strict rule order: loyalty ID first, then email, then phone.

| Master customer | Profiles merged | Orders | Net spend | Return rate | Shops in |
|---|---|---|---|---|---|
| MC_1a2b… (Maria, *illustrative*) | 3 | 14 | $1,240 | 6% | Both channels |

**Whole business (verified):**

| Measure | Value |
|---|---|
| Customer records in | 10,000 |
| Real customers identified | 8,308 |
| Customers stitched from 2+ profiles | 1,590 |
| Sales after discounts | $6,537,537 |
| Returns | $238,651 |
| Net revenue | $6,298,886 |
| Gross margin | 46.2% |
| Preference: store / online / both / no purchases | 3,221 / 2,262 / 1,400 / 1,425 |

**Business value:** marketing, loyalty and finance all count customers the same way.

---

## Phase 2: Quality control and privacy (done)

**Automatic checks on every run.** Example: total revenue in the customer table must
match the order table to the cent. Verified difference: **$0**.

**Measured matching accuracy** against a known answer key:

| Question | Result | Why it matters |
|---|---|---|
| Were two different people ever merged? | Never (precision 100%) | Showing one customer another's orders is a privacy incident |
| How many true duplicates were caught? | 99.5% (recall) | Missed duplicates understate customer value |
| Which were missed, and why? | Family members sharing one phone, held apart on purpose | When unsure, keep separate |

**Privacy by role:** the same customer looks different depending on who asks *(values illustrative)*:

| Who | Email | Phone | Birth date |
|---|---|---|---|
| Data engineer | maria.lopez42@gmail.com | 4085551234 | 1988-06-14 |
| Analyst | XXXXX@gmail.com | last 4: 1234 | 1988 |
| Anyone else | Access denied | Access denied | Access denied |

**Business value:** analysts get the insight they need without seeing personal details.

---

## Phase 3: Teaching the system to read customer text (done)

Retailers hold lots of **text**: reviews, return reasons, support chats. We created a
realistic set and had Google's AI convert each item into a "meaning fingerprint," so
similar ideas can be found even when they use different words.

| What a customer wrote | What someone searches for | Matched? |
|---|---|---|
| "Runs a full size small" | "too tight" | Yes |
| "Zipper broke within a week" | "poor durability" | Yes |
| "Customer asked about holiday hours" | "too tight" | No |

**Verified volumes:** 1,000 product descriptions; 5,000 customer interactions (2,000
reviews, 1,800 return explanations, 1,200 support chats); no personal contact details in
any text.

**Answer key for later grading:** 35 known facts planted in the text, chosen from the real
return data. Example: the shoes with the most "did not fit" returns get reviews saying
they run small. Later phases are graded on whether the AI finds these.

**Quality signal:** when asked for products similar to a given product, the AI picked
items from the same category 67% of the time, versus 5% by chance.

---

## What is left

| Phase | Business outcome | Example |
|---|---|---|
| **4 Ask questions in plain English** | Staff get answers with cited evidence | Q: "Which shoes do customers say run small?" A: "Solace Shoes 427 and two others. Evidence: 23 reviews and returns [INT-0412, …]" |
| | It refuses rather than guesses | Q: "How is our new e-bike selling?" A: "No evidence in the data." |
| **5 Predict who will leave and who is worth most** | Trained models score every customer | "Maria: 72% churn risk, $1,900 expected 12-month value, segment 'high-value returner'" |
| **6 Read product photos** | AI describes images (color, style, visible defects) and links them to returns | "Products flagged for weak straps return at 2x the average" |
| **7 Retention assistant with a report card** | Suggests actions for at-risk high-value customers, graded against the answer key | "Maria: high value, rising churn risk, 3 fit returns; suggest a size-guide email." Score: right evidence 18/20, refused 4/4 trick questions |
| **8 Simple screen** | Non-technical users can try it | Question box, answer, sources, customer scores |

*Phase 4-8 examples are illustrative until those phases are verified.*

---

## Risks and decisions a business owner should know

| Topic | Decision | Trade-off |
|---|---|---|
| Matching rules | Strict rules, never merge on doubt | A few true duplicates stay split (0.5% of shoppers with duplicates) |
| Privacy | Analysts see masked fields only | Advanced "mask on the fly" needs a company-level Google Cloud setup we do not have; we pre-mask instead |
| AI location | Text-reading model runs on Google's global service; data storage stays in the US West region | Fine for synthetic data; regulated data would need a region-locked model |
| AI cost control | $20/month alert, AI steps run separately from daily data refresh | Alerts warn but do not stop spend |
| Model changes | Models chosen by live test, not hardcoded | Google retires models on a schedule (one we planned to use was retired in Oct 2026) |
