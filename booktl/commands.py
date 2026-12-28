"""Interactive console command handlers. Commands are bare words; a leading '/' is optional."""

import re
import time

from rich.markup import escape
from rich.table import Table

from . import console as con
from . import glossary
from . import storage
from . import termlookup
from . import character_names, characters, knowledge, knowledge_scan, menu, qalog, rules, style, termlint, termrename
from .client import ApiClient
from .config import Config, ConfigError
from .library import ask_reopen, create_book, open_url, select_book
from .parsing import format_chapter_ranges
from .pipeline import Pipeline, HAS_CLIPBOARD, describe_entries
from .progressbar import render_bars
from .workpool import parse_selection

if HAS_CLIPBOARD:
    import pyperclip

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import Completer, Completion
    from prompt_toolkit.patch_stdout import patch_stdout
    HAS_PROMPT_TOOLKIT = True
except ImportError:
    HAS_PROMPT_TOOLKIT = False

# The console runs until the user quits; this bound only guards against a runaway loop.
MAX_REPL_ITERATIONS = 10_000_000
MAX_PROBLEM_ROWS = 200
MAX_TERM_ROWS = 300
MAX_AUDIT_WARNINGS = 5
TERM_USAGE = (
    "Usage: term add <chinese> = <english> [type:<type>] · "
    "term alias <chinese> = <term> · term same <term> = <term> · "
    "term exempt <chinese> [off] · term rm <chinese>"
)
RENAME_USAGE = "Usage: terms rename <chinese> = <new english> [--apply]"
QA_USAGE = "Usage: qa source [chapters], e.g. qa source or qa source 120-140"
RENAME_PREVIEW = 5
PREVIEW_CHARS = 300
ALIASES = {
    "exit": "quit", "q": "quit", "?": "help", "setpage": "batch",
    "buffer": "pending", "queue": "pending", "retranslate": "retry", "rt": "retry",
    "glossary": "terms", "grab": "accept", "clip": "accept",
}
ACCEPT_USAGE = "Usage: accept [force] [<chapter>] · accept <on|off|status>"
_BATCH_REF_RE = re.compile(r"^(?:#|b(?:atch)?\s*#?)\s*(\d+)$", re.IGNORECASE)
_ACCEPT_CHAPTER_RE = re.compile(r"^(?:ch(?:apter)?\.?\s*)?(\d{1,7})$", re.IGNORECASE)

HELP_ROWS = (
    ("status", "Display live status, pipeline counters, and current settings."),
    ("model [id]", "Switch model directly, or open the arrow-key model picker."),
    ("endpoint <url>", "Change target API base URL."),
    ("key <token|none>", "Set or clear the API authorization bearer key."),
    ("batch <n>", "Set pages per translation batch (alias: setpage). Applies to the very next batch sent."),
    ("concurrency <n>", "Adjust active parallel worker threads."),
    ("temp <0.0-2.0>", "Adjust model generation temperature."),
    ("maxtokens <n|none>", "Set or clear maximum response tokens."),
    ("jsonmode <auto|on|off>", "Configure JSON formatting parameter handling."),
    ("book", "Switch target book. Recently translated books are listed first; the last row creates a new book."),
    ("book new <name>", "Create a new book folder in the library and switch to it."),
    ("rules", "Manage the selected book's translation rules: add, edit, enable, disable and delete."),
    ("book rules", "Open Book Rules for the currently selected book."),
    ("characters [search]", "List known characters and their recorded knowledge."),
    ("character <name> [--at chapter]", "Inspect character knowledge, optionally restricted to a historical chapter."),
    ("character history <name>", "Show chronological source-supported observations for a character."),
    ("character relationships <name>", "Show recorded relationships and supporting evidence."),
    ("character scan <chapters>", "Extract historical knowledge and recover character names from saved translations."),
    ("character register <chinese> = <english>", "Confirm a proposed English character name without replacing existing name locks."),
    ("goal <n|+n|none>", "Set or clear the stop chapter. With a goal the scraper runs until the goal; without one it waits at 4 x batch size pending pages."),
    ("progress", "Display current scraping and translation progress bars."),
    ("pending [all]", "List pending chapters and in-flight batches; 'all' lists every page (aliases: buffer, queue)."),
    ("missing", "List chapters left out of replies, chapters from failed batches, and chapters saved with missing paragraphs (Incomplete). None are re-queued automatically."),
    ("retry [chapters]", "Re-queue and send chapters now: retry 112-115, retry 120 130, retry missing, retry failed, retry incomplete, retry all. No argument re-queues all failed chapters (aliases: retranslate, rt)."),
    ("recover [#batch|chapters]", "No argument lists spooled batches. 'recover #8' loads batch 8; 'recover 112-115' loads chapters to the front of the pool without forcing a send."),
    ("terms [search]", "Show the glossary of locked terms (titles, skills, debuffs, items, places...), optionally filtered (alias: glossary)."),
    ("term add <chinese> = <english> [type:<type>]", "Add or override a term and lock it as yours; the model never changes your terms."),
    ("term alias <chinese> = <term>", "Make another Chinese spelling render like an existing term (named by its Chinese or English)."),
    ("term rm <chinese>", "Remove a term together with its aliases, or remove a single alias."),
    ("terms audit <chinese>", "Show every translated chapter whose raw page contains a term, with the surrounding Chinese lines and the matching English passage."),
    ("terms lint [N]", "Check the whole glossary: names inside terms without their English, terms sharing an English rendering, broken links, one English word for unrelated Chinese, and English used where its Chinese is absent (last N aligned chapters, default 300). Reports only."),
    ("terms rename <chinese> = <english> [--apply]", "Show which aligned paragraphs would get the new rendering; --apply writes them (with backups) and locks the term as yours."),
    ("term same <term> = <term>", "Mark two terms as the same entity (two titles of one person, two names of one place)."),
    ("term exempt <chinese> [off]", "Stop (or resume) checking that names inside this term keep their English."),
    ("qa source [chapters]", "Show the typos the model fixed and the author mistakes it kept as written."),
    ("style", "Show the book's Style.md: what is sent to the model and which phrase caps the style check uses."),
    ("style init", "Create a Style.md template. It sends nothing until you write outside its comments."),
    ("style check <chapters>", "Run the style check over saved chapters, e.g. style check 1200-1250. Reports only."),
    ("lookup <on|off>", "Toggle the prior-usage term lookup: a short scout call before each batch so new terms reuse earlier renderings."),
    ('coordination <on|off|status|list>', 'Share provisional terminology and character names across concurrent translations.'),
    ("repair <on|off>", "Toggle paragraph repair: paragraphs a reply left out are asked for again (at most 2 rounds) before the chapter is saved."),
    ("reviewer [id|off]", "Pick the reviewer model (same endpoint), set it by id, or turn it off. The reviewer checks each batch and fixes problems with search/replace edits."),
    ("review <chapters>", "Review chapters now, e.g. review 120-125; runs in the background."),
    ("review all <on|off>", "Review every chapter of every batch instead of only the chapters the checks flagged."),
    ("review undo <chapter>", "Restore a chapter to its version before the latest review edits; repeat to step further back."),
    ("flush", "Send all pending pages now, including a final partial batch."),
    ("auto <on|off>", "Toggle auto-dispatching (turn off to keep pages pending for manual)."),
    ("manual", "Copy the next batch of pending pages to the clipboard for external translation."),
    ("paste", "Ingest translation JSON response from clipboard."),
    ("accept [force] [n]", "Take the text on the clipboard as a raw chapter page and queue it. 'accept 120' sets the chapter number; 'force' skips the Chinese-text check (aliases: grab, clip)."),
    ("accept <on|off|status>", "Watch the clipboard and queue every newly copied chapter page automatically."),
    ("cancel", "Abort manual mode and in-flight batches; their pages return to the front of the pending pool."),
    ("raw <on|off>", "Toggle saving raw model responses to _raw/."),
    ("clear", "Clear terminal screen."),
    ("help", "Show this list (alias: ?)."),
    ("quit", "Gracefully shut down workers and exit (aliases: exit, q)."),
)


class ReplContext:
    def __init__(self, cfg: Config, pipeline: Pipeline, client: ApiClient):
        self.cfg = cfg
        self.pipeline = pipeline
        self.client = client


# ----------------------------------------------------------------------
# Display helpers
# ----------------------------------------------------------------------

_REPORT_PRINTERS = {"ok": con.ok, "info": con.info, "warn": con.warn, "fail": con.fail, "dim": con.dim}


def print_report(report) -> None:
    """Print (level, message) pairs returned by pipeline operations."""
    for level, message in report or []:
        _REPORT_PRINTERS.get(level, con.info)(message)


def print_help() -> None:
    table = Table(title="Available Commands", border_style="blue")
    table.add_column("Command", style="cyan", no_wrap=True)
    table.add_column("Description", style="white")
    for usage, description in HELP_ROWS:
        table.add_row(escape(usage), escape(description))
    con.console.print(table)
    con.dim("A leading '/' is optional, so '/goal 30' still works. Press Tab to complete command names.")


