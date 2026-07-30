---
name: hook-generator
description: Produce 6 distinct scroll-stopping hooks (first line / first 3 seconds) for any topic, in the founder's Egyptian-colloquial voice, each using a different psychological angle. Triggers on "اديني هوكس", "افتتاحيات", "hooks for", "افكار افتتاحية للبوست/الريل". Free — pure prompt methodology, uses the project Gemini gateway.
---

# Hook Generator (6 angles, Egyptian)

Adapted from charlie947/social-media-skills (MIT). Pure methodology — no paid deps. Feeds the SaaS "Copy / Social Post" module and the [reels-scripting] skill.

## Why
The first line decides 80% of reach. One topic → six different hooks across six psychological levers, so the user (or an A/B test in the SaaS) picks the strongest. Never ship one hook when six cost the same.

## The 6 angles (always produce one of each)
1. **Negative flip / warning** — "بطّل تعمل X" / "X بيضيّع فلوسك وإنت مش واخد بالك".
2. **Curiosity gap** — withhold the payoff — "الحاجة الوحيدة اللي غيّرت X ... مش اللي في بالك".
3. **Bold claim / contrarian** — "X مات، والصح دلوقتي هو Y".
4. **Specific result / number** — "عملت X في ٧ أيام من غير ميزانية".
5. **Relatable pain / callout** — "لو بتعاني من X، البوست ده ليك".
6. **Question / open loop** — "ليه X بيحصل معاك دايمًا؟ السبب واحد".

## Rules
- 100% Egyptian colloquial, never MSA — see [egyptian-voice-preference].
- Never open with "أنا".
- ≤ 12 words each; every hook must stand alone with zero context.
- No clickbait we can't pay off in the body.

## Output
A numbered list of 6 hooks, each labeled with its angle, plus a one-line note on which audience/topic each fits best. Optionally rank the top 2.
