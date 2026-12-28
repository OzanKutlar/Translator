# Book Translator CLI

A streamlined CLI translation tool designed to accept raw book pages from browser scrapers (via Tampermonkey) and translate them using any OpenAI v1 compatible API endpoint.

## Installation

```bash
pip install -r requirements.txt
```

## Quick Start

1. Ensure your OpenAI-compatible endpoint is running (e.g. `http://localhost:34501/v1`).
2. Run the translation CLI:

```bash
python translate.py
```

3. Pick your target book from `../TranslateBook/`, or choose **＋ New book…** to create one, and your model from the live model list. Both pickers use the arrow keys: ↑/↓ to move, Enter to select, Esc to cancel. When input isn't a terminal (e.g. piped), a numbered list is shown instead; type `n` there for a new book. See [Choosing or Creating a Book](#choosing-or-creating-a-book).
4. Install `bookContent.js` in Tampermonkey and navigate to your book page on 69shuba.

## Subcommands

- `python translate.py run` (default) — Starts the ingest server and interactive REPL.
- `python translate.py models` — Prints the models available on your configured endpoint.
- `python translate.py books` — Lists books in your library, most recently translated first.
- `python translate.py check` — Tests endpoint connectivity and runs a lightweight ping completion.
- `python translate.py retry -b <BookName>` — Re-queues every Failed chapter (and any older `_failed/` batches), waits for them, then exits.
- `python translate.py prompt -b <BookName>` — Inspects the generated translation prompt.

## Inquire: Sending Chapters to combineCopy

`python inquire.py` picks a book and a chapter range, then runs `combineCopy` inside the library folder. For every chapter it passes the English file and then the raw page, as paths relative to the library:

    combineCopy '.\SuperBase Evolution\Chapter 10.md' '.\SuperBase Evolution\_raw\chapters\ch_000010.txt' …

- **From the start N**: Chapters 1 to N.
- **From the end N**: the last N translated chapters.
- **Around the middle N**: N chapters around the middle chapter. N=10 gives middle−5 to middle+4.
- **Explicit range**: e.g. `140-175`.

The last chapter is the highest translated chapter. Chapters missing their translation or raw page are skipped with a warning. `combineCopy`'s output appears directly in the console.

After the command preview, the script asks `Add a request for the model? [y/N]:`.

- **Enter or `n`** (the default) sends the files on their own.
- **`y`** lets you type a request line by line; an empty line ends it. The request is piped to `combineCopy --prompt-pipe …`, the same way `audit.py` sends its findings.
- `--request "text"` or `--request-file path` gives a request without the question. Use the file for requests with blank lines in them.
- `-y` and `--dry-run` never ask; the dry run prints the `--prompt-pipe` command.
- A request may be at most 2 MB. A combineCopy function in your PowerShell profile must forward its pipeline input (see the Audit section).

`combineCopy` can be an executable, a `.bat`/`.cmd`, a `.ps1` on PATH, or a function from your PowerShell profile.

    python inquire.py -b "SuperBase Evolution" --end 10
    python inquire.py --range 140-175 -y
    python inquire.py --middle 10 --dry-run
    python inquire.py --end 5 --request "Check every name against the raw page."

## Audit: Sending Problem Chapters to combineCopy

`python audit.py` checks a range of translated chapters from disk and sends only the chapters with problems to `combineCopy`, with the findings piped in as the prompt:

    combineCopy --prompt-pipe '.\Book\Chapter 812.md' '.\Book\_raw\chapters\ch_000812.txt' …