def print_spooled(ctx: ReplContext, limit: int = 15) -> None:
    """Show the most recent spooled batches in _raw/."""
    book_dir = ctx.cfg.book_dir
    if not book_dir:
        con.warn("No book directory selected.")
        return
    try:
        records = storage.list_spooled(book_dir)
    except OSError as e:
        con.fail(f"Could not read _raw/: {escape(str(e))}")
        return
    if not records:
        con.info("No spooled batches found in _raw/.")
        return

    shown = records[-limit:]
    table = Table(title=f"Spooled Batches (latest {len(shown)} of {len(records)})", border_style="magenta")
    table.add_column("Batch", style="cyan", justify="right")
    table.add_column("Chapters", style="bold green")
    table.add_column("Pages", justify="right")
    table.add_column("Spooled At", style="dim")
    for rec in shown:
        ts = rec.get("timestamp")
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if isinstance(ts, (int, float)) else "?"
        pages = str(rec["pages"]) if rec.get("pages") is not None else "[red]unreadable[/red]"
        ch_str = rec.get("chapters") or "[dim]?[/dim]"
        table.add_row(f"#{rec['batch_id']}", ch_str, pages, when)
    con.console.print(table)
    con.info(
        "Load a batch with [bold cyan]recover #<batch_id>[/bold cyan] (e.g. recover #8), "
        "or chapters with [bold cyan]recover 112-115[/bold cyan]."
    )


def _current_chapter_text(tr: dict) -> str:
    curr = tr.get("current_chapter")
    if curr is None:
        return "(None yet)"
    return f"Chapter {'~' if tr.get('is_inferred') else ''}{curr}"


def _goal_status_text(tr: dict) -> str:
    """Rich-markup description of the goal, matching the progress bars."""
    state = tr.get("goal_state", "none")
    goal = tr.get("goal_chapter")
    if state == "pending":
        return f"[bold yellow]Next {tr.get('pending_goal_offset')} chapters (waiting for first chapter)[/bold yellow]"
    if state == "waiting":
        return f"[bold yellow]Chapter {goal} (waiting for first chapter)[/bold yellow]"
    if state == "behind":
        return f"[bold red]Chapter {goal} (before session start, goal passed)[/bold red]"
    if state != "active":
        return "(None set)"
    sc_done, total, _ = tr.get("scrape_progress", (0, None, None))
    tr_done = tr.get("translate_progress", (0, None, None))[0]
    if not total:
        return f"[bold green]Chapter {goal}[/bold green]"
    return (
        f"[bold green]Chapter {goal}[/bold green] "
        f"({sc_done}/{total} scraped, {tr_done}/{total} translated, {total - sc_done} left to scrape)"
    )


def _print_bars(tr: dict, queue: dict | None = None) -> None:
    con.console.print("\n" + render_bars(tr, queue=queue) + "\n", markup=False, highlight=False)


def _pending_text(s: dict) -> str:
    limit = s.get("backlog_limit")
    cap = f" (scraper waits at {limit})" if limit else " (no cap while a goal is set)"
    drain = " · [yellow]drain mode[/yellow]" if s.get("drain") else ""
    return f"{s['pending']}{cap}{drain}"


def print_status(ctx: ReplContext) -> None:
    s = ctx.pipeline.stats()
    c = s["counters"]
    tr = s.get("tracker", {})

    table = Table(title="Pipeline Status", border_style="cyan")
    table.add_column("Setting / Metric", style="bold white")
    table.add_column("Value", style="green")

    start = tr.get("session_start")
    table.add_row("Target Book", escape(s["book"]) if s["book"] else "(None)")
    table.add_row("Current Chapter", _current_chapter_text(tr))
    table.add_row("Session Start", f"Chapter {start}" if start is not None else "(waiting for first chapter)")
    table.add_row("Stop Goal", _goal_status_text(tr))
    table.add_row("Endpoint", escape(s["endpoint"]))
    table.add_row("Model", escape(s["model"]) if s["model"] else "(None)")
    table.add_row("Batch Size", str(s["batch_size"]))
    table.add_row("Concurrency", str(s["concurrency"]))
    table.add_row("Temperature", str(s["temperature"]))
    table.add_row("JSON Mode", s["json_mode"])
    table.add_row("Auto Dispatch", "[green]ON[/green]" if s["auto_dispatch"] else "[yellow]PAUSED[/yellow]")
    table.add_row("Term Lookup", "[green]ON[/green]" if s.get("term_lookup") else "[yellow]OFF[/yellow]")
    state = '[green]ACTIVE[/green]' if s.get('coordination_active') else ('[yellow]STANDBY[/yellow]' if s.get('coordination') else 'OFF')
    table.add_row('Coordination', state)
    counters = s.get('counters', {})
    table.add_row('Shared decisions', str(counters.get('shared_decisions', 0)))
    table.add_row('Consistency corrections', str(counters.get('consistency_corrections', 0)))
    table.add_row('Paragraph drift', str(counters.get('paragraph_drift', 0)))
    table.add_row('Character evidence', str(counters.get('continuity_hints', 0)))
    table.add_row('Waiting to commit', f"{s.get('waiting_commit', 0)}/{s.get('reply_buffer_limit', 0)}")
    table.add_row("Paragraph Repair", "[green]ON[/green]" if s.get("repair") else "[yellow]OFF[/yellow]")
    if s.get("reviewer"):
        scope = "every chapter" if s.get("review_all") else "flagged chapters"
        table.add_row("Reviewer", f"[green]{escape(s['reviewer'])}[/green] · {scope}")
    else:
        table.add_row("Reviewer", "[yellow]OFF[/yellow]")
    table.add_row("Manual Active", f"[yellow]YES ({s['manual']} pages)[/yellow]" if s["manual_active"] else "NO")
    table.add_row("Clipboard Watch", "[green]ON[/green]" if s.get("clipboard_watch") else "OFF")
    table.add_row("Pending Pages", _pending_text(s))
    table.add_row("In-Flight", f"{s['in_flight_batches']} batch(es), {s['in_flight']} page(s)")
    table.add_row("Missing Chapters", f"[bold yellow]{s['missing']}[/bold yellow]" if s["missing"] else "0")
    table.add_row("Failed Chapters", f"[bold red]{s['failed']}[/bold red]" if s["failed"] else "0")
    table.add_row("Incomplete Chapters", f"[bold magenta]{s['incomplete']}[/bold magenta]" if s.get("incomplete") else "0")
    table.add_row("Chapters Saved", f"[bold green]{c['chapters_saved']}[/bold green]")
    table.add_row("Pages Received", str(c["pages_seen"]))
    table.add_row("Failed Batches", f"[bold red]{c['failures']}[/bold red]" if c["failures"] else "0")
    table.add_row("Total Tokens Reported", f"{c['tokens']:,}")

    con.console.print(table)
    _print_bars(tr, ctx.pipeline.queue_counts())


# ----------------------------------------------------------------------
# Command handlers: each takes (ctx, args)
# ----------------------------------------------------------------------

def cmd_help(ctx: ReplContext, args: list[str]) -> None:
    print_help()


def cmd_clear(ctx: ReplContext, args: list[str]) -> None:
    con.console.clear()


def cmd_status(ctx: ReplContext, args: list[str]) -> None:
    print_status(ctx)


def cmd_goal(ctx: ReplContext, args: list[str]) -> None:
    if args:
        con.ok(ctx.pipeline.tracker.set_goal(args[0]))
        ctx.pipeline.wake_workers()
        return
    tr = ctx.pipeline.tracker.snapshot()
    con.info(f"Stop goal: {_goal_status_text(tr)}")
    if tr.get("goal_state") == "none":
        con.info("Usage: goal <chapter_number>, goal +<offset>, or goal none")


def cmd_progress(ctx: ReplContext, args: list[str]) -> None:
    _print_bars(ctx.pipeline.tracker.snapshot(), ctx.pipeline.queue_counts())


def cmd_model(ctx: ReplContext, args: list[str]) -> None:
    if not args:
        ctx.client.select_model(ctx.cfg)
        return
    new_model = " ".join(args).strip()
    try:
        ctx.cfg.model = new_model
    except ConfigError as e:
        con.fail(str(e))
        return
    con.ok(f"Active model set to [bold cyan]{escape(new_model)}[/bold cyan]")


def cmd_endpoint(ctx: ReplContext, args: list[str]) -> None:
    if not args:
        con.warn("Usage: endpoint <http://host:port/v1>")
        return
    try:
        ctx.cfg.base_url = args[0]
    except ConfigError as e:
        con.fail(str(e))
        return
    con.ok(f"Endpoint updated to [bold cyan]{escape(ctx.cfg.base_url)}[/bold cyan]")
    con.info("Re-querying model list for new endpoint...")
    ctx.client.select_model(ctx.cfg)


def cmd_key(ctx: ReplContext, args: list[str]) -> None:
    if not args:
        con.warn("Usage: key <token|none>")
        return
    ctx.cfg.api_key = args[0]
    con.ok("API key updated." if ctx.cfg.api_key else "API key cleared.")


