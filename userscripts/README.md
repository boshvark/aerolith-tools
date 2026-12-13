# Aerolith Show Solutions Userscript

[`aerolith-word-study.user.js`](aerolith-word-study.user.js) adds **Copy for word-study**, **Send to GitHub**, and **Mark incorrect as missed** buttons to Aerolith's **Show Solutions** modal after each quiz.

## What it extracts

- **Date & Lexicon:** Reads the daily challenge date (`YYYY-MM-DD`) and lexicon from Aerolith's list-name bar (e.g., `CSW24 Today's 7s - 2026-12-11`), falling back to today's local date for custom/undated lists.
- **Missed** (above `--`):
  - Words whose Word cell has a red background (`table-danger` — unsolved words only, excluding solved anagrams of a partially missed alphagram).
  - Words whose Alphagram cell has a yellow background (`table-warning` — wrong guess).
  - Words you manually mark missed via Aerolith's **Actions → Mark missed in this list** (the counts update live as soon as you mark them).
- **Review** (below `--`, excluding words already in Missed since `word-study` merges Missed into Review automatically):
  - Words marked with `#` (CSW-only).
  - Words whose alphagram has a **Difficulty rating ≥ 80** (applied to every anagram of that alphagram).
  - Words you manually mark for Review (highlighted in orange) by either **clicking the Alphagram cell** (1-click toggle) or choosing **Mark for Review / Remove from Review** in Aerolith's **Actions** dropdown menu.

The script only reads the rendered `table.solutions-table` after a quiz ends and never interacts with active gameplay.

## Setup: Chrome (including Chrome Apps) on Mac

1. Install the **Tampermonkey** extension from the Chrome Web Store.
2. Open the Tampermonkey dashboard → **Utilities** → **Import from file** (or click **+** to create a new script and paste the contents of `aerolith-word-study.user.js`), then save.
3. Reload `aerolith.org/wordwalls/` (or reopen your Wordwalls Chrome app).

## Setup: Safari on Mac, iPhone, and iPad (synced via iCloud)

1. Install the free, open-source **Userscripts** app from the App Store on your Mac, iPhone, and/or iPad.
2. Enable the **Userscripts** Safari extension in Safari Settings (Mac: **Safari → Settings → Extensions**; iPhone/iPad: **Settings → Apps → Safari → Extensions → Userscripts**, and allow on `aerolith.org`).
3. Create an iCloud Drive folder (for example, `iCloud Drive/Userscripts`) and point the **Userscripts** app on each device to that same folder.
4. Copy `aerolith-word-study.user.js` into that iCloud Drive folder.

## Setup: Bookmarklet (no extensions required — great for work computers)

1. Open [`install-bookmarklet.html`](install-bookmarklet.html) in your browser and drag the **Aerolith → word-study** button onto your bookmarks bar (or manually create a bookmark whose URL is the contents of [`bookmarklet.txt`](bookmarklet.txt)).
2. Open `aerolith.org/wordwalls/` and click the bookmark once per tab session (either before or after opening **Show Solutions**). It injects the exact same **Copy for word-study** and **Send to GitHub** buttons and stays active for subsequent quizzes until you reload the page.

*(After editing `aerolith-word-study.user.js`, regenerate the bookmarklet files with `bin/build-bookmarklet`.)*

## Optional: Vertical Grid Layout Userscript

[`aerolith-vertical-grid.user.js`](aerolith-vertical-grid.user.js) is a temporary layout userscript that expands Aerolith's Wordwalls quiz grid vertically on tall narrow windows (e.g., `3 × 17` or `2 × 25`) so all 50 questions stay visible before the upstream PR is merged. Install it in Tampermonkey or Safari Userscripts the same way as above, and disable it once the upstream fix lands on `aerolith.org`.

## Using "Send to GitHub"

The first time you click **Send to GitHub** on a browser, it prompts for your fine-grained GitHub personal access token for `boshvark/word-study` (**Contents: Read and write** — the same token type described in the main [README](../README.md)) and saves it in that browser's `localStorage` for `aerolith.org`. Click **GitHub token** in the Show Solutions bar anytime to update or clear it. On a work computer where you'd rather not store a personal GitHub token in the browser, just use **Copy for word-study**.
