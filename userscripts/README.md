# Aerolith Show Solutions Userscript

[`aerolith-word-study.user.js`](aerolith-word-study.user.js) adds **Copy for word-study** and **Send to GitHub** buttons to Aerolith's **Show Solutions** modal after each quiz.

## What it extracts

- **Missed** (above `--`):
  - Words whose Word cell has a red background (`table-danger` — unsolved words only, excluding solved anagrams of a partially missed alphagram).
  - Words whose Alphagram cell has a yellow background (`table-warning` — wrong guess).
- **Review** (below `--`, excluding words already in Missed since `word-study` merges Missed into Review automatically):
  - Words marked with `#` (CSW-only).
  - Words whose alphagram has a **Difficulty rating ≥ 80** (applied to every anagram of that alphagram).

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

## Using "Send to GitHub"

The first time you click **Send to GitHub** on a browser, it prompts for your fine-grained GitHub personal access token for `boshvark/word-study` (**Contents: Read and write** — the same token type described in the main [README](../README.md)) and saves it in that browser's `localStorage` for `aerolith.org`. Click **GitHub token** in the Show Solutions bar anytime to update or clear it.