def _set_setting(ctx: ReplContext, args: list[str], attr: str, label: str, usage: str) -> bool:
    """Shared handler for simple Config properties validated by their setters. Returns True on change."""
    if not args:
        con.warn(f"Current {label} is {getattr(ctx.cfg, attr)}. Usage: {usage}")
        return False
    try:
        setattr(ctx.cfg, attr, args[0])
    except ConfigError as e:
        con.fail(str(e))
        return False
    con.ok(f"{label[0].upper()}{label[1:]} set to [bold green]{getattr(ctx.cfg, attr)}[/bold green]")
    return True


def cmd_batch(ctx: ReplContext, args: list[str]) -> None:
    if _set_setting(ctx, args, "batch_size", "batch size", "batch <number>"):
        ctx.pipeline.wake_workers()
        con.dim("Applies to the next batch a worker sends; batches already in flight are unchanged.")


def cmd_temp(ctx: ReplContext, args: list[str]) -> None:
    _set_setting(ctx, args, "temperature", "temperature", "temp <0.0-2.0>")


def cmd_maxtokens(ctx: ReplContext, args: list[str]) -> None:
    _set_setting(ctx, args, "max_tokens", "max tokens", "maxtokens <number|none>")


def cmd_jsonmode(ctx: ReplContext, args: list[str]) -> None:
    _set_setting(ctx, args, "json_mode", "JSON mode", "jsonmode <auto|on|off>")


def cmd_concurrency(ctx: ReplContext, args: list[str]) -> None:
    if not args:
        con.warn(f"Current concurrency is {ctx.cfg.concurrency}. Usage: concurrency <number>")
        return
    try:
        num = int(args[0])
    except ValueError:
        con.fail("Concurrency must be an integer.")
        return
    try:
        ctx.pipeline.set_concurrency(num)
    except ConfigError as e:
        con.fail(str(e))
        return
    con.ok(f"Concurrency adjusted to [bold green]{num}[/bold green] workers.")


def _switch_book(ctx: ReplContext, bpath: str, bname: str) -> None:
    with ctx.pipeline.lock:
        if not ctx.pipeline.can_switch_book():
            con.warn('Finish pending translations, manual sessions and reviews before switching books. This prevents cross-book writes.')
            return
        ctx.cfg.set_book(bpath, bname)
    ctx.pipeline.on_book_changed()
    con.ok(f"Switched target novel to [bold green]{escape(bname)}[/bold green]")
    pending = ctx.pipeline.queue_counts()["pending"]
    if pending:
        con.warn(f"{pending} page(s) scraped for the previous book are still pending and will be translated into this book.")
    reopen_url = ask_reopen(bpath)
    if reopen_url:
        open_url(reopen_url)


def _book_new(ctx: ReplContext, args: list[str]) -> None:
    name = " ".join(args).strip()
    if not name:
        con.warn("Usage: book new <name>")
        return
    try:
        bpath, bname = create_book(ctx.cfg.library_dir, name)
    except ValueError as e:
        con.warn(escape(str(e)))
        return
    except OSError as e:
        con.fail(f"Could not create '{escape(name)}': {escape(str(e))}")
        return
    con.ok(f"Created new book [bold green]{escape(bname)}[/bold green]")
    _switch_book(ctx, bpath, bname)


def cmd_book(ctx: ReplContext, args: list[str]) -> None:
    """book -> picker; book new <name> -> create; book rules -> manage rules."""
    if args and args[0].lower() == "rules":
        cmd_rules(ctx, args[1:])
        return
    if args and args[0].lower() == "new":
        _book_new(ctx, args[1:])
        return
    res = select_book(ctx.cfg.library_dir)
    if not res:
        con.info("Book unchanged.")
        return
    _switch_book(ctx, *res)


def _print_page_list(entries) -> None:
    for i, entry in enumerate(entries, start=1):
        con.console.print(
            f"  {i:>4}. [bold cyan]{escape(entry.label)}[/bold cyan] "
            f"[dim]({escape(entry.key)}, {len(entry.content):,} characters)[/dim]"
        )


def cmd_pending(ctx: ReplContext, args: list[str]) -> None:
    view = ctx.pipeline.pending_view()
    pending = view["pending"]
    limit = view["backlog_limit"]
    cap = f"scraper waits at {limit}" if limit else "no cap while a goal is set"
    drain = " · [yellow]drain mode[/yellow]" if view["drain"] else ""
    con.info(f"{len(pending)} page(s) pending (batch size {view['batch_size']}, {cap}){drain}")
    if pending:
        con.console.print(f"  Pending: [bold cyan]{escape(describe_entries(pending))}[/bold cyan]")
        if args and args[0].lower() == "all":
            _print_page_list(pending)
    for bid, entries in view["in_flight"]:
        con.console.print(f"  In flight #{bid}: {escape(describe_entries(entries))} ({len(entries)} pages)")
    if view["manual"]:
        con.console.print(f"  Manual session: {escape(describe_entries(view['manual']))} ({len(view['manual'])} pages)")


def _problem_sort_key(item) -> tuple:
    key, info = item
    chapter = info.get("chapter")
    return (0, chapter, "") if isinstance(chapter, int) else (1, 0, key)


def _batch_text(batch) -> str:
    if isinstance(batch, int):
        return f"#{batch}"
    return str(batch) if batch else "?"


def _when_text(stamp) -> str:
    if not isinstance(stamp, (int, float)):
        return "?"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))


def _problem_rows(missing: dict, failed: dict, incomplete: dict | None = None) -> list[tuple]:
    rows = []
    groups = (("Missing", missing, "yellow"), ("Failed", failed, "red"), ("Incomplete", incomplete or {}, "magenta"))
    for status, records, style in groups:
        for key, info in sorted(records.items(), key=_problem_sort_key):
            rows.append((
                f"[{style}]{status}[/{style}]",
                escape(str(info.get("label") or key)),
                _batch_text(info.get("batch")),
                escape(str(info.get("reason") or "")),
                _when_text(info.get("time")),
            ))
    return rows


def _chapter_numbers(records: dict) -> list[int]:
    return [info["chapter"] for info in records.values() if isinstance(info.get("chapter"), int)]


def cmd_missing(ctx: ReplContext, args: list[str]) -> None:
    missing, failed = ctx.pipeline.problems()
    incomplete = ctx.pipeline.incomplete()
    if not missing and not failed and not incomplete:
        con.ok("No missing, failed or incomplete chapters.")
        return
    rows = _problem_rows(missing, failed, incomplete)
    table = Table(title="Missing, Failed & Incomplete Chapters", border_style="red")
    for column in ("Status", "Chapter", "Batch", "Reason", "Recorded"):
        table.add_column(column)
    for row in rows[:MAX_PROBLEM_ROWS]:
        table.add_row(*row)
    con.console.print(table)
    if len(rows) > MAX_PROBLEM_ROWS:
        con.dim(f"Showing {MAX_PROBLEM_ROWS} of {len(rows)} rows.")
    for name, records in (("Missing", missing), ("Failed", failed), ("Incomplete", incomplete)):
        if records:
            span = format_chapter_ranges(_chapter_numbers(records)) or "unnumbered pages only"
            con.info(f"{name} ({len(records)}): {escape(span)}")
    con.info(
        "Nothing is re-queued automatically. Use [bold cyan]retry missing[/bold cyan], "
        "[bold cyan]retry failed[/bold cyan], [bold cyan]retry incomplete[/bold cyan] "
        "or e.g. [bold cyan]retry 112-115[/bold cyan]."
    )


def cmd_flush(ctx: ReplContext, args: list[str]) -> None:
    con.ok(ctx.pipeline.flush())


def cmd_auto(ctx: ReplContext, args: list[str]) -> None:
    if not args or args[0].lower() not in ("on", "off"):
        con.warn("Usage: auto <on|off>")
        return
    enabled = args[0].lower() == "on"
    ctx.pipeline.set_auto_dispatch(enabled)
    if enabled:
        con.ok("Auto-dispatch enabled. Batches will be sent to the LLM automatically.")
    else:
        con.warn("Auto-dispatch paused. Pages keep collecting in the pending pool for manual or flush.")


def cmd_manual(ctx: ReplContext, args: list[str]) -> None:
    prompt, msg = ctx.pipeline.manual_begin()
    con.ok(msg)
    if prompt and not HAS_CLIPBOARD:
        con.rule("Manual Prompt")
        con.console.print(prompt, markup=False)


def cmd_paste(ctx: ReplContext, args: list[str]) -> None:
    if not HAS_CLIPBOARD:
        con.fail("pyperclip not available. Please install it to use paste from clipboard.")
        return
    try:
        clip_text = pyperclip.paste()
    except Exception as e:  # pyperclip raises platform-specific exception types
        con.fail(f"Could not read clipboard: {escape(str(e))}")
        return
    con.ok(ctx.pipeline.manual_paste(clip_text))