Pick the book and range as in `inquire.py`, with the menu or `--start N`, `--end N`, `--middle N` or `--range A-B`, or continue where the last audit stopped with `--next N` (see [Audit progress](#audit-progress)). No model is called unless you pass `--align`. For every chapter the audit looks for:

- **omission**: paragraphs with no English. A chapter without an alignment file is checked by paragraph count only;
- **addition**: English paragraphs an audit alignment matched to no Chinese paragraph;
- **length**: paragraphs, or whole unaligned chapters, far from the book's usual English length;
- **note**: Translator's Notes that make a typo claim or only say the text was kept as written;
- **name / term**: character names and locked terms missing from the English;
- **source**: unverified typo fixes;
- **review**: rejected reviewer edits;
- **incomplete**: chapters on the Incomplete list;
- **style**: grammar findings.

Continuity notes, declared skips and phrase counts are listed as *Information only* and never flag a chapter on their own.

The script prints a table of the problem chapters and saves the findings to `<Book>/_qa/audit/audit_<time>.md` (or `--findings-out`). It then asks before running combineCopy. The findings start with instructions for the receiving model; replace them with `--instructions <file>`. Each chapter's block lists numbered findings with the quoted Chinese and English lines.

- **Translator's Notes.** By default the receiving model is also asked to add the notes a sent chapter is missing: idioms, sayings, everyday expressions with a vivid literal image, and wordplay. The request includes worked examples (such as 鬼精鬼精, 'ghost smart', translated as *crafty* with a note) and asks for a `*` after every line a note explains. `--no-tns` leaves this out.
- **`--extra-tns`** also sends the chapters without findings, so every chapter in the range gets the note pass, and adds poem and film sources, title references and author slips. It costs far more tokens. It cannot be combined with `--no-tns`; `--no-extra-tns` is still accepted and does nothing.
- **`--align`** builds alignment files for chapters without one, with one model call per chapter (`-u`, `-m`, `-k` or the `TL_*` variables; it asks for a model if none is set). `--realign` rebuilds existing ones too. The model only maps Chinese paragraphs to numbered English paragraphs, so it cannot change or invent text. A map that goes backwards is refused and reported, and one English paragraph covering several Chinese ones is recorded as a merge.
- **Size limits.** combineCopy reads at most 2 MB from the pipe, and Windows caps a command line at about 32,000 characters. Larger findings are split into parts by chapter (`--max-prompt-bytes`, default 1,900,000), and the script waits for Enter between parts (`-y` does not wait). A single chapter too big for one part is cut with a note pointing to the saved file.
- **`--dry-run`** saves the findings and prints each part's command and prompt size without running anything.
- **Which combineCopy.** The executable on PATH (the pip-installed `combineCopy.exe`) is used directly. Otherwise the script runs it through PowerShell, switches to UTF-8 first, and pipes the prompt in with `$input`. A combineCopy function in your PowerShell profile must forward its pipeline input, or it receives no prompt:

      function combineCopy {
          if ($MyInvocation.ExpectingInput) { $input | combineCopy.exe @args } else { combineCopy.exe @args }
      }

### Audit progress

Each book remembers how far it has been audited in `<Book>/_qa/audit/progress.json`. The audit shows it before the range is chosen, e.g. `Last audit: Chapters 1200–1250 (2d ago) · audited through Chapter 1250`.

- A part counts as audited once combineCopy finishes it without an error. The first part covers the range from its start and the last part up to its end, so clean chapters between problem chapters count too. A range with nothing to send counts as audited at once.
- `--dry-run`, a cancelled confirmation and a failed part record nothing.
- "Audited through" is the highest chapter ever audited; auditing an older range never moves it back.
- `--next N`, or the menu's first row **Next N after the last audit**, audits the N chapters after it, up to the last translated chapter. Without an earlier audit it starts at Chapter 1.

    python audit.py -b "Doomsday Online" --next 25

## Choosing or Creating a Book

The book picker lists the books you translated recently first, newest at the top, with a hint such as `translated 2h ago · ch 1240`. Pressing Enter on the first row therefore opens the book you worked on last. Books without a recorded translation follow in alphabetical order.

- The last row, **＋ New book…**, asks for a name and creates the folder, with `Characters/Characters.json`, inside the library. In the numbered fallback, type `n`.
- An empty or missing library goes straight to the new-book prompt.
- Names may use any characters, including Chinese, except `< > : " / \ | ? *`. They cannot start or end with `.`, cannot be a reserved Windows name such as `CON` or `NUL`, and cannot match an existing book (ignoring case).
- In the console, `book` reopens the picker and `book new <name>` creates a book and switches to it.

Each time a batch saves chapters, the time and the highest chapter in that batch are written to `<Book>/_activity.json`. Books from before this file existed use the modification time of their newest chapter `.md` file instead. To count only a time window as recent, set `RECENT_WINDOW_DAYS` in `booktl/activity.py` (e.g. `30`); older books then sort alphabetically.

## Reopening a Book

The scraper sends the address of every page along with its content, and the latest one is saved as the book's **reopen address** in `<Book>/_resume.json`. When you open the book again, at startup or with `book`, the tool asks:

    ↪ Reopen Chapter 1240 at https://www.69shuba.com/txt/12345/67890? [Y/n]:

- Press Enter (yes) to open the page in your default browser. At startup it opens once the ingest server is ready.
- Type `n` to skip. Non-interactive runs never open a browser.
- The first page that arrives from the reopen address is ignored, because it was already scraped last session, and the scraper moves on to the next chapter. This also works when you open the page yourself.
- Only that first request is ignored; refreshing the page later queues it normally.
- If the ignored chapter has no translated file yet (for example, it was still pending when you quit), the log says so. Run `retry <n>` to translate it from its stored raw page.
- Pages taken with `accept` have no address and never change the reopen address.

This needs `bookContent.js` 2.4 or later.

## Coordinated Parallel Translation

Set `concurrency 3` or `concurrency 4` to translate several batches simultaneously. Coordination activates automatically when concurrency exceeds one and prior-usage lookup is enabled.

```text
batch 10
concurrency 4
coordination on
coordination status
```

Each worker scouts its own pages. The scouts run concurrently and propose new glossary terms, character names and recurring conventions. The coordinator publishes decisions in dispatch order and supplies relevant decisions to later workers, including terms their own scouts missed.

Existing glossary entries and character names take precedence. When historical excerpts need interpretation, a later batch containing the same candidate waits for the earlier batch to resolve it. Temporary proposals stay in memory. They do not immediately modify the permanent glossary.

Translation calls retain their scout conversation prefix. A short excerpt from the preceding raw chapter is included when available for speaker and narrative continuity. The excerpt is reference material only.

Before saving, competing registrations are checked against the coordinated decisions and current book data. An unambiguous competing rendering can be corrected locally in its matching marked paragraph. Ambiguous cases are reported and left for review. The optional reviewer remains available.

Completed batches commit in dispatch order. An early result can enter a bounded in-memory buffer, allowing its worker to begin another batch. The buffer normally holds up to the configured concurrency, with a minimum capacity of two replies. When the buffer is full, workers apply backpressure until earlier requests finish. Failed and cancelled batches release their position.

### Character continuity

The coordinated scout may report observations about pronouns, recurring speech, forms of address, relationships and aliases. Observations require a chapter number and an exact quotation containing the character's Chinese name. Only observations from strictly earlier chapters are supplied to another batch. Observations are advisory and remain in memory for the current book session. They do not independently alter character files or establish aliases. Quotation matching verifies that the cited text exists. The meaning of a model's interpretation may still require review.

### Paragraph-level terminology checks

After a translation returns, the coordinator compares proposed registrations and scout alternatives against applicable established renderings. An exact competing phrase may be corrected when it occurs unambiguously in an aligned paragraph containing the source term. The checker avoids broad replacements, ambiguous repeated occurrences and unrelated paragraphs. Unresolved differences are reported with chapter and paragraph identifiers. A report is a lead for inspection because legitimate paraphrases can also trigger it.

### Performance and diagnostics

No additional model call is required for routine coordination. The expanded scout can consume more tokens. `status` shows shared decisions, character evidence, local corrections, paragraph discrepancies and completed replies waiting to commit. `coordination list` shows the active provisional decisions.

For a new endpoint, begin with `batch 5` and `concurrency 2`. Increase concurrency after checking that the endpoint accepts simultaneous requests and the chapter output remains complete. A large batch combined with high concurrency can increase endpoint load, token consumption and memory use.

- `coordination on` enables shared decisions.
- `coordination off` restores independent translation decisions.
- `coordination status` displays active coordination work.
- `coordination list` displays provisional names and terms.
- `--no-coordination` or `TL_COORDINATION=off` disables coordination at startup.
- `lookup off` leaves coordination on standby once outstanding coordinated work has completed.

Change coordination mode after active batches finish. Book switching is blocked while pages, manual sessions or active translation and review work remain associated with the current book.

Coordination works within one running Translator process. Running separate Translator processes against the same book is unsupported. The coordinator reduces terminology drift but cannot establish narrative facts absent from the source or guarantee that a model obeys every decision.

## How Pages Flow

Every scraped page goes into one **pending pool**. Batches are not formed in advance: a worker cuts a batch from the front of the pool only when it is free to send one, using the batch size set at that moment. Running `batch 5` therefore applies to the very next batch.

- **With a goal**, the scraper keeps going until the goal chapter, then stops. The remaining pending pages are sent, including a final partial batch.
- **Without a goal**, the scraper is told to wait once **4 × batch size** pages are pending. Pages already in flight don't count toward that limit. Scraping resumes automatically as the pool shrinks.

Partial batches are only sent in *drain mode*, which turns on when the goal is reached, or when you run `flush`, `retry`, or shut down. It turns off by itself once the pool is empty.

### Missing and Failed Chapters

After each reply, the chapters that were sent are compared with the chapters that came back.

- **Missing**: a chapter that was sent but not returned. It is logged under the batch, e.g. `⚠ Missing Chapters 123, 125: left out of the reply (not re-queued; use 'retry missing')`.
- **Failed**: every chapter in a batch that hit an API or JSON error. The batch is also quarantined to `_failed/`. A reply cut off at the token limit (`finish_reason: length`) counts as an API error; lower `batch` or raise `maxtokens` and retry.
- **Incomplete**: a chapter that was saved but still has paragraphs missing after repair, or whose reply had no paragraph markers. See [Paragraph Repair and Incomplete Chapters](#paragraph-repair-and-incomplete-chapters).

None of these lists is re-queued automatically. Use `missing` to see them, and `retry` to send them again. A chapter leaves these lists once it is translated successfully or re-queued. The lists are stored in `<Book>/_queue_state.json`, so they survive restarts.

Pages with no readable chapter number are keyed as `page:<id>`. They can only be checked for missing by count, and `retry page:<id>` works only during the session that scraped them.

## Interactive Console Commands

Everything typed into the console is a command, so no `/` prefix is needed (a leading `/` is still accepted). Press Tab to complete command names, and type `help` for the full list:
- `book` — Reopen the book picker (recent books first, **＋ New book…** last).
- `book new <name>` — Create a new book in the library and switch to it.
- `characters [search]` — List characters and their recorded knowledge.
- `character <name> [--at chapter]` — Display source-supported character observations, optionally restricted to a historical chapter.
- `character history <name>` — Display the character's chronological knowledge history.
- `character relationships <name>` — Display relationship observations and their evidence.
- `character scan <chapters>` — Extract historical character knowledge and recover English names from existing aligned translations.
- `character register <chinese> = <english>` — Confirm a proposed character name without replacing an existing name lock.
- `rules` / `book rules` — Open the selected book's [Book Rules](#book-rules) menu to add, edit, enable, disable or delete custom translation instructions.
- `goal <n|+n|none>` — Set the stop chapter (e.g. `goal 3000`, or `goal +50` for the next 50 chapters).
- `progress` — Render current scraping and translation progress bars plus the queue line.
- `status` — View pipeline status, pending/in-flight pages, missing/failed counts, goal progress, and metrics.
- `model [id]` — Switch model directly or reopen the arrow-key model picker.
- `endpoint <url>` — Change the target API base URL.
- `batch <n>` — Adjust batch page size (default: 10). Applies to the next batch sent.
- `concurrency <n>` — Adjust active worker threads.
- `pending [all]` — Show pending chapters and in-flight batches (aliases: `buffer`, `queue`).
- `missing` — Table of Missing, Failed and Incomplete chapters with batch and reason.
- `retry [chapters]` — Re-queue chapters at the front of the pool and send them now. Ranges include both ends:
  - `retry 112-115` — Chapters 112, 113, 114 and 115.
  - `retry 120 130`, `retry ch120` — Individual chapters.
  - `retry missing`, `retry failed`, `retry incomplete`, `retry all` — Everything on the Missing, Failed or Incomplete list, or on all three.
  - `retry` — With no argument, re-queues all Failed chapters.
  - Aliases: `retranslate`, `rt`.
- `recover [#batch|chapters]` — With no argument, lists spooled batches. `recover #8` loads spooled batch 8. `recover 112-115` puts those chapters at the front of the pool *without* forcing a send, for `manual` or `flush`.
- `manual` — Copy the next batch of pending pages to clipboard for external translation.
- `paste` — Ingest translated JSON from clipboard (missing chapters are detected here too).
- `accept [force] [n]` — Take the text on the clipboard as a raw chapter page and queue it (aliases: `grab`, `clip`). See [Manual Chapter Accept](#manual-chapter-accept-clipboard).
- `accept <on|off|status>` — Watch the clipboard and queue every newly copied chapter page.
- `cancel` — Cancel manual mode or in-flight batches; their pages return to the front of the pool. A cancelled batch leaves the in-flight count at once. Its request is abandoned, with no further retries, and the worker is free for the next batch. A request the endpoint already received may still finish on the endpoint's side; its reply is ignored.
- `terms [search]` — Table of glossary terms, optionally filtered (alias: `glossary`).
- `term add <chinese> = <english> [type:<type>]` — Add or override a term and lock it as yours, e.g. `term add 秃鹫尊者 = Venerable Vulture type:title`.
- `term alias <chinese> = <term>` — Make another Chinese spelling render like an existing term (named by its Chinese or English).
- `term rm <chinese>` — Remove a term together with its aliases, or a single alias.
- `terms audit <chinese>` — Every translated chapter whose raw page contains the term, with the surrounding Chinese lines and the matching English passage.
- `terms lint [N]` — Check the whole glossary; reports only (see [Glossary Checks](#glossary-checks)).
- `terms rename <chinese> = <english> [--apply]` — Preview, or write with `--apply`, a new rendering in past chapters.
- `term same <term> = <term>` — Mark two terms as the same entity.
- `term exempt <chinese> [off]` — Stop (or resume) checking that names inside a term keep their English.
- `qa source [chapters]` — Typos the model fixed and author mistakes it kept as written (see [Source Errors](#source-errors)).
- `reviewer [id|off]` — Pick, set or turn off the reviewer model (see [Reviewer](#reviewer)).
- `review <chapters>` — Review chapters now, in the background.
- `review all <on|off>` — Review every chapter of every batch, not only flagged ones.
- `review undo <chapter>` — Restore a chapter to its version before the latest review edits.
- `style` — Show the book's Style.md and the phrase caps in use (see [Style Guide and Style Check](#style-guide-and-style-check)).
- `style init` — Create a Style.md template.
- `style check <chapters>` — Run the style check over saved chapters; reports only.
- `lookup <on|off>` — Turn the prior-usage term lookup on or off (see below).
- `repair <on|off>` — Turn paragraph repair on or off (see [Paragraph Repair and Incomplete Chapters](#paragraph-repair-and-incomplete-chapters)).
- `flush` — Send all pending pages now, including a partial batch.
- `auto <on|off>` — Pause or resume automatic sending.
- `quit` — Gracefully drain and shut down workers.

`retry` and `recover` find source pages in this order: in-flight batches, `_raw/chapters/`, older `_raw/batch_XXXX_pages.json` spools (newest first), then `_failed/` records. Chapters with no source are reported, not silently skipped.

### Manual Chapter Accept (Clipboard)

Pages don't have to come from the scraper. Copy a raw chapter page from any site or reader app (including the `第…章` title line if you can) and run `accept`. The clipboard text is queued exactly like a scraped page: it gets the same chapter detection, is stored in `_raw/chapters/` so `retry` works later, counts toward the goal, and is batched and sent with everything else in the pending pool.

- `accept` — Take what is on the clipboard now.
- `accept 120` / `accept ch120` — Same, but use Chapter 120 whatever the text says. Use it when the copy has no title line. Running it while the same text is still copied replaces the copy that was just queued under the wrong number.
- `accept force [n]` — Skip the Chinese-text check below.
- `accept on` — Watch the clipboard: every newly copied text is checked and queued, so you can copy chapter after chapter without typing. Whatever is on the clipboard when you turn it on is skipped. `accept off` stops watching; `accept status` and `status` show whether it is on.
- Aliases: `grab`, `clip`.

Copied text is accepted only when it:

- has at least 50 Chinese characters (unless `force`) and at most 200,000 characters;
- is not a translation prompt. The text `manual` copies is always skipped, so watch mode and `manual` work together;
- is not JSON. Copy a model reply and use `paste` as usual;
- is not the same text that was accepted just before.

In watch mode rejected copies only produce a dim log line, since most things you copy aren't chapters. Copied pages are accepted even when the pool is above the scraper's backlog limit. A page without a readable chapter number is queued as `Chapter ~N` (after the last chapter) or `Chapter ?` with a warning. Watch mode stops itself after 5 failed clipboard reads in a row. On Linux, `pyperclip` needs `xclip`, `xsel` or `wl-clipboard`.

### Goal progress

Progress bars count from the first chapter the scraper sends after the program starts, and both ends are included. For example, if the session starts at chapter 10 and you run `goal 30`, scraping chapters 10–20 shows `11/21` on the Scraped bar. Each chapter is counted once, even when it is retried or re-scraped.

`goal +50` set before the first page arrives covers 50 chapters starting with the first one. Set later, it means the 50 chapters after the current one.

### Logs

Each batch prints a few short lines: `→` marks a request going out, `←` the term query's answer. Everything about the reply is then printed as one block, a headline plus indented details, so batches finishing at the same time never interleave:

    → Batch #78: Term query sent (15 pages · Chapters 846–860)
    ← Batch #78: Term query returned 15 new term(s), 3 used before (梦魇圣车 ← Ch 844, …)
    → Batch #78: Translation sent to Gemini Studio
    ✔ Batch #78: Saved 15 chapters (Chapters 846–860) to 'SuperBase Evolution' in 84s · 23,410 tokens
       Added 1 character
       Added 21 terms (…) · reused 3 earlier renderings: 梦魇圣车 → Nightmare holy carriage (Ch 844), …
       ⚠ Term drift: “Seraphim” (炽天使) missing from Chapters 847–849 · “Earth Law” (地法) missing from Chapter 851

Only problems get a ⚠, and they are grouped: one Term drift line per batch (up to 3 terms, each with its chapters), one line for reused renderings missing from their first chapter, one for kept locked terms, and one for Missing chapters. API retries print one short line such as `Batch #7: Term query attempt 1/3 failed: HTTP 503 · The model is overloaded. · retrying in 1s`; the full error body is kept in the `_failed/` record. `paste` prints the same block under `Manual paste`.

### Files Written per Book

- `_raw/chapters/ch_000120.txt` — Latest raw page for each scraped or accepted chapter (source for `retry`).
- `_raw/batch_XXXX_pages.json` — Pages of every batch sent, written before the API call.
- `_raw/unsent_*.json` — Pending pages that were never sent when the program exited.
- `_failed/` — Quarantined failed batches with the model reply and error.
- `_queue_state.json` — Missing, Failed and Incomplete chapter lists.
- `Glossary.json` — Locked term renderings (see below).
- `_activity.json` — When the book was last translated and the highest chapter in that batch; orders the book picker.
- `_resume.json` — The reopen address: the URL and chapter of the last page the scraper sent.
- `_align/ch_000120.json` — Paragraph alignment: the Chinese paragraphs by marker, the English paragraph for each marker, declared skips and TNs (see below).
- `_qa/ratios.json` — Recent English/Chinese paragraph length ratios for the length check.
- `_qa/source_fixes.jsonl`, `_qa/continuity.jsonl` — Every typo the model fixed and every author mistake it kept, one JSON object per line.
- `_qa/backups/rename_<time>/` — Chapter files as they were before a `terms rename --apply`.
- `_qa/backups/review/ch_000120/` — The chapter and its alignment file before each round of reviewer edits (used by `review undo`).
- `_qa/review.jsonl` — Every reviewer edit: applied, rejected (with the reason) or undone.
- `Style.md` — The book's own style choices and phrase caps (optional).
- `Characters/CharacterKnowledge.sqlite3` — Persistent, chapter-indexed, evidence-supported character observations. Existing character Markdown files and `Characters.json` remain intact.
- `Characters/NameCandidates.json` — Recovered and proposed English character names with chapter and source-paragraph references.
- `BookRules.json` — Persistent, user-defined translation and formatting instructions, with individual enable/disable states (optional).
- `_qa/audit/audit_<time>.md` — Findings saved by `audit.py`, exactly as they were piped to combineCopy.

### Translation Approach

The model translates the author's meaning rather than word for word, so clumsy, ungrammatical or repetitive Chinese comes out as fluent English. It may restructure awkward sentences, fix grammar, resolve unclear subjects, and split or join sentences within a paragraph.

The author's style is kept:

- By default, paragraph breaks stay 1:1 with the source; source paragraphs are never merged. Active Book Rules may split an English block into smaller paragraphs while preserving its source alignment.
- Tone, register, pacing, tense, point of view and level of description stay the same, with no added flourishes or explanations.
- Characteristic repetition, catchphrases and every character's voice are preserved. Only the author's clumsiness is fixed, never a character's.
- Nothing is omitted or summarized, and the author's plot or continuity mistakes are translated as written (with a TN if they would confuse readers).
- Puns and cultural references get a `*` and a TN, and locked terms and names always take priority over fluency.

Source paragraph alignment keeps the term-drift check and the prior-usage excerpts accurate, because both rely on the English text lining up with the raw page. Book Rules can change the formatting of the English text without removing its source alignment.

### Book Rules

Type `rules` (or `book rules`) to manage custom translation instructions for the currently selected book. Select **＋ Add rule…** to create an instruction, or select an existing rule to edit, enable, disable or delete it.

For example:

- The author writes paragraphs that are too long. Split any paragraph longer than three sentences into smaller paragraphs, without omitting content.
- Format all System Interface texts, status screens and notifications as Markdown tables.
- Use italics for internal thoughts, rather than quotation marks.
- Match the original strength of profanity without softening or intensifying it.

Rules are stored in the selected book's `BookRules.json` and loaded automatically after a restart. Different books can have completely different rules. Disabled rules are retained but are not sent to the model.

Active rules are included in translation, manual export, scouting, paragraph repair and reviewer prompts. They take precedence over conflicting default formatting preferences and `Style.md` preferences, but cannot change locked terminology, character names, source meaning, alignment requirements or the response schema.

For consistency across concurrent workers, finish pending translations, manual sessions and reviews before saving rule changes. New rules apply to future processing; previously translated chapters are not automatically rewritten. The reviewer respects Book Rules when a chapter is selected for review. Use `review <chapters>` to explicitly review existing chapters, or `review all on` to review every newly translated chapter when a reviewer model is configured.

Rule compliance is model-driven. Arbitrary natural-language rules are not checked by a deterministic validator.

Rule-driven paragraph splitting uses a temporary continuation marker (`⟦+⟧`):

    ⟦12⟧ First English paragraph belonging to source paragraph 12.

    ⟦+⟧ Second English paragraph belonging to the same source paragraph.

    ⟦13⟧ The next source paragraph.

Both markers are removed from the saved Markdown. The two English paragraphs belonging to source paragraph 12 remain together in its alignment record. Markdown tables retain their normal row structure.

### Character Knowledge

Translator maintains a persistent character knowledge database in addition to its established character name mappings and Markdown descriptions. During normal translation, the model returns significant character observations alongside the existing translation response. No additional API call is required for this extraction.

Observations can describe identity, appearance, gender, pronouns, personality, speech, forms of address, aliases, titles, relationships, affiliations, ranks, abilities, equipment, status and significant events.

Each observation contains a Chinese name, category, optional subject, English description, source paragraph reference and the chapter where the evidence appears. Translator retrieves the original Chinese evidence directly from the referenced source paragraph and verifies that the character's name occurs there. A short exact quotation may also be supplied to identify a specific detail. Older quotation-only responses remain supported. This establishes the provenance of the evidence rather than independently proving the model's interpretation.

Character scans also recover English name renderings from selected existing aligned translations. A name is eligible for automatic registration if it appears in the matching saved English paragraph and does not conflict with another recovered rendering or an existing character profile. Missing or conflicting name mappings are shown as proposals in `characters` and can be confirmed with `character register <chinese> = <english>`. Existing locked names are never replaced automatically.

The historical knowledge database is transactional and persists across restarts. Repeated identical observations within a chapter are deduplicated. Repeated facts across different chapters remain as separate historical records but are deduplicated when constructing translation context.

#### Inspecting character knowledge

```text
characters
characters Lin
character Lin Feng
character history Lin Feng
character relationships Lin Feng
character Lin Feng --at 10
```

The `--at` option restricts observations to the specified chapter and earlier chapters. Character lookup may use an established Chinese or English name. Existing English name mappings and their aliases are not historically versioned, so historical lookups using the exact Chinese spelling avoid automatic alias expansion where possible.

#### Backfilling existing chapters

If you have already translated the first ten chapters of a novel, enter:

```text
character scan 1-10
```

The scanner retrieves existing raw Chinese pages and groups them into batches using the configured `batch` setting, up to 20 chapters and 60,000 source characters per request. Different batches run concurrently according to the `concurrency` setting, with a maximum of eight scan workers. The scan is bounded to 100 chapters per command and uses the currently selected model. Finish pending translations, manual sessions and reviews before starting a scan.

For example, `batch 10` followed by `concurrency 3` and `character scan 1-25` normally schedules three API calls: chapters 1–10, 11–20 and 21–25. Large sources may require more batches. If a response is malformed or has incomplete chapter coverage, only that batch is split and retried. Endpoint errors follow the API client's normal retry policy.

No saved English chapter, existing character Markdown file, glossary entry or alignment record is rewritten by character scanning. Duplicate observations are ignored. Missing raw chapters and invalid observations are reported, with rejection counts grouped by reason, such as incorrect chapter numbers, missing relationship targets or evidence that does not exactly match the source.

Successful chapter results are saved immediately. Ctrl+C cancels outstanding requests and retains already committed observations. A scan can be repeated safely; retry only the unsuccessful chapter ranges reported in the final summary.

#### Historical context and spoiler protection

Translation, scout, repair and reviewer prompts include only relevant character observations established before the earliest chapter being processed. If a chapter number is unknown, historical observations are omitted rather than guessing the correct timeline.

Undated legacy Markdown character descriptions are preserved on disk but are not included in historical prompts. Established name spellings occurring in the supplied source are still provided to maintain name consistency. Legacy name associations, glossary entries and other pre-existing context are not versioned by this feature, so complete spoiler isolation is not guaranteed for historical books.

### Paragraph Markers

Before a batch is sent, each page is split into its title line, its story paragraphs and anything after `(本章完)`. Site text is removed: the lines above the `第…章` title, lines with site names or URLs, and the end marker itself. The title becomes `⟦0⟧` and the story paragraphs `⟦1⟧`, `⟦2⟧`, … The model starts every English paragraph with the marker it translates:

    ⟦0⟧ # Chapter 120: Blood Red
    ⟦1⟧ Li Yao walked into the great hall.
    (TN: Notes are placed here by the software, right after their paragraph; see Translator's Notes.)
    ⟦2⟧ An elder looked at him.

- The send line shows how many paragraphs went out and how many site lines were removed, e.g. `→ Batch #12: Translation sent to … · 152 paragraphs · 18 site lines removed`.
- A paragraph the model leaves out on purpose (an author's note, a site notice that slipped through) must be written as `⟦31⟧ [SKIP: reason]`. Declared skips are listed under the batch, e.g. `Declared skips: Chapter 120 ⟦31⟧ (author's note)`.
- Lines after `(本章完)` are sent under `[After the chapter, not for translation]`, only as evidence for arc and volume endings.
- After the reply arrives, every chapter is checked against the paragraphs that were sent. Problems are listed under the batch as one line, e.g. `⚠ Anchors: Chapter 812 missing ⟦14–17⟧ · Chapter 815 2 unmarked paragraphs`. A reply without markers (for example a manual `paste` that lost them) is still saved and reported as not checkable. Missing paragraphs are then repaired (see [Paragraph Repair and Incomplete Chapters](#paragraph-repair-and-incomplete-chapters)).
- The markers are removed before the chapter is saved, so the `.md` files look the same as before. The pairing is kept in `<Book>/_align/ch_000120.json`. A chapter translated again without markers loses its old alignment file, and the batch log says so.
- The prior-usage lookup and `terms audit` use the alignment file when a chapter has one and show the exact paragraph (`exact aligned paragraph`) instead of a position estimate.
- `manual` copies the marked pages; `paste` checks the reply against the open manual session's pages, or against the stored raw page when no session is open.
- Every translation request (and the `manual` prompt) ends with a note naming the chapter of each page, in order, e.g. `NOTE: … You are translating Chapters 496–500, one page per chapter, in this order: page 1 = Chapter 496, …`. The numbers come from the tool's own `第N章` detection, so a site index in front of the title (`503.第500章`) cannot shift the chapter numbers.
- Extend `END_MARKERS` / `BOILERPLATE` in `booktl/segments.py` for other sites.

### Translator's Notes

Translator's Notes never go inside the chapter text. The model lists them per chapter in a `notes` list:

    {"afterId": 17, "kind": "pun", "zh": "奶", "correction": "", "text": "(TN: In gaming slang …)"}

The model is asked for `culture` notes on idioms (成语), proverbs, 歇后语, lines from poems, classics and films, historical figures, customs and references to the novel's title, and `pun` notes on wordplay. When it translates an idiom or a colloquial expression by its meaning, the note keeps the original image; the prompt's examples include 鬼精鬼精 ('ghost smart') rendered as *crafty* with a note. Every `culture` and `pun` note gets a `*` in the text right after what it explains. When the model forgets it, the software adds one at the end of the note's paragraph. `term` notes mark a changed rendering (see [Prior-Usage Lookup](#prior-usage-lookup)), and `source` notes are rare.

The software checks each note and places it on its own line directly after paragraph `afterId`. Quotation marks and punctuation around `zh` are ignored. A note is removed when:

- it only says the text was translated or kept as written;
- it is a `source` note whose `zh` is not on the page, or whose `correction` does not differ from `zh` by one or two characters;
- it is any other note whose Chinese is not on the page and whose `afterId` is not a paragraph of the chapter;
- its `kind` is not one of `pun`, `culture`, `term`, `source`.

A `culture`, `pun` or `term` note whose Chinese is not found stays after its `afterId` paragraph and is listed dimly under the batch. The batch log counts placed notes by kind, e.g. `Notes: placed 5 notes (1 pun, 4 culture) after their paragraphs`, and adds a line when a batch of 3 or more chapters has no culture or pun note at all.

Every removal is listed under the batch with the reason and the start of the note, e.g. `⚠ Removed notes: Chapter 812 after ⟦4⟧: “(TN: The raw has a typo here…” (it only says the text was kept as written)`. A note whose `zh` sits in another paragraph than `afterId` moves to the paragraph that contains it, and the batch log counts these. Notes the model still writes inside the text are left where they are and counted in a warning, unless they make a typo claim (which cannot be checked there) or only say the text was kept as written; those are removed and listed.

### Paragraph Repair and Incomplete Chapters

When a reply leaves out marked paragraphs, a repair call asks for just those paragraphs before anything is saved. It sends each missing paragraph with up to 2 neighbouring paragraphs on each side, in Chinese and in the English already written, and splices the answers in by marker. The repair call carries the same translation instructions and book context as the batch.

    → Batch #78: Repair round 1 sent (Chapter 812 ⟦14–17⟧)
       Repaired in round 1: Chapter 812 ⟦14–17⟧

- At most 2 rounds run per batch, and a round that fills nothing ends the repair.
- A chapter with more than 40 missing paragraphs is not patched; it needs a full retranslation.
- A chapter saved with paragraphs still missing, or whose reply had no markers at all, is listed as **Incomplete**, e.g. `⚠ Incomplete: Chapter 812 saved with gaps`. See it with `missing` and translate it again with `retry incomplete`.
- `paste` replies are never repaired; their gaps go straight to the Incomplete list.
- `repair off` (or `--no-repair`, `TL_REPAIR=off`) turns repair off. Chapters with gaps are then saved and listed as Incomplete.

### Length Check

Each paragraph's English length is divided by its Chinese length and compared with the book's usual ratio: the median of the most recent 3,000 paragraphs, kept in `<Book>/_qa/ratios.json`. Until 100 paragraphs are recorded, 3 English characters per Chinese character is assumed. Paragraphs with fewer than 15 Chinese characters are not judged. A paragraph under 0.35× or over 3× the usual ratio is reported, e.g. `⚠ Length check: Chapter 812 ⟦14⟧ short (0.21× usual)`. The check never changes anything.

### Glossary / Locked Terms

Character files keep people's names consistent. Everything else that must stay the same across the book lives in `<Book>/Glossary.json`: titles and nicknames (秃鹫尊者 → "Venerable Vulture"), skills, buffs and debuffs, items, places, organizations and ranks.

    {
      "version": 1,
      "terms": {
        "小丑印记": { "en": "Joker's Mark", "type": "status", "aliases": ["小丑标记"], "refersTo": "", "note": "debuff", "source": "user", "firstChapter": 1040 }
      }
    }

- Before each batch, every term whose Chinese text or one of its `aliases` appears in the pages is sent to the model as **LOCKED TERMS**, which it must use exactly. Longer spellings are matched first, so 小丑印记 wins over 小丑.
- The model registers new terms with `AddTerm` and links other spellings with `AliasTerm`. A new term whose English already belongs to a different term is not added; the batch log reports it, and `term alias` links it by hand if it really is the same term. Terms that name the same entity are linked with `LinkTerm` (see [Glossary Checks](#glossary-checks)).
- The model can never change an existing term. A different rendering is logged under the batch as `⚠ Kept locked terms: 小丑印记 stays “Joker's Mark” (model suggested …)`.
- Terms you add with `term add` are marked `"source": "user"`. The model never edits them, not even to add an alias; it logs a hint instead.
- After each reply, every chapter whose raw page contains a locked term is checked for that term's English. If it is missing, the batch's single `⚠ Term drift` line lists the term with the chapters it is missing from, e.g. `“Joker's Mark” (小丑印记) missing from Chapters 831–845`; use `retry <chapter>` if the translation really drifted. A term reported in every chapter usually means the locked English is not what the model writes; check it with `terms audit <chinese>`. Text the model skips (site headers, recommendations) can occasionally cause a false warning.
- Chinese keys and aliases must be 2–40 characters; one-character keys would match almost every page.

### Style Guide and Style Check

Nothing here rewrites text. `style init` creates `<Book>/Style.md`. The template is all comments and sends nothing until you write outside them. Everything outside `<!-- -->` comments is sent to the translator and the reviewer as a STYLE GUIDE block. Use it for choices specific to the book: how strong profanity should be, how a character's pronouns work, which names are transliterated and which translated.

The `## Capped phrases` section sets the style check's limits, one per line:

    ## Capped phrases
    - actually: 2
    - somewhat: off

`- phrase: N` allows N uses per 1,000 words before the phrase is reported; `- phrase: off` turns a built-in check off. Phrases listed here are also sent to the translator as phrases to use sparingly. The built-in caps (*actually*, *somewhat*, *couldn't help but*, *a trace of*, *at this moment*, *in the blink of an eye*) are used for detection only and are never sent to the model.

After each batch the style check reports, in one line:

- **phrases over their cap**, used at least 3 times. This is information only, because a repeated phrase can be translationese or the author's voice;
- **`a`/`an` before the wrong sound**, e.g. *an foreign*. Exceptions such as *an hour* and *a university* are allowed. A capital `A` at the start of a sentence is not checked;
- **doubled words**, apart from common intentional ones such as *no no* and *ha ha*;
- **Chinese characters left in the English**, outside Translator's Notes.

    ⚠ Style (report only): Chapter 812: wrong article: “an foreign”; “actually” ×9 (4.5 per 1,000 words; cap 2)

Grammar findings (articles, doubled words, leftover Chinese) send a chapter to the reviewer, which may fix them. Phrase counts never trigger a review on their own. When a chapter is reviewed for another reason, they are shown to the reviewer as information it must not edit for. `style check 1200-1250` runs the check over saved chapters.

### Reviewer

A second model from the same endpoint can review every batch and fix it. At startup, after the translation model, a picker offers the **reviewer model**; its first row is **Off**. Set it on the command line with `--reviewer-model <id|off>` (or `TL_REVIEWER_MODEL`), which skips the picker, and change it later with `reviewer`.

After a batch is saved, each chapter is checked again from disk:

- missing paragraphs;
- paragraphs of unusual length;
- name drift;
- locked terms whose English is missing;
- unverified typo fixes.

Chapters with findings go to the reviewer and clean chapters are skipped. `review all on` (or `--review-all`) sends every chapter. `review 120-125` reviews chapters now, in the background.

The reviewer sees each Chinese paragraph next to its saved English (`MISSING` or `SKIPPED` where there is none), the Translator's Notes, the check results as leads, and the book's locked terms and character notes (including `Voice:` lines). It is told to fix real errors only (omissions, additions, mistranslations, wrong names or terms, lost voice, plain grammar) and never to rewrite for style. It answers with exact search/replace edits:

    {"phase": "REVIEW", "summary": "…", "edits": [{"chapter": 812, "kind": "omission", "reason": "…",
      "search_replace": [{"search": "He nodded.", "replace": "He nodded.\n\n⟦15⟧ She left the hall."}]}]}

Edits are applied without asking. The file is chosen from the chapter number, never from a path. An edit is rejected, and the rejection reported, when any of these hold:

- a search text does not occur exactly once;
- it is larger than the size caps;
- it removes a Translator's Note;
- it lowers how often a locked term or character name appears whose Chinese is in the chapter;
- it uses a `⟦n⟧` marker for anything but inserting a missing paragraph.

One failing pair rejects the whole edit. An inserted `⟦n⟧` paragraph also updates the alignment file, and a chapter that becomes complete leaves the Incomplete list.

Before a chapter is first changed, the file and its alignment are copied to `_qa/backups/review/`. `review undo <chapter>` restores the newest copy; run it again to step further back. Every edit is logged to `_qa/review.jsonl`. `cancel` also stops running reviews; edits already applied are kept.

    → Batch #78 review: sent Chapters 812–813 to qwen-reviewer
    ✔ Batch #78 review: Reviewed 2 chapter(s) with qwen-reviewer · 3 edit(s) applied, 1 rejected · 8 chapter(s) passed every check
       Chapter 812: omission · ⟦15⟧ was missing
       ⚠ Chapter 813: rejected grammar edit (removes “Zhang San”) · …

### Glossary Checks

Every new term is checked as it is registered, and the results appear under the batch:

- **Same English.** A new term whose English already belongs to a different term is not added, e.g. `⚠ Not added, same English as a registered term: 光明城 “Holy City” matches 圣城`. If it is another spelling of that term, link it with `term alias`; otherwise it needs its own rendering.
- **Names inside terms.** When a term contains a registered character name or term, its English must contain that name's English. 张三剑 rendered “Azure Sword” is reported because it lacks “Zhang San”. The term is still added. Use `term exempt <chinese>` when the rendering is intended.
- **Same entity.** The model links two terms that name the same thing (two titles of one person, two names of one place) with `LinkTerm`; you can do it with `term same <term> = <term>`. LOCKED TERMS then shows `same entity as …`. Removing a term also removes links to it.

`terms lint [N]` checks the whole book at once and changes nothing. It lists:

- terms and character names that contain another name without its English;
- different terms with the same English;
- same-entity links to removed terms;
- one English word used for terms built on unrelated Chinese, e.g. “Divine” for a group of terms with 圣 and a group with 神;
- a term's English appearing in aligned paragraphs (the last N chapters with an alignment file, default 300) whose Chinese contains none of its spellings, with the Chinese most often found there instead.

`terms rename <chinese> = <new english>` shows every aligned paragraph whose Chinese contains the term and whose English contains the old rendering. Add `--apply` to write it: changed chapters are first copied to `_qa/backups/rename_<time>/`, alignment files are updated, and the term is locked as yours with the new English. Paragraphs that contain the Chinese but not the old English, and chapters without an alignment file, are listed and left alone.

### Character Name Checks

- Character context matches longer names first, so 张三丰 no longer also pulls in the profile for 张三.
- **Name drift.** A character named at least twice on the raw page whose English name, or any word of 3+ letters in it, never appears in the chapter's English is reported, e.g. `⚠ Name drift: “Li Yao” (李耀) never named in the English of Chapter 812`.
- The model keeps a `Voice:` line in each speaking character's file (how they talk) and follows it.

### Source Errors

Nothing in the Chinese is corrected or kept silently. The reply carries two lists:

- `sourceFixes`: input typos the model corrected, e.g. `{"chapterNo": "Chapter 812", "afterId": 4, "zh": "沉有", "correction": "没有"}`. A fix is *verified* when its text is on the page and the correction changes one or two characters; otherwise it is *unverified* and shown as a warning, since the translation already contains the change.
- `continuity`: author mistakes (a wrong name, a wrong number, a contradiction) kept exactly as written, with no TN.

Both appear under the batch (`Source fixes: …`, `Kept as written: …`), are appended to `_qa/source_fixes.jsonl` and `_qa/continuity.jsonl`, and can be browsed with `qa source [chapters]`.

### Prior-Usage Lookup

A term the model never registered may still have been translated before, e.g. 血魔印 as "Blood Demon Seal" in Chapter 300. To stop Chapter 900 from coining a second rendering, each batch makes two calls while the lookup is on:

1. **Term scout.** The batch opens a conversation with the model: the full translation instructions and book context, then a user turn asking it to list the glossary terms it plans to register for these pages (`candidateTerms`). Nothing is translated yet.
2. **Lookup.** Candidates that are already locked, known characters, or not in the pages are dropped, and at most 15 are kept. Each one is searched in `_raw/chapters/` among chapters that already have a translated `.md` file; the current batch is skipped. For up to 3 hits (earliest, most recent and one in between) an excerpt is cut out with surrounding context: the Chinese line with the term plus up to 3 lines on each side (at most 700 characters), and the matching English paragraph plus up to 4 paragraphs on each side (at most 1,600 characters). Adjust `ZH_CONTEXT_LINES`, `ZH_EXCERPT_CHARS`, `EN_CONTEXT_PARAGRAPHS`, `EXCERPT_CHARS` and `CONTEXT_BUDGET` in `booktl/termlookup.py` to change this. Chapters with an alignment file (see [Paragraph Markers](#paragraph-markers)) give the exact paragraph. For older chapters the passage is placed by position in the chapter, then moved onto the paragraphs that mention the names and locked terms found next to the hit ("anchors").
3. **Translation.** The translation call continues the same conversation. The scout's reply goes back in as the model's own turn, followed by a user turn with the **PRIOR USAGE** results and the request to translate the pages. The model therefore sees both what it proposed and what earlier chapters actually wrote, and is told that its proposals were made without seeing those chapters: wherever an earlier rendering exists, it replaces the proposal. The model reuses it and registers it with `AddTerm`; `firstChapter` becomes the earliest chapter found, and the batch's terms line shows `reused 1 earlier rendering: 血魔印 → Blood Demon Seal (Ch 300)`.

- If earlier chapters disagree, the earliest rendering wins and the other one is put in the term's note.
- If the model decides the old rendering does not fit the current context, it uses a new one, notes `previously written as X`, and adds `(TN: This was written as X in earlier chapters, but Y fits the current context better.)` to the chapter.
- After a term is registered this way, the translation of its `firstChapter` is checked for the registered English. If it is not there, the batch warns, e.g. `⚠ Reused but not in its first chapter: “Fire Seed” (火种, Ch 1)`. Check with `terms audit <chinese>` and fix it with `term add`. A deliberate change (the TN case above) triggers the same warning and can be ignored.
- If the term query fails or its reply is not usable JSON, it is re-sent once (the normal HTTP retries still apply inside each attempt). If that fails too, the batch is not translated: it is quarantined to `_failed/` and its chapters are listed as Failed, so `retry failed` sends them again later. If the local search itself fails, the batch is marked Failed at once, because re-sending cannot fix it. With `lookup off`, batches go out as a single translation call.
- Both calls start with the same messages: the scout call carries the full system prompt and book context, and the translation call repeats them plus the two scout turns. The pages are therefore sent twice per batch, and the scout call is a few thousand tokens larger than a bare term list would need. Endpoints with prompt caching (for example Gemini's implicit caching) can bill the repeated prefix at the cached rate. Turn the lookup off with `lookup off`, `--no-term-lookup` or `TL_TERM_LOOKUP=off`.
- `python translate.py prompt -b <BookName>` shows the single-call messages, the scout conversation, and a sample of the follow-up turn.
- Only chapters with a stored raw page in `_raw/chapters/` are searched. `manual` / `paste` and `--dry-run` skip the lookup.
- Site text is ignored: everything above the `第…章` title line, everything from `(本章完)` on, and lines with site names or URLs. Extend `END_MARKERS` / `BOILERPLATE` in `booktl/segments.py` for other sites.
- `terms audit <chinese>` uses the same search, so you can check a rendering before `term add`.

### Arc / Volume Tracking

When the author explicitly marks a chapter as the end of an arc or volume (for example `（第一卷完）` or an author's note saying the volume is over), the model reports it in an `arcEnds` list and the translator records it in `<Book>/Arcs.json`. The model is told never to guess endings from the plot, so a book only gains an entry when the author actually declares one.

    {
      "version": 1,
      "bookName": "",
      "author": "",
      "arcs": [
        { "endChapter": 2001, "storyEndChapter": 2000, "name": "Volume 1: Above the Ruins", "type": "volume", "source": "model" }
      ]
    }

- Each arc starts one chapter after the previous one ends, so start chapters are not stored.
- An ending is only accepted for a chapter that was in the same reply. Re-translating a chapter never creates a duplicate.
- An author's afterword ("Thoughts on Volume 1", 卷末感言) up to 5 chapters after an ending is folded into that volume. `endChapter` moves to the afterword and `storyEndChapter` keeps the chapter where the story ended.
- `bookName` and `author` are left empty by the translator; the PDF tool fills them in. Arcs you define yourself (`"source": "user"`) are never moved.
- Recorded endings are sent to the model as context so afterwords reuse the exact same name.
- Every change is logged under the batch, e.g. `Volume end recorded at Chapter 2000: “Volume 1: Above the Ruins”`.
