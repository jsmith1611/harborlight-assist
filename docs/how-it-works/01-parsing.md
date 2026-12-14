# Step 1 — Parsing: three file formats, one shape

**In one sentence:** the parsers read the 12 policy files (Markdown, HTML and PDF), throw away
everything that isn't policy content, and turn each one into the same simple structure: the
document's metadata plus a list of sections, each with its heading path and plain text.

Code: [`rag/parsers.py`](../../rag/parsers.py) · data shape: [`rag/models.py`](../../rag/models.py) ·
tests: [`tests/test_parsers.py`](../../tests/test_parsers.py)

## Why this step exists

Retrieval works on chunks of text, and the chunker needs to know where each section starts and what
it's called. If every format went straight to the chunker, it would need three sets of rules.
Instead, the parsers do all the format-specific work up front, and everything after them (chunking,
embedding, retrieval, citations) works on one shape:

```
Document  doc_id, title, version, effective_date, owner, category, source_file, source_format
  └─ sections: [ Section(heading_path=("Accrual", "Part-time employees"), text="Part-time employees ...") , ... ]
```

The heading path is what later lets an answer cite `[POL-PTO-001 §Accrual › Part-time employees]`.

## The two-stage design

```
 .md   ──► Markdown reader ─┐
 .html ──► HTML reader ─────┼──► blocks ──► build_document() ──► Document(sections)
 .pdf  ──► PDF reader ──────┘    (heading / text, in reading order)
           (format-specific)                  (shared by all formats)
```

1. **Stage 1 (per format)** reads the file and produces a flat list of *blocks* in reading order:
   either `("heading", level, text)` or `("text", text)`. This is where boilerplate gets dropped.
2. **Stage 2 (`build_document`, shared)**:
   - drops the **title block**: everything before the first H2, which is the title, the
     "synthetic document" notice and the metadata line
   - groups the blocks into sections, tracking the heading path (an H3 nests under the H2 above it)

Because stage 2 is shared, all three formats end up with sections that work the same way. The
tests prove that the PDFs produce exactly the same section structure as their Markdown sources.

## Format by format

### Markdown (8 docs)
- **Metadata** comes from the front-matter block at the top (`doc_id: POL-PTO-001`, ...).
- The body is parsed with **markdown-it** into tokens, so we get real headings, lists and tables
  rather than guessing from `#` characters with regexes.
- `**bold**` and `_italic_` markers are dropped and only the words are kept.

### HTML (2 docs: Holidays, Benefits)
These are written as realistic intranet pages, so they come with plenty of site chrome.
- **Metadata** comes from `<meta name="doc_id" ...>` tags in the `<head>`.
- **Boilerplate removal** happens in two moves. First, every `script`, `style`, `nav`, `header`,
  `footer`, `aside` and `form` is deleted. Then only the main content element is kept: `<article>`,
  else `<main>`, else `<body>`. That removes the navigation bar, search box, cookie banner, "Popular
  pages" sidebar, footer and analytics scripts.
- **FAQ lists** (`<dl>`): each question is kept together with its answer as one block, so a chunk
  never contains an answer without its question.

### PDF (2 docs: Travel, Leave)
PDFs have no headings, paragraphs or tables in them, only pieces of text drawn at positions and
font sizes. So the PDF reader **works out the structure from font size**:

| Font size in our PDFs | Rule | Treated as |
|---|---|---|
| 18pt | largest size | H1 (title) |
| 14pt | second largest | H2 |
| 11.5pt | third largest | H3 |
| 10pt | **most common size** | body text |
| 9pt | close to body | body text (table cells, notes) |
| 8pt | under 85% of body | **dropped**: running header, footer, page number |

The rule doesn't depend on these particular files. "The most common size is body text, bigger is a
heading, noticeably smaller is page chrome" works for most generated PDFs.

Two details we found by testing:
- **Positions.** A text run's position on the page is its *text matrix* moved by the page's
  *current transform*. reportlab places table cells and bullets by changing the transform, so we
  combine both. Otherwise every cell of a table looks like it's on the same line.