def cmd_cancel(ctx: ReplContext, args: list[str]) -> None:
    for msg in ctx.pipeline.cancel():
        con.warn(msg)


def _accept_chapter(args: list[str]) -> tuple[bool, int | None]:
    """(True, chapter or None) for 'accept [n]' arguments; (False, None) when unreadable."""
    if not args:
        return True, None
    match = _ACCEPT_CHAPTER_RE.match(" ".join(args).strip())
    if not match or int(match.group(1)) <= 0:
        return False, None
    return True, int(match.group(1))


def _accept_once(ctx: ReplContext, args: list[str]) -> None:
    force = bool(args) and args[0].lower() == "force"
    ok, chapter = _accept_chapter(args[1:] if force else args)
    if not ok:
        con.warn(escape(ACCEPT_USAGE))
        return
    if not HAS_CLIPBOARD:
        con.fail("pyperclip not available. Install it to accept chapters from the clipboard.")
        return
    try:
        text = pyperclip.paste()
    except Exception as e:  # pyperclip raises platform-specific exception types
        con.fail(f"Could not read clipboard: {escape(str(e))}")
        return
    print_report(ctx.pipeline.accept_text(text, chapter=chapter, force=force))


def _accept_watch(ctx: ReplContext, mode: str) -> None:
    if mode == "status":
        state = "on" if ctx.pipeline.clipboard_watch_active() else "off"
        con.info(f"Clipboard watch is {state}.")
        return
    if mode == "on":
        ok, msg = ctx.pipeline.start_clipboard_watch(print_report)
        (con.ok if ok else con.warn)(msg)
        return
    if ctx.pipeline.stop_clipboard_watch():
        con.ok("Clipboard watch off.")
    else:
        con.info("Clipboard watch was not running.")


def cmd_accept(ctx: ReplContext, args: list[str]) -> None:
    """accept [force] [n] -> queue the clipboard as a raw page; accept on|off|status -> clipboard watch."""
    mode = args[0].lower() if args else ""
    if mode in ("on", "off", "status"):
        _accept_watch(ctx, mode)
        return
    _accept_once(ctx, args)


def cmd_retry(ctx: ReplContext, args: list[str]) -> None:
    """retry -> all failed chapters; retry <chapters|ranges|missing|failed|all> -> those, sent now."""
    if args:
        print_report(ctx.pipeline.requeue(args, drain=True))
        return
    print_report(ctx.pipeline.retry_failed())


def cmd_recover(ctx: ReplContext, args: list[str]) -> None:
    """recover -> list spools; recover #8 -> batch 8; recover 112-115 -> chapters (no forced send)."""
    if not args:
        print_spooled(ctx)
        return
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    batch_ref = _BATCH_REF_RE.match(" ".join(args).strip())
    if batch_ref:
        ok, msg = ctx.pipeline.recover_spooled(int(batch_ref.group(1)))
        (con.ok if ok else con.warn)(msg)
        return
    print_report(ctx.pipeline.requeue(args, drain=False, verb="Recovered"))


def _term_table(rows: list[dict], title: str) -> Table:
    table = Table(title=title, border_style="magenta")
    for column in ("Chinese", "English", "Type", "Aliases", "Refers To", "Same As", "Source", "First Ch."):
        table.add_column(column)
    for row in rows[:MAX_TERM_ROWS]:
        first = row.get("firstChapter")
        table.add_row(
            escape(row["chinese"]),
            f"[bold green]{escape(row['english'])}[/bold green]",
            escape(row["type"]),
            escape(", ".join(row["aliases"])),
            escape(row["refersTo"]),
            escape(", ".join(row.get("sameAs", []))),
            escape(row["source"]),
            str(first) if first else "",
        )
    return table


def cmd_terms(ctx: ReplContext, args: list[str]) -> None:
    """terms [search] -> glossary table, optionally filtered."""
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    if args and args[0].lower() == "audit":
        _terms_audit(ctx, args[1:])
        return
    if args and args[0].lower() == "lint":
        _terms_lint(ctx, args[1:])
        return
    if args and args[0].lower() == "rename":
        _terms_rename(ctx, args[1:])
        return
    query = " ".join(args).strip()
    rows, err = glossary.search_terms(ctx.cfg.book_dir, query)
    if err:
        con.fail(escape(err))
        return
    if not rows:
        if query:
            con.info(f"No glossary terms match '{escape(query)}'.")
        else:
            con.info("The glossary is empty. Terms are added as the model meets them, or with 'term add'.")
        return
    suffix = f" matching '{query}'" if query else ""
    con.console.print(_term_table(rows, escape(f"Glossary: {len(rows)} term(s){suffix}")))
    if len(rows) > MAX_TERM_ROWS:
        con.dim(f"Showing {MAX_TERM_ROWS} of {len(rows)} terms. Narrow it down with 'terms <search>'.")


CHARACTER_USAGE = (
    "Usage: character <name> [--at chapter] · character history <name> · "
    "character relationships <name> · character scan <chapters> · "
    "character register <chinese> = <english>"
)


def _character_index(book_dir: str) -> dict:
    mapping = characters.name_map(book_dir)
    index = {chinese: [english, None, None, 0] for chinese, english in mapping.items()}
    for chinese, first, latest, count in knowledge.summaries(book_dir):
        index[chinese] = [mapping.get(chinese, ""), first, latest, count]
    for chinese in character_names.labels(book_dir):
        index.setdefault(chinese, [mapping.get(chinese, ""), None, None, 0])
    return index


def cmd_characters(ctx: ReplContext, args: list[str]) -> None:
    """List established characters and observed named entities."""
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    query = " ".join(args).casefold().strip()
    index = _character_index(ctx.cfg.book_dir)
    rows = []
    suggestions = character_names.labels(ctx.cfg.book_dir)
    for chinese, (english, first, latest, count) in sorted(index.items()):
        display_name = english or suggestions.get(chinese, "Not registered")
        if query and query not in chinese.casefold() and query not in display_name.casefold():
            continue
        rows.append((chinese, display_name, first or "—", latest or "—", count))
    if not rows:
        con.info("No matching characters. Translate more chapters or use 'character scan <chapters>'.")
        return
    _print_table("Characters", ("Chinese", "English", "First evidence", "Latest evidence", "Observations"), rows)


def _character_names(book_dir: str, query: str) -> tuple[list[str], str]:
    """Resolve Chinese, registered, recovered and proposed English character names."""
    query = query.strip()
    if not query:
        return [], ""
    index = _character_index(book_dir)
    folded = query.casefold()
    proposals = {}
    for candidate in character_names.candidates(book_dir):
        chinese = candidate["chinese"]
        if chinese in index and not index[chinese][0]:
            proposals.setdefault(chinese, set()).add(candidate["english"])

    # An exact original Chinese name has highest priority, followed by an
    # existing locked English name and then an unregistered English candidate.
    exact = [name for name in index if name.casefold() == folded]
    if not exact:
        exact = [name for name, row in index.items()
                 if row[0] and row[0].casefold() == folded]
    if not exact:
        exact = [name for name, variants in proposals.items()
                 if any(variant.casefold() == folded for variant in variants)]

    if not exact:
        exact = [name for name, row in index.items()
                 if folded in name.casefold()
                 or (row[0] and folded in row[0].casefold())
                 or any(folded in variant.casefold() for variant in proposals.get(name, ()))]

    if not exact:
        return [], ""

    english_names = {index[name][0] for name in exact if index[name][0]}
    all_registered = all(bool(index[name][0]) for name in exact)
    if len(exact) > 1 and (not all_registered or len(english_names) != 1):
        con.warn("Ambiguous character name. Use the exact Chinese name.")
        rows = [(name, index[name][0] or " / ".join(sorted(proposals.get(name, ())))) for name in sorted(exact)]
        _print_table("Matching characters", ("Chinese", "English"), rows)
        return [], ""

    english = next(iter(english_names), "")
    if english:
        exact.extend(name for name, row in index.items() if row[0] == english)
        return sorted(set(exact)), english

    # A candidate is useful for lookup but does not become a permanent name lock.
    chinese = exact[0]
    variants = proposals.get(chinese, set())
    matched = next((variant for variant in sorted(variants) if variant.casefold() == folded), "")
    if matched:
        return [chinese], matched
    label = character_names.labels(book_dir).get(chinese, query)
    return [chinese], label


def _character_query(args: list[str]) -> tuple[str, int | None]:
    if "--at" not in args:
        return " ".join(args).strip(), None
    index = args.index("--at")
    if index == 0 or index != len(args) - 2:
        raise ValueError("Use --at followed by one positive chapter number.")
    value = args[-1]
    if not value.isascii() or not value.isdecimal() or len(value) > 9 or int(value) <= 0:
        raise ValueError("Use --at followed by one positive chapter number.")
    return " ".join(args[:index]).strip(), int(value)


