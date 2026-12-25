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
