# word-study

My daily Aerolith word lists, which I can make on any Mac, iPhone, or iPad.

-   **Missed**: words I guessed wrong or didn't find.
-   **Review**: every missed word plus the hard words I got right.

You type words in lowercase on any device. They go to `inbox/`, and a script
uppercases them, puts them in the daily lists, and commits the result:

```
Aerolith/CSW24/Missed/Daily/2026/2026-11-20-Aerolith-CSW24-Missed-Daily.txt
Aerolith/CSW24/Review/Daily/2026/2026-11-20-Aerolith-CSW24-Review-Daily.txt
```

Each list has one uppercase word per line, so you can upload it straight to
Aerolith's saved word lists.

## Entry format

The same format works everywhere:

```
#lexicon nwl23     optional: only when not using the default in `config`
#date 2026-11-19   optional: only when filing a quiz on another day
zax
qaid, xu           several words on one line is fine
--
oxazepam           below the "--" line: hard words I got right
```

-   Each list is sorted by length, then alphabetically, without repeats.
-   Review gets the missed words plus the words after the `--` line.
-   If you send more words for the same day, they are merged into that day's
    lists.
-   `#lexicon` and `#date` can go anywhere and are not case-sensitive. iOS
    turning `--` into `—` is fine.
-   If a submission has a mistake (a typo like `#lexcon`, a digit in a word,
    no words at all),
    nothing in it is used. On a Mac you'll see the error before anything is
    sent. A file from the phone stays in `inbox/`, and GitHub emails you that
    the Action failed. Fix the file in `inbox/` (or delete it and send it
    again).

## On a Mac

One-time setup:

```sh
git clone git@github.com:boshvark/word-study.git ~/src/boshvark/word-study
# Optional, in ~/.bash_init/scrabble.sh or similar:
alias aws='~/src/boshvark/word-study/bin/aerolith-submit'
```

Daily:

1.  While quizzing, type words into `Draft.txt` at the top of the repo, using
    any editor. Git ignores this file.
2.  Run `bin/aerolith-submit`. It checks the draft, stamps it with today's
    date, updates the lists, commits, pushes, and prints where the lists are.
    Add `--reveal` to show them in Finder for the Aerolith upload.

The draft is emptied after a successful push, and its old contents are kept in
`.Draft.last.txt`. `aerolith-submit --check` only checks the draft. With an
empty draft, `aerolith-submit` just syncs.

The helper refuses to run if the clone has uncommitted edits, new files that
aren't committed (other than the draft), or commits that aren't pushed,
because it resets to GitHub's copy before merging.

## On iPhone or iPad

Keep a note in Apple Notes (or any app that saves as you type) and switch
between it and Safari as you quiz. On iPad you can put them side by side in
Split View. When you're done, select the words and tap **Share → Send to
Aerolith**, or copy them and run the Shortcut. Everything you send counts as
words, including a note's first (title) line, so don't give the note a title
like "Missed".

Tip: turn off **Settings → General → Keyboard → Auto-Correction** while
quizzing, or iOS may "fix" words like `qaid`.

### Create a GitHub token (once)

1.  On GitHub, go to **Settings → Developer settings → Personal access tokens →
    Fine-grained tokens → Generate new token**.
2.  Under **Repository access**, choose **Only select repositories →
    word-study**.
3.  Under **Permissions → Repository permissions**, set **Contents** to **Read
    and write**.
4.  Set an expiration date you're comfortable with (it can be up to a year),
    generate the token, and copy it.

The token can only change this one repo. It is stored inside the Shortcut, so
don't share the Shortcut once it has the token.

### Build the "Send to Aerolith" Shortcut (once)

In the Shortcuts app, create a new shortcut named **Send to Aerolith** and add
these actions in order. To insert a variable, tap a blue placeholder (or tap
the field and choose **Select Variable**).

The dates are inserted as the *Current Date* variable, formatted in place: after
inserting *Current Date* into a text field, tap it, set **Date Format** to
**Custom**, and type the format string. There are no Format Date actions.

1.  Open the shortcut's settings (the **ⓘ** button) and turn on **Show in Share
    Sheet**. Then, at the top of the editor, set **Receive** to **Text** only,
    and **If there's no input** to **Get Clipboard**.
2.  **If** *Shortcut Input* **does not have any value**:
    -   **Show Alert**: `Nothing to send`.
    -   **Stop This Shortcut**.
3.  **End If**.
4.  **Text**: on the first line type `#date ` and insert *Current Date*, with
    custom format `yyyy-MM-dd`. On the second line insert *Shortcut Input*.
5.  **Base64 Encode** *Text*. Tap the arrow and set **Line Breaks** to
    **None**.
6.  **Get Contents of URL**:
    -   URL: `https://api.github.com/repos/boshvark/word-study/contents/inbox/`
        then *Current Date* with custom format `yyyyMMdd-HHmmss`, then
        `-ios.txt`.
    -   Method: **PUT**.
    -   Headers:
        -   `Authorization`: `Bearer ` followed by your token.
        -   `Accept`: `application/vnd.github+json`.
    -   Request Body: **JSON**, with two **Text** fields:
        -   `message`: `Submit words from iOS`.
        -   `content`: *Base64 Encoded*.
7.  **Get Dictionary Value**: Get **Value** for key `content.name` in
    *Contents of URL*.
8.  **If** *Dictionary Value* **has any value**:
    -   **Show Notification**: `Sent to Aerolith ✓`.
9.  **Otherwise**:
    -   **Show Alert** (or **Quick Look**) *Contents of URL*, so you can see
        GitHub's error message.
10. **End If**.

Test it by copying a word, running the Shortcut, and checking that the
Action ran (on GitHub, the repo's **Actions** tab) and created today's
files. Shortcuts sync to your other Apple devices through iCloud, so you only
build it once for the iPhone and iPad. Each run creates a new file with a
unique name, so sending twice, or from two devices, never conflicts.

The Shortcut puts the words on GitHub only. To upload a list to Aerolith from
the phone, open the new file on github.com (it appears about half a minute
later), copy it into a file, or upload it later from a Mac.

## Lexicon and time zone

[`config`](config) holds the defaults:

-   `lexicon=CSW24`: change this line when you switch lexicons for good. Use
    `#lexicon` in a submission for one-off quizzes in another lexicon.
-   `timezone=America/New_York`: only used when a submission has no `#date`.
    The Mac helper and the Shortcut always add one from the device's own clock.

## Importing the old Google Drive lists

On the personal Mac:

```sh
bin/import-legacy ~/Drive/Personal/Scrabble/Study/CSW24/Aerolith \
                  ~/Drive/Personal/Scrabble/Study/NWL23/Aerolith   # preview
bin/import-legacy --apply ...same directories...                   # copy
git add Aerolith && git commit -m 'Import old lists' && git push
```

The importer reads `Missed/Daily/Pass1` (into Missed) and
`Missed/Daily/Review` (into Review). It uppercases and sorts each list the same
way as new lists, but doesn't merge old Pass1 words into Review.
It ignores other lists such as `Pass2` and `Add`, and never overwrites a file
that is already in the repo.

## Development

The scripts only use Python's standard library and run on the Python 3.9 that
comes with Apple's command-line tools. To run the tests:

```sh
python3 -m unittest discover tests
```

The GitHub Action ([process-inbox.yml](.github/workflows/process-inbox.yml))
runs `bin/process-inbox --push` whenever something in `inbox/` is pushed. You
can also run it by hand from the **Actions** tab.