def _character_profile(book_dir: str, args: list[str], mode: str) -> None:
    query, at = _character_query(args)
    if not query:
        con.warn(CHARACTER_USAGE)
        return
    names, english = _character_names(book_dir, query)
    if not names:
        con.info("No matching character knowledge found.")
        return
    # A historical view of one named character must not automatically expose later alias links.
    if at is not None and query in names:
        names = [query]
    kind = "relationship" if mode == "relationships" else None
    observations = knowledge.history(book_dir, names, at=at, kind=kind)
    con.rule(escape(english))
    if at is not None:
        con.dim(f"Observations through Chapter {at}. Existing English name mappings are not historically versioned.")
    else:
        con.info(f"Known Chinese spellings: {escape(' / '.join(names))}")
    if not observations:
        con.info("No source-supported observations found for this selection.")
        return
    if mode == "profile":
        unique = {}
        for observation in reversed(observations):
            key = (observation.chinese, observation.kind, observation.subject, observation.value.casefold())
            unique.setdefault(key, observation)
        observations = sorted(unique.values(), key=lambda observation: (-observation.chapter, observation.kind))[:25]
    rows = [(o.chapter, o.chinese, o.kind, o.subject or "—", o.value, _short(o.evidence, 300)) for o in observations]
    _print_table("Character evidence", ("Chapter", "Name", "Kind", "Subject", "Observation", "Chinese evidence"), rows)
    con.dim("Observations are model interpretations backed by matching source quotations, not independently verified facts.")


def _print_character_scan_result(item: knowledge_scan.ChapterResult) -> None:
    if item.error:
        con.warn(f"Chapter {item.chapter}: scan failed ({escape(item.error)})")
        return
    result = item.result
    if result is None:
        con.warn(f"Chapter {item.chapter}: no scan result received.")
        return
    con.info(f"Chapter {item.chapter}: {result.added} added, {result.rejected} rejected, {result.duplicates} duplicate(s).")
    if item.names_added:
        con.dim(f"  Recorded {item.names_added} English name candidate(s).")
    if item.name_warning:
        con.warn(f"  Name recovery: {escape(item.name_warning)}")
    for reason, count in result.reasons:
        con.dim(f"  Rejected {count}: {escape(reason)}")


def _character_scan(ctx: ReplContext, args: list[str]) -> None:
    selection = parse_selection(args)
    if selection.errors or not selection.chapters:
        for error in selection.errors or ["Usage: character scan <chapters>, e.g. character scan 1-10"]:
            con.warn(escape(error))
        return
    chapters = sorted(set(selection.chapters))
    if len(chapters) > knowledge.MAX_SCAN_CHAPTERS:
        con.warn(f"Scan at most {knowledge.MAX_SCAN_CHAPTERS} chapters per command.")
        return
    if ctx.cfg.dry_run or not ctx.cfg.model:
        con.warn("Select a model and disable dry-run mode before scanning character knowledge.")
        return
    if not ctx.pipeline.can_switch_book():
        con.warn("Finish pending translations, manual sessions and reviews before running a historical scan.")
        return
    pages, warnings = storage.find_chapter_pages(ctx.cfg.book_dir, chapters)
    for warning in warnings[:MAX_AUDIT_WARNINGS]:
        con.warn(escape(warning))
    missing = [chapter for chapter in chapters if chapter not in pages]
    if missing:
        con.warn(f"No saved Chinese source: {escape(format_chapter_ranges(missing))}")
    if not pages:
        return
    raw_pages = {chapter: raw for chapter, (raw, _source) in pages.items()}
    english_context = character_names.prepare_context(ctx.cfg.book_dir, raw_pages)
    con.dim(f"Found existing aligned English references for {len(english_context)} chapter(s).")
    batches, skipped = knowledge_scan.pack_batches(raw_pages, ctx.cfg.batch_size, english_context)
    for item in skipped:
        _print_character_scan_result(item)
    if not batches:
        con.warn("No usable chapters to scan.")
        return
    workers = knowledge_scan.worker_count(ctx.cfg.concurrency, len(batches))
    total = sum(len(batch) for batch in batches)
    con.info(f"Scanning {total} chapter(s) in {len(batches)} batch(es) · {workers} parallel worker(s) · batch limit {min(ctx.cfg.batch_size, knowledge_scan.MAX_BATCH_CHAPTERS)}.")
    con.dim(f"Initial API calls: {len(batches)}. Only unsuccessful responses may require additional calls. Existing translations will not be modified.")
    try:
        results = knowledge_scan.run(
            ctx.client, ctx.cfg, ctx.cfg.book_dir, batches,
            on_event=lambda message: con.info(escape(message)),
            on_result=_print_character_scan_result,
            on_usage=ctx.pipeline._record_usage,
            english_context=english_context,
        )
    except KeyboardInterrupt:
        con.warn("Character scan interrupted. Outstanding requests were cancelled; previously committed observations have been retained.")
        return
    completed = [item.result for item in results if item.result is not None and not item.error]
    failed = [item.chapter for item in results if item.error or item.result is None]
    failed.extend(item.chapter for item in skipped)
    added = sum(result.added for result in completed)
    rejected = sum(result.rejected for result in completed)
    duplicates = sum(result.duplicates for result in completed)
    con.ok(f"Character scan finished: {len(completed)} chapter(s), {added} new observations, {duplicates} duplicate(s), {rejected} rejected.")
    reason_counts = {}
    for result in completed:
        for reason, count in result.reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + count
    if reason_counts:
        rows = sorted(reason_counts.items(), key=lambda item: (-item[1], item[0]))
        _print_table("Character observation rejection summary", ("Reason", "Count"), rows)
    try:
        registered, warnings = character_names.register_recovered(ctx.cfg.book_dir)
        if registered:
            con.ok(f"Registered {registered} English character name(s) recovered from existing translations.")
        for warning in warnings:
            con.warn(f"Character name recovery: {escape(warning)}")
        mapping = characters.name_map(ctx.cfg.book_dir)
        unresolved = {chinese: label for chinese, label in character_names.labels(ctx.cfg.book_dir).items() if chinese not in mapping}
        if unresolved:
            con.info(f"{len(unresolved)} character name(s) still require confirmation. Use 'characters' to view proposals and 'character register <chinese> = <english>' to approve a name.")
    except (OSError, ValueError) as error:
        con.warn(f"Character name registration failed: {escape(str(error))}")
    if failed:
        con.warn(f"Unsuccessful chapters: {escape(format_chapter_ranges(sorted(set(failed))))}. Run character scan again for these chapters to retry them.")


def cmd_character(ctx: ReplContext, args: list[str]) -> None:
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    if not args:
        cmd_characters(ctx, [])
        return
    sub = args[0].lower()
    if sub == "scan":
        _character_scan(ctx, args[1:])
    elif sub == "register":
        assignment = " ".join(args[1:])
        chinese, separator, english = assignment.partition("=")
        if not separator or not chinese.strip() or not english.strip():
            con.warn("Usage: character register <chinese> = <english>")
            return
        with ctx.pipeline.lock:
            if not ctx.pipeline.can_switch_book():
                con.warn("Finish pending translations and reviews before confirming a character name.")
                return
            ok, message = character_names.register_confirmed(ctx.cfg.book_dir, chinese, english)
        (con.ok if ok else con.warn)(escape(message))
    elif sub in ("history", "relationships"):
        _character_profile(ctx.cfg.book_dir, args[1:], sub)
    else:
        _character_profile(ctx.cfg.book_dir, args, "profile")


def _print_occurrence(occ) -> None:
    if getattr(occ, "aligned", False):
        anchors = "exact aligned paragraph"
    else:
        anchors = ", ".join(occ.anchors) if occ.anchors else "no anchors, position estimate only"
    body = f"[dim]ZH:[/dim] {escape(occ.zh)}\n\n[dim]EN:[/dim] {escape(occ.en)}"
    con.panel(body, title=escape(f"Chapter {occ.chapter} · {anchors}"), style="magenta")


def _terms_audit(ctx: ReplContext, args: list[str]) -> None:
    """terms audit <chinese> -> every translated chapter containing the term, with excerpts."""
    key = glossary.usable_key(" ".join(args))
    if not key:
        con.warn("Usage: terms audit <chinese> (2–40 characters)")
        return
    book_dir = ctx.cfg.book_dir
    try:
        usage, warnings = termlookup.audit_term(ctx.pipeline.corpus, book_dir, key)
    except (OSError, ValueError) as e:
        con.fail(f"Could not search the raw pages: {escape(str(e))}")
        return
    for warning in warnings[:MAX_AUDIT_WARNINGS]:
        con.dim(escape(warning))
    locked = glossary.spelling_map(glossary.load_terms(book_dir)).get(key)
    if locked:
        con.info(f"{escape(key)} is locked as [bold green]{escape(locked)}[/bold green].")
    if usage is None:
        con.info(f"{escape(key)} was not found in any translated chapter with a stored raw page in _raw/chapters/.")
        return
    chapters = escape(format_chapter_ranges(list(usage.chapters)))
    con.info(f"{escape(key)} appears in {len(usage.chapters)} translated chapter(s): {chapters}")
    for occ in usage.occurrences:
        _print_occurrence(occ)


