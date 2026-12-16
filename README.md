# mikesutter.top

Source for [mikesutter.top](https://mikesutter.top). Pages are written as
text in `_content/`; the HTML is generated from them by `_build.py` and is
not committed.

## Writing with the form

Double-click **New Post.bat**. The first time, it offers to install the
Markdown package (the exact version in `requirements.txt`, the same one the
live site is built with). Then the form opens in your browser.

- **New post**: choose trip report or article, fill in the park and dates
  (or the title), and write in Markdown. "Load a .md or .txt file" fills the
  box from a file; "Add pictures" (or dragging pictures onto the box) adds
  them at the cursor. Every picture is saved again in the browser (turned
  upright first), which removes its hidden data: GPS location, camera,
  date. Pictures over 500 KB also get an offer to shrink them.
- **Edit a page**: pick any article or trip report, change it, publish it.
- **New section…** (the last choice in the Section list, for an article):
  give a name, a folder name (it becomes the address, e.g.
  `music/music_index.html`) and a one-line homepage description, plus an
  optional intro. It makes the section page with an empty Articles list
  ("Nothing here yet." until the first article) and links it from the
  homepage, and publishes that at once. If the homepage already lists that
  name without a link (Food & Cooking, Music & Vinyl, Technology, Sports),
  the form fills in its description and turns that entry into the link
  instead of adding a new one.
- **Preview** shows the page exactly as the site will, with the same checks.
- **Publish** saves the page, lists it on its section page, adds a dated
  Latest Updates line, builds, checks, commits only that page's files and
  pushes. If anything fails, nothing is published and every file is put
  back; the error and the git commands that ran are shown.

Drafts are saved as you type (in `_drafts/`, not committed) and offered
again the next time. Close the browser tab when you're done; that stops the
form.

## Writing from the command line

```
python _new.py trip "Hersheypark" 2025-06-14 2025-06-15 --md
python _new.py thoughts "Why I made this site" --slug why --description "..."
python _new.py --new-section "Music & Vinyl" music
```

This creates the page's file, lists it, adds a Latest Updates line and opens
it in your editor. Replace `WRITE HERE.` with the text, then:

```
python _publish.py
```

It checks for broken links, an unlisted page, or a leftover `WRITE HERE` or
`DESCRIBE HERE`, shows what it will commit (everything you changed), and
pushes after you answer `y`. GitHub Actions then builds and deploys the site
(about a minute).

## Where things are

- `_content/index.txt` is the homepage, `_content/parks.txt` (and
  `thoughts.txt`, `videogames.txt`, and any section you add) the section
  pages.
- `_content/parks/trips/240720.Hersheypark.txt` is the page
  `parks/trips/240720.Hersheypark.html`. Pages from the form are `.md`
  (Markdown); older ones are `.txt` (HTML, blank lines between paragraphs).
- A page's pictures are in a folder named after it:
  `_content/parks/trips/250614.Hersheypark/photo.jpg`.
- Never edit the `.html` files or the section folders at the top level
  (`parks/`, `thoughts/`, `videogames/`, ...): they are regenerated.

To preview from the command line, run `python _build.py` and open
`index.html`. To run the tests (pictures reach the site without location
data): `python -m unittest discover tests`. Details: the notes at the top of `_build.py` (content format),
`_new.py`, `_publish.py` and `_form.py`.
