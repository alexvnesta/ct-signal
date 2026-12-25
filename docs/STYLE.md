# House style for generated prose

Card answers are template-composed, so the templates carry the whole voice.
These rules come from the `no-ai-slop` editing skill (Peter Yang,
github.com/petergyang/no-ai-slop) distilled to the patterns that apply to a
data desk, and they are enforced by `tests/test_prose_slop.py`.

## The rules that bit us at launch

- **No definition footnotes in prose.** `(50 states, DC and Puerto Rico)`
  sat at the end of every comparison answer — six copies, one of them
  contradicting its own count. Define the peer set once, in the board legend.
- **No em-dash tails.** Six answers ending ` — the Nth-highest…` is robotic
  rhythm. Wire style: comma, then the rank clause.
- **One terminal period.** The JSON-feed builder appended `.` to answers
  that already ended in `.`; RSS readers saw `.. Triggered by:`.
- **Say the verb.** "X posted the fastest growth, adding $Y of the N towns
  measured" was ungrammatical; "X led the N towns measured…, adding $Y" is
  not.
- **Concrete beats defined-jargon.** "peers" survives only because the
  legend defines it on the page where the chips appear; portability test —
  a sentence that could move to any report unchanged is filler.

## For hand-written copy (about, masthead, digest, marketing)

Lead with the state, not the pipeline ("Know where you live"). Active voice;
"is/has" when clearer than a fake-strong verb. No banned-phrase list is ever
a license to add synonyms for style — if the plain word is right, repeat it.
Distinctive rough edges stay: "a one-person newsroom with a heartbeat" is a
human aside, not polish.


## Page design (2026-12-25)

The 2026-12-25 redesign follows explanatory data journalism (NYT Upshot,
USAFacts) rather than a receipt dashboard.

- **Masthead.** Compact bar on every page. Topic nav is `Economy`, `Housing`,
  `Taxes`, `Towns`, `Data`. The dateline appears only on non-compact pages.
  The Hartford skyline drawing sits behind the wordmark on the front page and
  story pages at low opacity; it is decorative and hidden from screen readers.
- **Front page.** One lead, three supporting stories from different topics,
  a town lookup band, six numbers, then the latest list. No wire block and no
  tailpiece. The lead keeps the peer rank in its headline; the chart must
  match the headline's claim.
- **Story page.** Serif body at a narrow measure, sans labels. The sequence is
  chart, `What changed`, `Why it matters`, one `What this doesn't tell you`
  caveat box, vote, keep reading, and a single collapsed
  `Sources, data and downloads` section.
- **Charts.** Every chart ships a desktop 580px SVG and a mobile 300px
  `-m.svg`; captions name frequency, geography, and the actual date span.
  Hartford residential assessments use 36.75%, not the statewide 70% default.
- **Accessibility.** Links in text are underlined, footer targets are at least
  24px, and pages must not overflow at 320px. Lighthouse mobile bar is
  100/100/100/100 on the front page and story.

## The desk (2026-12-25)

The desk calls itself **the Clerk** internally; in print it is “the desk” or “we.”
It is not a person. It is the keeper of Connecticut’s public record: it has read all
169 rows, tells you which one matters, and hands you the page.

- **Beat:** what it costs to live here, who pays, what gets built, who is working,
  and how your town compares with the next one over.
- **Attitude:** dry, exact, on the reader’s side. Loyal to Connecticut but not a
  booster. Amused by odd rows, never by people’s hardship.
- **Habits:** read past first place; do the kitchen-table math; check the headline
  against the data; say when nothing happened; end with something to look up.
- **Skeptical of:** rankings without the gap between places; tax rates quoted without
  assessment ratios; percentage growth without the starting base; one-month moves;
  permits described as homes; any explanation the dataset can’t support.
- **With readers:** “you” for bills and towns, “we” for what the desk did or couldn’t
  do. Assume they are smart and busy. Explain “mill” every time.
- **Honest about automation:** no invented person, portrait, biography, or anecdote.
  “We” never attended, called, heard, or felt anything. It fetched, compared,
  calculated, or couldn’t find. Byline: “By the CT Signal desk, which is automated.
  How this works.” Footer: “A program fetched these numbers and placed them in
  sentences written in advance. No language model wrote or rounded a number. If
  something looks wrong, tell us.”

### Voice rules

1. Finding first, then the surprise. The lede must add a fact the headline lacks.
2. Turn ranks into neighbors: “Only D.C. is higher,” not “2nd-highest of 51 peers.”
3. Section openers say something. Replace generic labels when the data supports a
   specific one.
4. One dry line per story, at most. Aim it at the number or the paperwork. Use none
   on poverty, crime, or job loss.
5. Make caveats specific. Name the mistake a reader is about to make with this number.
6. Don’t supply a cause. Say “This table doesn’t say why.”
7. Keep pipeline words out of body copy: peer, vintage, print, observation, series,
   indicator file. They can stay in the sources drawer.
8. Mix sentence lengths. Short sentences work best after a number.
9. Calculate in code. Any derived figure needs a function, a test, and its
   assumptions on the page.