def _print_table(title: str, columns, rows: list) -> None:
    table = Table(title=escape(title), border_style="magenta")
    for column in columns:
        table.add_column(column)
    for row in rows[:MAX_TERM_ROWS]:
        table.add_row(*(escape(str(cell)) for cell in row))
    con.console.print(table)
    if len(rows) > MAX_TERM_ROWS:
        con.dim(f"Showing {MAX_TERM_ROWS} of {len(rows)} rows.")


def _group_text(part: str, keys) -> str:
    items = list(keys)
    listed = ", ".join(items[:6]) + (", …" if len(items) > 6 else "")
    return f"{part}: {listed}" if part else listed


def _print_lint_glossary(report) -> None:
    if report.containment:
        rows = [(p["chinese"], p["english"], p["part"], p["partEnglish"]) for p in report.containment]
        _print_table("Names inside terms without their English", ("Term", "English", "Contains", "Expected in English"), rows)
    if report.same_english:
        rows = [(english, ", ".join(keys)) for english, keys in report.same_english]
        _print_table("Different terms with the same English", ("English", "Terms"), rows)
    if report.broken_links:
        _print_table("Same-entity links to removed terms", ("Term", "Links to"), list(report.broken_links))


def _print_lint_collisions(report) -> None:
    if report.splits:
        rows = [(s.word, _group_text(s.first_part, s.first_terms), _group_text(s.second_part, s.second_terms))
                for s in report.splits]
        _print_table("One English word, unrelated Chinese", ("Word", "Group A", "Group B"), rows)
    if report.corpus:
        rows = [(c.english, c.key, f"{c.unexplained}/{c.total}", c.likely or "?", format_chapter_ranges(list(c.chapters)))
                for c in report.corpus]
        columns = ("English", "Term", "Unexplained", "Likely Chinese", "Sample chapters")
        _print_table("English used where its Chinese is absent", columns, rows)


def _terms_lint(ctx: ReplContext, args: list[str]) -> None:
    """terms lint [N] -> every glossary problem in the book; nothing is changed."""
    recent = termlint.DEFAULT_RECENT_CHAPTERS
    if args:
        if not args[0].isdigit() or int(args[0]) <= 0:
            con.warn("Usage: terms lint [N] (N = recent aligned chapters to scan, default 300)")
            return
        recent = min(int(args[0]), termlint.MAX_RECENT_CHAPTERS)
    try:
        report = termlint.lint(ctx.cfg.book_dir, recent)
    except (OSError, ValueError) as e:
        con.fail(f"Lint failed: {escape(str(e))}")
        return
    for warning in report.warnings[:MAX_AUDIT_WARNINGS]:
        con.warn(escape(warning))
    scanned = f"{report.chapters_scanned} aligned chapter(s) scanned"
    if report.empty:
        con.ok(f"No glossary problems found ({scanned}).")
        return
    _print_lint_glossary(report)
    _print_lint_collisions(report)
    con.dim(f"{scanned}. Lint only reports; nothing was changed.")


def _short(text, limit: int = PREVIEW_CHARS) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


def _print_rename_plan(plan) -> None:
    con.info(
        f"{escape(plan.key)} “{escape(plan.old)}” → “{escape(plan.new)}”: "
        f"{len(plan.changes)} paragraph(s) in {len(plan.chapters)} chapter(s)."
    )
    for change in plan.changes[:RENAME_PREVIEW]:
        body = f"[dim]Before:[/dim] {escape(_short(change.before))}\n\n[dim]After:[/dim] {escape(_short(change.after))}"
        con.panel(body, title=escape(f"Chapter {change.chapter} ⟦{change.marker}⟧"), style="magenta")
    if len(plan.changes) > RENAME_PREVIEW:
        con.dim(f"… and {len(plan.changes) - RENAME_PREVIEW} more paragraph(s).")
    if plan.untouched:
        chapters = format_chapter_ranges([c for c, _m in plan.untouched])
        con.warn(f"{len(plan.untouched)} paragraph(s) contain the Chinese but not “{escape(plan.old)}”; left alone: {escape(chapters)}")
    if plan.unaligned:
        con.warn(f"Not changed, no alignment file: {escape(format_chapter_ranges(plan.unaligned))}")
    for warning in plan.warnings[:MAX_AUDIT_WARNINGS]:
        con.dim(escape(warning))


def _print_rename_result(result) -> None:
    if result.changed_chapters:
        chapters = format_chapter_ranges(result.changed_chapters)
        con.ok(f"Changed {result.changed_paragraphs} paragraph(s) in {escape(chapters)}. Originals copied to {escape(result.backup_dir)}.")
    else:
        con.info("No chapter files were changed.")
    for reason in result.skipped[:MAX_AUDIT_WARNINGS]:
        con.warn(escape(reason))
    if len(result.skipped) > MAX_AUDIT_WARNINGS:
        con.dim(f"… and {len(result.skipped) - MAX_AUDIT_WARNINGS} more skipped paragraph(s).")
    (con.ok if result.glossary_ok else con.warn)(escape(result.glossary_message))


def _terms_rename(ctx: ReplContext, args: list[str]) -> None:
    """terms rename <chinese> = <english> [--apply] -> preview, or write, a new rendering in past chapters."""
    apply = bool(args) and args[-1].lower() == "--apply"
    pair = _split_assignment(args[:-1] if apply else args)
    if pair is None:
        con.warn(escape(RENAME_USAGE))
        return
    plan, err = termrename.plan_rename(ctx.cfg.book_dir, pair[0], pair[1])
    if err:
        con.warn(escape(err))
        return
    _print_rename_plan(plan)
    if not apply:
        con.info("Nothing was changed. Run the same command with --apply to write it.")
        return
    try:
        result = termrename.apply_rename(ctx.cfg.book_dir, plan)
    except (OSError, ValueError, TypeError) as e:
        con.fail(f"Rename failed: {escape(str(e))}")
        return
    _print_rename_result(result)


def cmd_coordination(ctx: ReplContext, args: list[str]) -> None:
    mode = args[0].lower() if args else 'status'
    if mode not in ('on', 'off', 'status', 'list'):
        con.warn('Usage: coordination <on|off|status|list>')
        return
    if mode in ('on', 'off'):
        with ctx.pipeline.lock:
            if ctx.pipeline.queue_counts()['in_flight_batches']:
                con.warn('Let active batches finish before changing coordination mode.')
                return
            ctx.cfg.coordination = mode == 'on'
        con.ok(f'Coordination {mode}.')
    if not ctx.cfg.coordination:
        con.info('Coordination disabled.')
        return
    if not ctx.pipeline.coordination_enabled():
        con.info('Coordination on standby. It activates with concurrency above 1 and lookup on, outside dry runs.')
        return
    rows = ctx.pipeline.coordination_view()
    counts = ctx.pipeline.queue_counts()
    con.info(f"Coordination active · {len(rows)} registered batch(es) · {counts.get('waiting_commit', 0)}/{counts.get('reply_buffer_limit', 0)} buffered replies")
    for batch, published, choices in rows:
        provisional = [item for item in choices if item.batch]
        state = 'published' if published else 'scouting'
        con.dim(f'Batch #{batch}: {state} · {len(provisional)} provisional decisions')
        if mode == 'list':
            for item in provisional:
                con.dim(escape(f'  {item.chinese} → {item.english} ({item.kind}, batch #{item.batch})'))


def cmd_lookup(ctx: ReplContext, args: list[str]) -> None:
    """lookup on|off -> toggle the term-scout call and prior-usage lookup before each batch."""
    if not args or args[0].lower() not in ("on", "off"):
        state = "on" if ctx.cfg.term_lookup else "off"
        con.warn(f"Prior-usage term lookup is currently {state}. Usage: lookup <on|off>")
        return
    ctx.cfg.term_lookup = args[0].lower() == "on"
    if ctx.cfg.term_lookup:
        con.ok("Term lookup on: each batch first asks the model for glossary candidates and shows it how earlier chapters rendered them.")
    else:
        con.ok("Term lookup off: batches go out as a single translation call.")


def _source_row(record: dict, fixes: bool) -> tuple:
    after = record.get("afterId")
    where = f"⟦{after}⟧" if isinstance(after, int) and not isinstance(after, bool) else ""
    if fixes:
        detail = f"{record.get('zh', '')} → {record.get('correction', '')}"
    else:
        detail = f"{record.get('zh', '')}: {record.get('issue', '')}"
    return (
        str(record.get("chapter")), where, escape(detail), escape(str(record.get("status") or "")),
        escape(str(record.get("reason") or "")), _when_text(record.get("time")),
    )


def _print_source_log(book_dir: str, title: str, filename: str, wanted, fixes: bool) -> None:
    records, err = qalog.read_records(book_dir, filename)
    if err:
        con.warn(escape(err))
    rows = []
    for record in reversed(records):
        if wanted is None or record.get("chapter") in wanted:
            rows.append(_source_row(record, fixes))
        if len(rows) >= MAX_PROBLEM_ROWS:
            break
    if not rows:
        scope = " for those chapters" if wanted is not None else ""
        con.info(f"{title}: nothing recorded{scope}.")
        return
    table = Table(title=f"{title} (newest first)", border_style="magenta")
    for column in ("Chapter", "Para.", "Text", "Status", "Reason", "Recorded"):
        table.add_column(column)
    for row in rows:
        table.add_row(*row)
    con.console.print(table)