- **Same line, wrapped line or new line.** Runs within 3pt vertically are on the same line. This
  keeps a bullet glyph, which sits slightly off its text's baseline, together with its item. A PDF
  has no paragraphs either, only visual lines, so the reader measures the usual line spacing (13.5pt
  in our PDFs). A line exactly one spacing lower is the same paragraph wrapping, and it is joined
  with a space. A bigger gap (paragraphs are 19.5pt apart), a list marker or a new page starts a
  new line.

  *Found in step 4:* at first every visual line became its own line, so sentences were broken
  ("…for at⏎least 6 months…"). That matters because the chunker never cuts *inside* a line. With
  visual lines, it could have cut mid-sentence. After the fix, every paragraph and list item of
  the PDFs' Markdown sources comes out whole, and a test checks this.

**Known limitation:** PDF tables lose their header-to-cell pairing. A row comes out as
`Within the US $250 a night` rather than `Destination: Within the US; Nightly limit: $250 a night`.
Each row still stays on its own line, so it reads fine. Markdown and HTML tables keep full pairing.

## Shared rules worth knowing

- **Tables become one line per row:** `Length of request: 1 to 5 days; Minimum notice: 3 business
  days; Who approves: Your manager`. A row then still makes sense when a chunk boundary separates it
  from the table's header, which a grid of cells wouldn't.
- **Lists become one line per item**, prefixed `- ` or `1. `.
- **Whitespace is normalized**: non-breaking spaces become spaces, runs of spaces collapse, and empty
  lines are dropped.
- **Missing metadata is an error.** A file without a `doc_id` (or title, version, ...) fails loudly
  instead of being indexed without a source to cite.

## Design decisions (for the design doc)

| Decision | Why | Alternative considered |
|---|---|---|
| One shared `Document`/`Section` shape | Chunker, index and citations are written once | Format-specific chunkers: three times the code and more bugs |
| Parse Markdown with markdown-it, not regexes | Real structure (nested tokens, tables), fewer edge cases | Regex on `#` lines breaks on tables and code |
| HTML: keep `<article>` and drop known chrome tags | Simple, explainable, works for typical intranet pages | Readability-style scoring: more general but opaque |
| PDF: headings from font size | Works without bookmarks or tags, and the rule is general | PDF outline/bookmarks (ours have none); layout ML models (heavy for 512 MB) |
| Drop the title block (before first H2) | Removes the notice and metadata line in every format with one rule | Format-specific notice filters |
| Linearize tables as `Header: value` rows | Each row stands alone after chunking | Markdown table text: the pipes and alignment add noise to embeddings |

## How we know it works

`pytest tests/test_parsers.py` (16 tests) checks that:
- all 12 docs parse, with full metadata, in the expected mix of formats (8 Markdown, 2 HTML, 2 PDF)
- every doc's first section is "Purpose and Scope", so the title block was dropped
- none of 10 boilerplate strings (cookie banner, footer, page numbers, ...) survive
- **each PDF has exactly the same heading structure as its Markdown source**, with word counts within 5%
- **every paragraph and list item of each PDF's Markdown source comes out of the PDF as one whole
  line** (not broken at the PDF's visual line wraps)
- tables, lists and FAQ entries come out in the readable forms above
- the sections that compliance rules and the demo cite (e.g. "International Remote Work") exist
- unknown file types and missing metadata are rejected

## Showing it in the demo (about 30 seconds)

```powershell
python -m rag.parsers                       # one line per doc: format, sections, words
python -m rag.parsers POL-TRV-004 Lodging   # a PDF section: headings found, footer gone
```

Talking points:
1. "Three formats go in and one shape comes out, so everything downstream is format-agnostic."
2. "PDFs have no headings, so we infer them from font size, and the tests prove we recover exactly
   the source document's structure."
3. "Boilerplate such as nav bars, cookie banners and page footers is removed before indexing, so it
   can't pollute retrieval."

## Questions you might be asked

- **Why not just extract all the text and split it every N characters?** Citations need section
  names, and splitting across headings mixes unrelated rules into one chunk. Heading-aware sections
  fix both.
- **What happens with a PDF that uses the same font size for headings and body?** The font-size rule
  finds no headings, and the whole document becomes one section. It still gets indexed, but
  citations are less precise. Using PDF bookmarks would be the next step.
- **Why drop everything before the first H2?** In every policy that's the title, the synthetic-data
  notice and the metadata line. The metadata is stored separately, and the notice isn't policy
  content.
