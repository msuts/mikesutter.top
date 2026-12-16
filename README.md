# mikesutter.top

Source for [mikesutter.top](https://mikesutter.top). The pages are written
as plain text in `_content/`; the HTML is generated from them by
`_build.py` and is not committed.

## Workflow

Add a trip report or an article:

```
python _new.py trip "Hersheypark" 2025-06-14 2025-06-15
python _new.py thoughts "Why I made this site" --slug why --description "..."
python _new.py videogames "Deus Ex retrospective" --slug deusex
python _new.py parks "2025 Coaster Year in Review" --slug 2025yearinreview
```

This creates the page's text file, lists it at the top of its section page,
adds a dated line to Latest Updates on the homepage, and opens the file in
your editor. Replace `WRITE HERE.` with the text:

```
A paragraph. Text is used as HTML, so <b>bold</b>, <em>italics</em> and
<a href="https://i.imgur.com/abc.jpg">links to pictures</a> work.

Blank lines separate paragraphs.

- <strong>Candymonium</strong> - lines starting with "- " make a list
- <strong>Skyrush</strong> - one line per item

1. Numbered lists
2. work the same way
```

Then:

```
python _publish.py
```

It checks for broken links, an unlisted page, or a leftover `WRITE HERE` or
`DESCRIBE HERE`, shows what it will commit, and pushes after you answer
`y`. GitHub Actions then builds and deploys the site (about a minute).

To change the homepage, a section page, or an old article, edit its file in
`_content/` and run `python _publish.py`. `_content/parks/trips/240720.Hersheypark.txt`
is the page `parks/trips/240720.Hersheypark.html`. To preview locally, run
`python _build.py` and open `index.html`. Never edit the `.html` files:
they are regenerated.

Options for each script: `python _new.py --help`, and the notes at the top
of `_build.py` (including the content format) and `_publish.py`.