def cmd_qa(ctx: ReplContext, args: list[str]) -> None:
    """qa source [chapters] -> typos the model fixed and author mistakes it kept, from _qa/*.jsonl."""
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    if not args or args[0].lower() != "source":
        con.warn(escape(QA_USAGE))
        return
    wanted = None
    if len(args) > 1:
        selection = parse_selection(args[1:])
        if selection.errors or not selection.chapters:
            for error in selection.errors or ["Name chapters, e.g. 120-140."]:
                con.fail(escape(error))
            return
        wanted = set(selection.chapters)
    _print_source_log(ctx.cfg.book_dir, "Source fixes", qalog.SOURCE_FIXES_FILENAME, wanted, True)
    _print_source_log(ctx.cfg.book_dir, "Kept as written", qalog.CONTINUITY_FILENAME, wanted, False)


STYLE_USAGE = "Usage: style · style init · style check <chapters>"


def _style_show(book_dir: str) -> None:
    guide = style.load_style(book_dir)
    if guide.exists:
        con.info(f"Style guide: {escape(guide.path)}")
    else:
        con.info(f"No {style.STYLE_FILENAME} yet; the built-in checks are used. Create one with 'style init'.")
    for error in guide.errors[:MAX_AUDIT_WARNINGS]:
        con.warn(escape(error))
    text = guide.prompt_text()
    if text:
        con.panel(escape(text), title="Sent to the translator and the reviewer", style="cyan")
    elif guide.exists:
        con.dim("Nothing in it is sent to the model yet: everything is inside comments.")
    rows = [(p, f"{c:g}", style.STYLE_FILENAME if p in guide.file_caps else "built-in") for p, c in sorted(guide.caps.items())]
    if rows:
        _print_table("Capped phrases (uses per 1,000 words)", ("Phrase", "Cap", "From"), rows)


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _style_check(book_dir: str, args: list[str]) -> None:
    selection = parse_selection(args)
    if selection.errors or not selection.chapters:
        for error in selection.errors or [STYLE_USAGE]:
            con.warn(escape(error))
        return
    try:
        translated = termlookup.translated_index(book_dir)
    except OSError as e:
        con.fail(f"Could not list the book folder: {escape(str(e))}")
        return
    caps = style.load_style(book_dir).caps
    rows, clean, absent = [], 0, []
    for chapter in selection.chapters:
        path = translated.get(chapter)
        if path is None:
            absent.append(chapter)
            continue
        try:
            findings = style.check_text(_read_text(path), caps)
        except (OSError, ValueError) as e:
            con.warn(f"Chapter {chapter}: could not read ({escape(str(e))})")
            continue
        if findings:
            rows.append((chapter, style.describe(findings)))
        else:
            clean += 1
    if rows:
        _print_table("Style findings (report only)", ("Chapter", "Findings"), rows)
    con.info(f"{clean} chapter(s) without findings, {len(rows)} with findings.")
    if absent:
        con.dim(f"No translation: {escape(format_chapter_ranges(absent))}")


def cmd_style(ctx: ReplContext, args: list[str]) -> None:
    """style | style init | style check <chapters>."""
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    sub = args[0].lower() if args else ""
    if not sub:
        _style_show(ctx.cfg.book_dir)
    elif sub == "init":
        ok, msg = style.create_template(ctx.cfg.book_dir)
        (con.ok if ok else con.warn)(escape(msg))
    elif sub == "check":
        _style_check(ctx.cfg.book_dir, args[1:])
    else:
        con.warn(escape(STYLE_USAGE))


MAX_RULE_MENU_ITERATIONS = 1000
RULES_USAGE = "Usage: rules · book rules"


def _rules_input(prompt: str) -> str | None:
    try:
        return con.console.input(escape(prompt)).strip()
    except (KeyboardInterrupt, EOFError):
        return None


def _rules_choose(title: str, options: list[str]) -> int | None:
    try:
        return menu.select_option(title, options)
    except menu.MenuUnavailable:
        con.rule(escape(title))
        for index, option in enumerate(options, start=1):
            con.console.print(f"  {index}. {escape(option)}")
        for _ in range(5):
            answer = _rules_input("Choose a number (Enter to go back): ")
            if not answer:
                return None
            if answer.isascii() and answer.isdecimal() and len(answer) <= 4:
                index = int(answer) - 1
                if 0 <= index < len(options):
                    return index
            con.warn("Invalid selection.")
        return None


def _rules_label(rule: rules.BookRule) -> str:
    state = "Enabled" if rule.enabled else "Disabled"
    preview = " ".join(rule.text.split())
    if len(preview) > 100:
        preview = preview[:99] + "…"
    return f"[{state}] {preview}"


def _rules_edit(items: list, index: int) -> list:
    rule = items[index]
    con.panel(escape(rule.text), title="Book Rule", style="cyan")
    action = _rules_choose("Manage rule", [
        "Edit instruction",
        "Disable rule" if rule.enabled else "Enable rule",
        "Delete rule",
        "Back",
    ])
    if action == 0:
        text = _rules_input("New instruction (Enter to cancel): ")
        return rules.edit_rule(items, index, text) if text else items
    if action == 1:
        return rules.toggle_rule(items, index)
    if action == 2:
        confirm = _rules_choose("Delete this rule?", ["Cancel", "Delete rule"])
        if confirm == 1:
            return rules.delete_rule(items, index)
    return items


def _rules_add(items: list) -> list:
    if len(items) >= rules.MAX_RULES:
        con.warn(f"A book can have at most {rules.MAX_RULES} rules.")
        return items
    con.dim("Write an instruction in natural language. It will be sent with future translation requests.")
    con.dim("Example: Split paragraphs longer than three sentences into smaller paragraphs.")
    text = _rules_input("New rule (Enter to cancel): ")
    return rules.add_rule(items, text) if text else items


def _rules_save(ctx: ReplContext, book_dir: str, before: list, after: list) -> None:
    if before == after:
        return
    with ctx.pipeline.lock:
        if ctx.cfg.book_dir != book_dir:
            con.warn("The selected book changed. Rules were not saved.")
            return
        if not ctx.pipeline.can_switch_book():
            con.warn("Finish pending translations, manual sessions and reviews before changing Book Rules.")
            return
        if rules.load_rules(book_dir) != before:
            con.warn("The rules file changed. Reopen the rule to edit its latest version.")
            return
        rules.save_rules(book_dir, after)
    con.ok("Book Rules saved.")


def cmd_rules(ctx: ReplContext, args: list[str]) -> None:
    """Interactive per-book rule management with a numbered fallback."""
    if args:
        con.warn(RULES_USAGE)
        return
    book_dir = ctx.cfg.book_dir
    if not book_dir:
        con.warn("No book directory selected.")
        return
    for _ in range(MAX_RULE_MENU_ITERATIONS):
        try:
            items = rules.load_rules(book_dir)
        except (ValueError, OSError) as error:
            con.fail(escape(str(error)))
            return
        active = sum(rule.enabled for rule in items)
        options = [_rules_label(rule) for rule in items] + ["＋ Add rule…", "Back"]
        choice = _rules_choose(f"Book Rules · {active}/{len(items)} enabled", options)
        if choice is None or choice == len(items) + 1:
            return
        try:
            updated = _rules_add(items) if choice == len(items) else _rules_edit(items, choice)
            _rules_save(ctx, book_dir, items, updated)
        except (ValueError, OSError) as error:
            con.warn(escape(str(error)))
    con.warn("Book Rules menu closed after reaching its iteration limit.")


REVIEW_USAGE = "Usage: review <chapters> · review all <on|off> · review undo <chapter>"


def cmd_reviewer(ctx: ReplContext, args: list[str]) -> None:
    """reviewer -> picker; reviewer off; reviewer <model id>."""
    if not args:
        ctx.client.select_reviewer_model(ctx.cfg)
        return
    ctx.cfg.reviewer_model = " ".join(args)
    if ctx.cfg.reviewer_model:
        con.ok(f"Reviewer model set to [bold cyan]{escape(ctx.cfg.reviewer_model)}[/bold cyan]")
    else:
        con.ok("Reviewer off: chapters are no longer reviewed.")


def _review_all(ctx: ReplContext, args: list[str]) -> None:
    if not args or args[0].lower() not in ("on", "off"):
        state = "on" if ctx.cfg.review_all else "off"
        con.warn(f"Reviewing every chapter is currently {state}. Usage: review all <on|off>")
        return
    ctx.cfg.review_all = args[0].lower() == "on"
    if ctx.cfg.review_all:
        con.ok("Every chapter of every batch is reviewed.")
    else:
        con.ok("Only chapters the checks flagged are reviewed.")


