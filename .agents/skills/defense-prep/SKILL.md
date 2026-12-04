---
name: defense-prep
description: Prepares the candidate for the live technical defense — generates likely reviewer questions, live-change drills (add a convention, callable bond, floating-rate note, new holiday calendar) and writes docs/DEFENSE_NOTES.md. Use when the user asks to prepare for the interview, viva, defense or live-coding round.
---

# Defense Prep

## Goal
20% of the marks are the live defense, where the panel changes constraints on the spot. Make sure the candidate can explain and extend every part of the code.

## Instructions
1. Write `docs/DEFENSE_NOTES.md` with:
   - A 60-second architecture pitch.
   - For each module: what it does, the key formula, why this data structure, one alternative rejected and why.
   - 25 likely questions with short answers (e.g. why Newton + Brent? why backward schedule generation? clean vs dirty? why the Decimal oracle? what happens with negative yields? how would you price a callable/FRN? what breaks at 10x?).
2. Prepare live-change drills and verify each can be done in ≤ 15 minutes thanks to the plugin registry:
   - Add a new day-count convention (e.g. ACT/365L or NL/365) + test.
   - Add a new holiday calendar.
   - Add a step-up coupon or amortising principal schedule.
   - Sketch a callable bond (yield-to-worst) and a floating-rate note.
3. Quiz the candidate: ask one question at a time and wait for their answer before giving feedback.

## Constraints
- Explanations must be in simple language the candidate can repeat in their own words.