def _review_undo(ctx: ReplContext, args: list[str]) -> None:
    if len(args) != 1 or not args[0].isdigit() or int(args[0]) <= 0:
        con.warn("Usage: review undo <chapter>")
        return
    ok, msg = ctx.pipeline.undo_review(int(args[0]))
    (con.ok if ok else con.warn)(escape(msg))


def cmd_review(ctx: ReplContext, args: list[str]) -> None:
    """review <chapters> | review all <on|off> | review undo <chapter>."""
    if not args:
        model = ctx.cfg.reviewer_model or "off"
        scope = "every chapter" if ctx.cfg.review_all else "chapters the checks flagged"
        con.info(f"Reviewer: {escape(model)}; after each batch it reviews {scope}.")
        con.dim(escape(REVIEW_USAGE))
        return
    sub = args[0].lower()
    if sub == "undo":
        _review_undo(ctx, args[1:])
        return
    if sub == "all":
        _review_all(ctx, args[1:])
        return
    selection = parse_selection(args)
    if selection.errors or not selection.chapters:
        for error in selection.errors or [REVIEW_USAGE]:
            con.warn(escape(error))
        return
    print_report(ctx.pipeline.review_now(selection.chapters))


def cmd_repair(ctx: ReplContext, args: list[str]) -> None:
    """repair on|off -> toggle asking again for paragraphs a reply left out."""
    if not args or args[0].lower() not in ("on", "off"):
        state = "on" if ctx.cfg.repair else "off"
        con.warn(f"Paragraph repair is currently {state}. Usage: repair <on|off>")
        return
    ctx.cfg.repair = args[0].lower() == "on"
    if ctx.cfg.repair:
        con.ok("Paragraph repair on: missing paragraphs are asked for again (at most 2 rounds) before a chapter is saved.")
    else:
        con.ok("Paragraph repair off: chapters with missing paragraphs are saved and listed as Incomplete.")


def _split_assignment(args: list[str]) -> tuple[str, str] | None:
    """'小丑 = Joker' -> ('小丑', 'Joker'); None when either side is missing."""
    left, sep, right = " ".join(args).partition("=")
    left, right = left.strip(), right.strip()
    if not sep or not left or not right:
        return None
    return left, right


def _term_add(book_dir: str, args: list[str]) -> tuple[bool, str]:
    pair = _split_assignment(args)
    if pair is None:
        return False, TERM_USAGE
    chinese, english = pair
    words = english.split()
    term_type = None
    if len(words) > 1 and words[-1].lower().startswith("type:"):
        term_type, english = words[-1][5:], " ".join(words[:-1])
    return glossary.add_user_term(book_dir, chinese, english, term_type)


def _term_alias(book_dir: str, args: list[str]) -> tuple[bool, str]:
    pair = _split_assignment(args)
    if pair is None:
        return False, TERM_USAGE
    return glossary.add_user_alias(book_dir, pair[0], pair[1])


def _term_remove(book_dir: str, args: list[str]) -> tuple[bool, str]:
    return glossary.remove_term(book_dir, " ".join(args).strip())


def _term_same(book_dir: str, args: list[str]) -> tuple[bool, str]:
    pair = _split_assignment(args)
    if pair is None:
        return False, TERM_USAGE
    return glossary.add_user_link(book_dir, pair[0], pair[1])


def _term_exempt(book_dir: str, args: list[str]) -> tuple[bool, str]:
    off = bool(args) and args[-1].lower() == "off"
    name = " ".join(args[:-1] if off else args).strip()
    return glossary.set_containment_exempt(book_dir, name, not off)


_TERM_SUBCOMMANDS = {
    "same": _term_same,
    "exempt": _term_exempt,
    "add": _term_add, "set": _term_add,
    "alias": _term_alias, "link": _term_alias,
    "rm": _term_remove, "remove": _term_remove, "del": _term_remove, "delete": _term_remove,
}


def cmd_term(ctx: ReplContext, args: list[str]) -> None:
    """term add|alias|rm -> edit the glossary by hand; your entries are never changed by the model."""
    if not ctx.cfg.book_dir:
        con.warn("No book directory selected.")
        return
    handler = _TERM_SUBCOMMANDS.get(args[0].lower()) if args else None
    if handler is None:
        con.warn(escape(TERM_USAGE))
        return
    ok, msg = handler(ctx.cfg.book_dir, args[1:])
    (con.ok if ok else con.warn)(escape(msg))


def cmd_raw(ctx: ReplContext, args: list[str]) -> None:
    if not args or args[0].lower() not in ("on", "off"):
        con.warn(f"Saving raw replies is currently {'on' if ctx.cfg.save_raw else 'off'}. Usage: raw <on|off>")
        return
    ctx.cfg.save_raw = args[0].lower() == "on"
    con.ok(f"Raw response storage set to {'on' if ctx.cfg.save_raw else 'off'}.")


HANDLERS = {
    "help": cmd_help,
    "clear": cmd_clear,
    "status": cmd_status,
    "goal": cmd_goal,
    "progress": cmd_progress,
    "model": cmd_model,
    "endpoint": cmd_endpoint,
    "key": cmd_key,
    "batch": cmd_batch,
    "concurrency": cmd_concurrency,
    "temp": cmd_temp,
    "maxtokens": cmd_maxtokens,
    "jsonmode": cmd_jsonmode,
    "book": cmd_book,
    "pending": cmd_pending,
    "missing": cmd_missing,
    "flush": cmd_flush,
    "auto": cmd_auto,
    "manual": cmd_manual,
    "paste": cmd_paste,
    "accept": cmd_accept,
    "cancel": cmd_cancel,
    "retry": cmd_retry,
    "recover": cmd_recover,
    "raw": cmd_raw,
    "terms": cmd_terms,
    "term": cmd_term,
    "lookup": cmd_lookup,
    "coordination": cmd_coordination,
    "repair": cmd_repair,
    "qa": cmd_qa,
    "reviewer": cmd_reviewer,
    "review": cmd_review,
    "style": cmd_style,
    "rules": cmd_rules,
    "characters": cmd_characters,
    "character": cmd_character,
}
COMMAND_WORDS = tuple(sorted(set(HANDLERS) | {"quit", "retranslate", "buffer", "queue", "glossary", "grab", "clip"}))


def _normalise_command(token: str) -> str:
    """Lower-case, strip an optional leading '/', and resolve aliases."""
    name = token.strip().lstrip("/").lower()
    return ALIASES.get(name, name)


def handle_command(ctx: ReplContext, line: str) -> bool:
    """Execute one console line. Returns False to terminate the console."""
    parts = line.strip().split()
    if not parts:
        return True
    cmd = _normalise_command(parts[0])
    if not cmd:
        return True
    if cmd == "quit":
        return False
    handler = HANDLERS.get(cmd)
    if handler is None:
        con.warn(f"Unknown command '{escape(cmd)}'. Type [bold cyan]help[/bold cyan] for available commands.")
        return True
    try:
        handler(ctx, parts[1:])
    except Exception as e:  # keep the console alive if a handler hits an unexpected error
        con.fail(f"Command '{cmd}' failed: {escape(str(e))}")
    return True


# ----------------------------------------------------------------------
# Console loop
# ----------------------------------------------------------------------

if HAS_PROMPT_TOOLKIT:
    class CommandCompleter(Completer):
        """Tab-completes command names in the first word only."""

        def __init__(self, words):
            self._words = tuple(words)

        def get_completions(self, document, complete_event):
            text = document.text_before_cursor.lstrip()
            if " " in text:
                return
            word = text.lstrip("/").lower()
            for name in self._words:
                if name.startswith(word):
                    yield Completion(name, start_position=-len(word))


def _make_prompt_reader(ctx: ReplContext):
    session = PromptSession(completer=CommandCompleter(COMMAND_WORDS), complete_while_typing=False)

    def get_prompt_message():
        bars = render_bars(ctx.pipeline.tracker.snapshot(), queue=ctx.pipeline.queue_counts())
        return [
            ("class:bars", f"\n{bars}\n"),
            ("class:prompt", "booktl> "),
        ]

    def read_line() -> str | None:
        try:
            with patch_stdout(raw=True):
                return session.prompt(get_prompt_message, refresh_interval=0.5).strip()
        except (KeyboardInterrupt, EOFError):
            return None

    return read_line


def _read_plain_line() -> str | None:
    try:
        return con.console.input("[bold cyan]booktl> [/bold cyan]").strip()
    except (KeyboardInterrupt, EOFError):
        return None


def run_repl(ctx: ReplContext) -> None:
    con.rule("Translation Console Active")
    con.info("Type [bold cyan]help[/bold cyan] for commands, [bold cyan]quit[/bold cyan] to exit. Tab completes command names.\n")
    read_line = _make_prompt_reader(ctx) if HAS_PROMPT_TOOLKIT else _read_plain_line
    for _ in range(MAX_REPL_ITERATIONS):
        line = read_line()
        if line is None:
            break
        if line and not handle_command(ctx, line):
            break
