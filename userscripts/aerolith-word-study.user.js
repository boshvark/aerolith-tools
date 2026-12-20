// ==UserScript==
// @name         Aerolith Show Solutions -> word-study
// @namespace    https://github.com/boshvark/word-study
// @version      2.4.0
// @description  Export missed and explicitly marked Review words from Aerolith's Show Solutions modal, with quick-mark buttons for incorrect, CSW-only (#), and high-difficulty (>=80) alphagrams.
// @match        https://aerolith.org/wordwalls/*
// @match        https://www.aerolith.org/wordwalls/*
// @grant        none
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const GITHUB_OWNER = 'boshvark';
  const GITHUB_REPO = 'word-study';
  const DEFAULT_LEXICON = 'CSW24';
  const LEXICON_NAME_TO_ID = {
    NWL23: 24,
    CSW24: 25,
    FRA24: 23,
    RD29: 27,
    OSPS52: 29,
    FISE2: 10,
  };
  const DIFFICULTY_THRESHOLD = 80;
  const TOKEN_STORAGE_KEY = 'wordStudyGithubToken';
  const BAR_CLASS = 'ws-export-bar';
  const STYLE_ID = 'ws-aerolith-style';
  const REVIEW_MARK_CLASS = 'ws-review-mark';
  const REVIEW_ACTION_CLASS = 'ws-review-action';

  // Track manually marked Review alphagrams for the currently displayed quiz.
  let activeQuizKey = '';
  let markingIncorrect = false;
  const manualReviewAlphagrams = new Set();

  // Inject CSS for orange Review highlights and clickable alphagram cells once.
  function ensureStyles() {
    if (document.getElementById(STYLE_ID)) {
      return;
    }
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = [
      `.${REVIEW_MARK_CLASS} { background-color: rgba(255, 165, 0, 0.35) !important; }`,
      'td[data-ws-alpha] { cursor: pointer; }',
    ].join('\n');
    (document.head || document.documentElement).appendChild(style);
  }

  // Format a Date object as YYYY-MM-DD in the browser's local time zone.
  function formatLocalDate(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
  }

  // Format a Date object as YYYYMMDD-HHMMSS for unique inbox filenames.
  function formatLocalTimestamp(date) {
    const ymd = formatLocalDate(date).replace(/-/g, '');
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    const seconds = String(date.getSeconds()).padStart(2, '0');
    return `${ymd}-${hours}${minutes}${seconds}`;
  }

  // Encode a UTF-8 string to base64 without line breaks for the GitHub Contents API.
  function utf8ToBase64(text) {
    const bytes = new TextEncoder().encode(text);
    let binary = '';
    for (let idx = 0; idx < bytes.length; idx += 1) {
      binary += String.fromCharCode(bytes[idx]);
    }
    return btoa(binary);
  }

  // Read the current list name from Aerolith's top ListSaveBar component.
  function readListName() {
    const input = document.querySelector('input.form-control.input-sm[maxlength="50"]');
    if (input && input.value && input.value.trim()) {
      return input.value.trim();
    }
    const pencil = document.querySelector('.bi-pencil.hovertip');
    if (pencil && pencil.previousElementSibling) {
      const text = pencil.previousElementSibling.textContent.trim();
      if (text) {
        return text;
      }
    }
    return '';
  }

  // Detect the challenge date (YYYY-MM-DD) from the list name, falling back to today.
  function detectChallengeDate() {
    const listName = readListName();
    const match = listName.match(/(?:^|\s|-)(\d{4}-\d{2}-\d{2})(?:\s|$)/);
    if (match) {
      return { date: match[1], fromChallenge: true };
    }
    return { date: formatLocalDate(new Date()), fromChallenge: false };
  }

  // Detect the active lexicon from the WordVault link or the list name.
  function detectLexicon(modal) {
    const vaultLink = modal.querySelector('a[href*="/wordvault/?lexicon="]');
    if (vaultLink) {
      try {
        const url = new URL(vaultLink.href, window.location.origin);
        const lexicon = url.searchParams.get('lexicon');
        if (lexicon && lexicon.trim()) {
          return lexicon.trim().toUpperCase();
        }
      } catch (_err) {
        // Fall through to list-name detection below.
      }
    }
    const listName = readListName();
    const lexMatch = listName.match(/^([A-Z][A-Z0-9]{2,})\s+/);
    return lexMatch ? lexMatch[1] : null;
  }

  // Parse the Show Solutions table into per-alphagram groups with DOM references.
  function parseTableGroups(table) {
    const headers = Array.from(table.querySelectorAll('thead th')).map((th) =>
      th.textContent.trim().toLowerCase(),
    );
    const diffIdx = headers.indexOf('difficulty');
    const alphaIdx = headers.indexOf('alphagram');
    const wordIdx = headers.indexOf('word');

    if (alphaIdx === -1 || wordIdx === -1) {
      return [];
    }

    const groups = [];
    let currentGroup = null;

    const rows = table.querySelectorAll('tbody tr');
    rows.forEach((row) => {
      const cells = row.querySelectorAll('td');
      if (cells.length <= Math.max(alphaIdx, wordIdx)) {
        return;
      }

      const alphaCell = cells[alphaIdx];
      const wordCell = cells[wordIdx];
      const alphaText = alphaCell.textContent.trim();

      if (alphaText || !currentGroup) {
        let difficulty = null;
        if (diffIdx !== -1 && cells[diffIdx]) {
          const parsed = parseInt(cells[diffIdx].textContent.trim(), 10);
          if (!Number.isNaN(parsed)) {
            difficulty = parsed;
          }
        }
        currentGroup = {
          alphagram: alphaText.replace(/[^A-Za-z]/g, '').toUpperCase() || `ROW_${groups.length}`,
          difficulty,
          alphaDanger: alphaCell.classList.contains('table-danger'),
          alphaWarning: alphaCell.classList.contains('table-warning'),
          firstRow: row,
          alphaCells: [],
          words: [],
        };
        groups.push(currentGroup);
      }

      currentGroup.alphaCells.push(alphaCell);

      const rawWord = wordCell.textContent.trim();
      const cleanWord = rawWord.replace(/[^A-Za-z]/g, '').toLowerCase();
      if (!cleanWord) {
        return;
      }

      currentGroup.words.push({
        word: cleanWord,
        wordDanger: wordCell.classList.contains('table-danger'),
        hasCswHash: rawWord.includes('#'),
      });
    });

    return groups;
  }

  // Return true if every word in the group is already included in Missed.
  function isGroupFullyMissed(group) {
    if (group.words.length === 0) {
      return false;
    }
    const hasAnyWordDanger = group.words.some((item) => item.wordDanger);
    const isManuallyMarkedMissed = group.alphaDanger && !hasAnyWordDanger;
    if (isManuallyMarkedMissed) {
      return true;
    }
    return group.words.every((item) => item.wordDanger);
  }

  // Toggle a single alphagram's manual Review mark and refresh the UI.
  function toggleManualReview(alphagram) {
    if (manualReviewAlphagrams.has(alphagram)) {
      manualReviewAlphagrams.delete(alphagram);
    } else {
      manualReviewAlphagrams.add(alphagram);
    }
    ensureExportBar();
  }

  // Toggle a category of alphagrams in manualReviewAlphagrams (all on, or all off if already on).
  function toggleCategoryReview(alphagrams) {
    if (alphagrams.length === 0) {
      return;
    }
    const allMarked = alphagrams.every((alpha) => manualReviewAlphagrams.has(alpha));
    if (allMarked) {
      alphagrams.forEach((alpha) => manualReviewAlphagrams.delete(alpha));
    } else {
      alphagrams.forEach((alpha) => manualReviewAlphagrams.add(alpha));
    }
    ensureExportBar();
  }

  // Sync orange Review highlights, 1-click alphagram toggles, and Actions menu items.
  function decorateTableGroups(table, groups) {
    const quizKey = groups.map((group) => group.alphagram).join(',');
    if (quizKey !== activeQuizKey) {
      activeQuizKey = quizKey;
      manualReviewAlphagrams.clear();
    }

    if (table.dataset.wsClickBound !== '1') {
      table.dataset.wsClickBound = '1';
      table.addEventListener('click', (event) => {
        const target = event.target instanceof Element
          ? event.target.closest('td[data-ws-alpha]')
          : null;
        if (!target || !table.contains(target)) {
          return;
        }
        const alphaKey = target.dataset.wsAlpha;
        if (alphaKey) {
          toggleManualReview(alphaKey);
        }
      });
    }

    groups.forEach((group) => {
      const marked = manualReviewAlphagrams.has(group.alphagram);

      group.alphaCells.forEach((cell) => {
        if (cell.dataset.wsAlpha !== group.alphagram) {
          cell.dataset.wsAlpha = group.alphagram;
        }
        const desiredTitle = marked
          ? 'Marked for Review. Click to remove.'
          : 'Click to mark for Review.';
        if (cell.title !== desiredTitle) {
          cell.title = desiredTitle;
        }
        if (marked && !cell.classList.contains(REVIEW_MARK_CLASS)) {
          cell.classList.add(REVIEW_MARK_CLASS);
        } else if (!marked && cell.classList.contains(REVIEW_MARK_CLASS)) {
          cell.classList.remove(REVIEW_MARK_CLASS);
        }
      });

      const dropdownMenu = group.firstRow.querySelector('ul.dropdown-menu');
      if (dropdownMenu) {
        let item = dropdownMenu.querySelector(`li.${REVIEW_ACTION_CLASS}`);
        let button = item ? item.querySelector('button') : null;
        if (!item || !button) {
          item = document.createElement('li');
          item.className = REVIEW_ACTION_CLASS;
          button = document.createElement('button');
          button.type = 'button';
          button.className = 'dropdown-item';
          button.addEventListener('click', () => {
            toggleManualReview(group.alphagram);
          });
          item.appendChild(button);
          dropdownMenu.appendChild(item);
        }
        const label = marked ? 'Remove from Review' : 'Mark for Review';
        if (button.textContent !== label) {
          button.textContent = label;
        }
      }
    });
  }

  // Extract only Missed words and explicitly marked Review words.
  function extractWordsFromGroups(groups) {
    const missed = [];
    const missedSet = new Set();
    const reviewCandidates = [];
    const reviewCandidateSet = new Set();

    groups.forEach((group) => {
      if (group.words.length === 0) {
        return;
      }
      // If any individual word is red, add only those missed words.
      // If all words were solved (manual Mark missed or Review mark), only the
      // first anagram is needed because Aerolith groups words by alphagram.
      const hasAnyWordDanger = group.words.some((item) => item.wordDanger);
      const isManuallyMarkedMissed = group.alphaDanger && !hasAnyWordDanger;
      const isManuallyMarkedReview = manualReviewAlphagrams.has(group.alphagram);

      if (hasAnyWordDanger) {
        group.words.forEach((item) => {
          if (item.wordDanger && !missedSet.has(item.word)) {
            missedSet.add(item.word);
            missed.push(item.word);
          }
        });
      } else if (isManuallyMarkedMissed) {
        const firstWord = group.words[0].word;
        if (!missedSet.has(firstWord)) {
          missedSet.add(firstWord);
          missed.push(firstWord);
        }
      }

      if (isManuallyMarkedReview) {
        const anyInMissed = group.words.some((item) => missedSet.has(item.word));
        if (!anyInMissed) {
          const firstWord = group.words[0].word;
          if (!reviewCandidateSet.has(firstWord)) {
            reviewCandidateSet.add(firstWord);
            reviewCandidates.push(firstWord);
          }
        }
      }
    });

    // Exclude words already in Missed because word-study merges Missed into Review.
    const reviewOnly = reviewCandidates.filter((word) => !missedSet.has(word));
    return { missed, reviewOnly };
  }

  // Format extracted words into the word-study submission format.
  function formatSubmission(missed, reviewOnly, dateStr, lexicon) {
    const lines = [`#date ${dateStr}`];
    if (lexicon) {
      lines.push(`#lexicon ${lexicon}`);
    }
    missed.forEach((word) => lines.push(word));
    if (reviewOnly.length > 0) {
      lines.push('--');
      reviewOnly.forEach((word) => lines.push(word));
    }
    return `${lines.join('\n')}\n`;
  }

  // Copy text to the clipboard using the Clipboard API with a fallback for older contexts.
  async function copyToClipboard(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return;
      } catch (_err) {
        // Fall through to the textarea fallback below.
      }
    }
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-9999px';
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand('copy');
    document.body.removeChild(textarea);
  }

  // Prompt for a GitHub fine-grained token if none is stored yet.
  function getOrPromptToken(forcePrompt) {
    let token = '';
    try {
      token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
    } catch (_err) {
      token = '';
    }
    if (!forcePrompt && token) {
      return token;
    }
    const promptMsg = token
      ? 'Enter your GitHub token for boshvark/word-study (leave blank to clear):'
      : 'Enter your fine-grained GitHub token for boshvark/word-study (Contents: Read and write):';
    const entered = window.prompt(promptMsg, '');
    if (entered === null) {
      return forcePrompt ? null : '';
    }
    const trimmed = entered.trim();
    try {
      if (trimmed) {
        localStorage.setItem(TOKEN_STORAGE_KEY, trimmed);
      } else {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
      }
    } catch (_err) {
      // Ignore storage quota or privacy-mode errors.
    }
    return trimmed;
  }

  // Commit a submission file to inbox/ in boshvark/word-study via the GitHub API.
  async function sendToGitHub(submissionText, token) {
    const filename = `${formatLocalTimestamp(new Date())}-web.txt`;
    const url = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/inbox/${filename}`;
    const response = await fetch(url, {
      method: 'PUT',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github+json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        message: 'Submit words from Aerolith Show Solutions.',
        content: utf8ToBase64(submissionText),
      }),
    });
    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = await response.json();
        if (body && body.message) {
          detail = `${detail}: ${body.message}`;
        }
      } catch (_err) {
        // Keep the HTTP status message when the body is not JSON.
      }
      throw new Error(detail);
    }
    return filename;
  }

  // Find Aerolith's built-in "Mark missed in this list" button for a group.
  function findMarkMissedButton(group) {
    const buttons = group.firstRow.querySelectorAll('ul.dropdown-menu button.dropdown-item');
    for (let idx = 0; idx < buttons.length; idx += 1) {
      if (buttons[idx].textContent.trim() === 'Mark missed in this list') {
        return buttons[idx];
      }
    }
    return null;
  }

  // Wait until an alphagram cell transitions to table-danger after clicking Mark missed.
  function waitForMarkedMissed(alphaCell, timeoutMs) {
    return new Promise((resolve) => {
      if (alphaCell.classList.contains('table-danger')) {
        resolve(true);
        return;
      }
      const start = Date.now();
      const timer = setInterval(() => {
        if (alphaCell.classList.contains('table-danger')) {
          clearInterval(timer);
          resolve(true);
        } else if (Date.now() - start >= timeoutMs) {
          clearInterval(timer);
          resolve(false);
        }
      }, 100);
    });
  }

  // Update every status label (both top and bottom bars) inside the modal.
  function setAllStatus(modal, toneClass, text) {
    const scope = modal || document;
    const spans = scope.querySelectorAll(`.${BAR_CLASS} .ws-status`);
    spans.forEach((span) => {
      span.className = `small ${toneClass} ms-1 ws-status`;
      span.textContent = text;
    });
  }

  // Enable or disable matching action buttons across both top and bottom bars.
  function setButtonsDisabled(modal, btnClass, disabled) {
    const scope = modal || document;
    const buttons = scope.querySelectorAll(`.${BAR_CLASS} .${btnClass}`);
    buttons.forEach((btn) => {
      btn.disabled = disabled;
    });
  }

  // Mark all yellow (wrong-guess) alphagrams missed sequentially to avoid server races.
  async function markIncorrectAsMissed(modal, table) {
    const groups = parseTableGroups(table);
    const targets = groups
      .filter((group) => group.alphaWarning && !group.alphaDanger)
      .map((group) => ({
        alphagram: group.alphagram,
        alphaCell: group.alphaCells[0],
        button: findMarkMissedButton(group),
      }))
      .filter((item) => item.button !== null);

    if (targets.length === 0) {
      setAllStatus(modal, 'text-body-secondary', 'No incorrect (yellow) alphagrams to mark.');
      return;
    }

    let markedCount = 0;
    markingIncorrect = true;
    try {
      for (let idx = 0; idx < targets.length; idx += 1) {
        const target = targets[idx];
        setAllStatus(
          modal,
          'text-body-secondary',
          `Marking ${idx + 1}/${targets.length} incorrect as missed…`,
        );
        target.button.click();
        const ok = await waitForMarkedMissed(target.alphaCell, 4000);
        if (ok) {
          markedCount += 1;
          manualReviewAlphagrams.delete(target.alphagram);
        }
      }
    } finally {
      markingIncorrect = false;
    }

    ensureExportBar();
    setAllStatus(
      modal,
      markedCount === targets.length ? 'text-success' : 'text-warning',
      `Marked ${markedCount}/${targets.length} incorrect as missed ✓`,
    );
  }

  // Read a cookie value by name from document.cookie.
  function getCookie(name) {
    const prefix = `${name}=`;
    const parts = document.cookie.split(';');
    for (let idx = 0; idx < parts.length; idx += 1) {
      const part = parts[idx].trim();
      if (part.startsWith(prefix)) {
        return decodeURIComponent(part.slice(prefix.length));
      }
    }
    return '';
  }

  // Wait until GitHub Actions finishes processing any pending .txt files in inbox/.
  async function waitForEmptyInbox(modal, token, timeoutMs) {
    const inboxUrl = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/inbox`;
    const deadline = Date.now() + timeoutMs;

    while (true) {
      const resp = await fetch(inboxUrl, {
        cache: 'no-store',
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: 'application/vnd.github+json',
        },
      });
      if (!resp.ok) {
        // If inbox/ cannot be listed, continue rather than blocking the upload.
        return;
      }
      const items = await resp.json();
      const pending = Array.isArray(items)
        ? items.filter((item) => item && typeof item.name === 'string' && item.name.endsWith('.txt'))
        : [];
      if (pending.length === 0) {
        return;
      }
      if (Date.now() >= deadline) {
        throw new Error(
          `GitHub is still processing ${pending.length} file(s) in inbox/. Try again in a moment.`,
        );
      }
      const plural = pending.length === 1 ? 'file' : 'files';
      setAllStatus(
        modal,
        'text-body-secondary',
        `Waiting for GitHub to finish merging inbox (${pending.length} ${plural})…`,
      );
      await new Promise((resolve) => setTimeout(resolve, 2000));
    }
  }

  // Fetch the compiled daily Review .txt file from GitHub and upload it to Aerolith.
  async function uploadReviewListToAerolith(modal, dateStr, lexicon, token) {
    const lex = (lexicon || DEFAULT_LEXICON).toUpperCase();
    const lexId = LEXICON_NAME_TO_ID[lex];
    if (!lexId) {
      throw new Error(`Unsupported lexicon for Aerolith upload: ${lex}`);
    }

    await waitForEmptyInbox(modal, token, 60000);

    const year = dateStr.slice(0, 4);
    const filename = `${dateStr}-Aerolith-${lex}-Review-Daily.txt`;
    const listName = `${dateStr}-Aerolith-${lex}-Review-Daily`;
    const repoPath = `Aerolith/${lex}/Review/Daily/${year}/${filename}`;
    const ghUrl = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/${repoPath}`;

    setAllStatus(modal, 'text-body-secondary', `Fetching ${filename} from GitHub…`);

    const ghResp = await fetch(ghUrl, {
      cache: 'no-store',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github.raw+json',
      },
    });
    if (ghResp.status === 404) {
      throw new Error(
        `No Review list on GitHub for ${dateStr} (${lex}) yet. Wait ~30s after Send to GitHub.`,
      );
    }
    if (!ghResp.ok) {
      throw new Error(`GitHub fetch failed (HTTP ${ghResp.status})`);
    }
    const fileText = await ghResp.text();
    const wordCount = fileText
      .split(/\r?\n/)
      .filter((line) => line.trim().length > 0).length;
    if (wordCount === 0) {
      throw new Error(`Review list ${filename} is empty.`);
    }

    const csrfToken = getCookie('csrftoken');
    setAllStatus(modal, 'text-body-secondary', `Checking Aerolith saved lists for ${lex}…`);
    const listsResp = await fetch(
      `/base/api/saved_lists/?lexicon=${encodeURIComponent(lex)}`,
      { credentials: 'same-origin' },
    );
    if (!listsResp.ok) {
      throw new Error(`Could not read Aerolith saved lists (HTTP ${listsResp.status})`);
    }
    const listsData = await listsResp.json();
    const existing = (listsData.lists || []).find((item) => item.name === listName);
    if (existing) {
      const started = Boolean(existing.goneThruOnce) || Number(existing.questionIndex || 0) > 0;
      const prompt = started
        ? `"${listName}" already exists in Aerolith and has study progress. Replace it and reset progress?`
        : `"${listName}" already exists in Aerolith (unstarted). Replace it with the latest list from GitHub?`;
      if (!window.confirm(prompt)) {
        return { action: 'cancelled', listName };
      }
      setAllStatus(modal, 'text-body-secondary', `Replacing existing ${listName}…`);
      const delResp = await fetch(`/base/api/saved_list/${existing.id}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrfToken },
      });
      if (!delResp.ok) {
        throw new Error(`Could not delete existing list (HTTP ${delResp.status})`);
      }
    }

    setAllStatus(modal, 'text-body-secondary', `Uploading ${listName} to Aerolith…`);
    const formData = new FormData();
    formData.append('lexicon', String(lexId));
    formData.append('file', new File([fileText], filename, { type: 'text/plain' }));

    const uploadResp = await fetch('/wordwalls/ajax_upload/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRFToken': csrfToken },
      body: formData,
    });
    if (!uploadResp.ok) {
      const errBody = await uploadResp.text().catch(() => '');
      throw new Error(`Aerolith upload failed (HTTP ${uploadResp.status}): ${errBody}`);
    }
    return { action: existing ? 'replaced' : 'uploaded', listName, wordCount };
  }

  // Create a toggle button for marking or unmarking a category of alphagrams for Review.
  function makeCategoryReviewButton(label, alphagrams, tooltip) {
    const btn = document.createElement('button');
    btn.type = 'button';
    const allMarked =
      alphagrams.length > 0 &&
      alphagrams.every((alpha) => manualReviewAlphagrams.has(alpha));
    btn.className = allMarked
      ? 'btn btn-sm btn-warning'
      : 'btn btn-sm btn-outline-secondary';
    btn.textContent = allMarked
      ? `✓ ${label} (${alphagrams.length})`
      : `+ ${label} (${alphagrams.length})`;
    btn.disabled = alphagrams.length === 0;
    btn.title = tooltip;
    btn.addEventListener('click', () => {
      toggleCategoryReview(alphagrams);
    });
    return btn;
  }

  // Build and inject the word-study action bar into the Show Solutions modal.
  function ensureExportBar() {
    ensureStyles();
    if (markingIncorrect) {
      return;
    }

    const modal = document.querySelector('.solutions-modal');
    if (!modal) {
      return;
    }
    const table = modal.querySelector('table.solutions-table');
    if (!table) {
      return;
    }
    const tableRow = table.closest('.row');
    if (!tableRow || !tableRow.parentElement) {
      return;
    }

    const groups = parseTableGroups(table);
    decorateTableGroups(table, groups);

    const { missed, reviewOnly } = extractWordsFromGroups(groups);
    const { date: dateStr } = detectChallengeDate();
    const lexicon = detectLexicon(modal);
    const totalCount = missed.length + reviewOnly.length;

    const incorrectMissedCount = groups.filter(
      (group) => group.alphaWarning && !group.alphaDanger && findMarkMissedButton(group) !== null,
    ).length;
    const incorrectReviewAlphas = groups
      .filter((group) => group.alphaWarning && !group.alphaDanger && !isGroupFullyMissed(group))
      .map((group) => group.alphagram);
    const cswReviewAlphas = groups
      .filter((group) => !isGroupFullyMissed(group) && group.words.some((w) => w.hasCswHash))
      .map((group) => group.alphagram);
    const highDiffReviewAlphas = groups
      .filter(
        (group) =>
          !isGroupFullyMissed(group) &&
          group.difficulty !== null &&
          group.difficulty >= DIFFICULTY_THRESHOLD,
      )
      .map((group) => group.alphagram);

    const manualKey = Array.from(manualReviewAlphagrams).sort().join(',');
    const signature = [
      dateStr,
      lexicon || '',
      incorrectMissedCount,
      incorrectReviewAlphas.join(','),
      cswReviewAlphas.join(','),
      highDiffReviewAlphas.join(','),
      manualKey,
      missed.join(','),
      reviewOnly.join(','),
    ].join('|');

    const existingBars = Array.from(modal.querySelectorAll(`.${BAR_CLASS}`));
    if (
      existingBars.length === 2 &&
      existingBars.every((bar) => bar.dataset.signature === signature)
    ) {
      return;
    }
    existingBars.forEach((bar) => bar.remove());

    const metaLabel = lexicon ? `${lexicon} · ${dateStr}` : dateStr;
    const initialStatusText =
      totalCount === 0 ? `${metaLabel} · No missed or review words.` : metaLabel;

    // Build a synchronized action bar for either the top or bottom of the table.
    function buildBarRow(position) {
      const barRow = document.createElement('div');
      barRow.className = `row ${BAR_CLASS}`;
      barRow.dataset.signature = signature;
      barRow.dataset.wsPos = position;

      const col = document.createElement('div');
      col.className =
        position === 'top'
          ? 'col-lg-12 d-flex flex-column gap-2 mb-3'
          : 'col-lg-12 d-flex flex-column gap-2 mt-3';

      // Row 1: Primary export actions and status.
      const primaryRow = document.createElement('div');
      primaryRow.className = 'd-flex align-items-center gap-2 flex-wrap';

      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'btn btn-sm btn-outline-primary ws-copy-btn';
      copyBtn.textContent = `Copy for word-study (${missed.length} missed, ${reviewOnly.length} review)`;
      copyBtn.disabled = totalCount === 0;

      const sendBtn = document.createElement('button');
      sendBtn.type = 'button';
      sendBtn.className = 'btn btn-sm btn-success ws-send-btn';
      sendBtn.textContent = 'Send to GitHub';
      sendBtn.disabled = totalCount === 0;

      const uploadAerolithBtn = document.createElement('button');
      uploadAerolithBtn.type = 'button';
      uploadAerolithBtn.className = 'btn btn-sm btn-outline-success ws-upload-btn';
      uploadAerolithBtn.textContent = 'Upload Review list to Aerolith';
      uploadAerolithBtn.title =
        'Fetch this date\'s compiled Review .txt file from GitHub and save it under My Saved Lists in Aerolith.';

      const tokenBtn = document.createElement('button');
      tokenBtn.type = 'button';
      tokenBtn.className = 'btn btn-sm btn-link text-body-secondary p-0 ms-1';
      tokenBtn.textContent = 'GitHub token';
      tokenBtn.title = 'Set or clear the GitHub token stored in this browser.';

      const statusSpan = document.createElement('span');
      statusSpan.className = 'small text-body-secondary ms-1 ws-status';
      statusSpan.textContent = initialStatusText;

      primaryRow.appendChild(copyBtn);
      primaryRow.appendChild(sendBtn);
      primaryRow.appendChild(uploadAerolithBtn);
      primaryRow.appendChild(tokenBtn);
      primaryRow.appendChild(statusSpan);

      // Row 2: Explicit category marking buttons.
      const categoryRow = document.createElement('div');
      categoryRow.className = 'd-flex align-items-center gap-2 flex-wrap';

      const markIncorrectMissedBtn = document.createElement('button');
      markIncorrectMissedBtn.type = 'button';
      markIncorrectMissedBtn.className = 'btn btn-sm btn-outline-danger ws-mark-inc-btn';
      markIncorrectMissedBtn.textContent = `Mark incorrect as missed (${incorrectMissedCount})`;
      markIncorrectMissedBtn.disabled = incorrectMissedCount === 0;
      markIncorrectMissedBtn.title =
        'Marks every yellow (wrong-guess) alphagram as missed in Aerolith.';
      markIncorrectMissedBtn.addEventListener('click', async () => {
        setButtonsDisabled(modal, 'ws-mark-inc-btn', true);
        await markIncorrectAsMissed(modal, table);
      });

      const incorrectReviewBtn = makeCategoryReviewButton(
        'Incorrect to Review',
        incorrectReviewAlphas,
        'Toggle all yellow (wrong-guess) alphagrams for Review.',
      );
      const cswReviewBtn = makeCategoryReviewButton(
        'CSW (#) to Review',
        cswReviewAlphas,
        'Toggle all alphagrams containing CSW-only (#) words for Review.',
      );
      const highDiffReviewBtn = makeCategoryReviewButton(
        `Diff ≥${DIFFICULTY_THRESHOLD} to Review`,
        highDiffReviewAlphas,
        `Toggle all alphagrams with difficulty ≥ ${DIFFICULTY_THRESHOLD} for Review.`,
      );

      categoryRow.appendChild(markIncorrectMissedBtn);
      categoryRow.appendChild(incorrectReviewBtn);
      categoryRow.appendChild(cswReviewBtn);
      categoryRow.appendChild(highDiffReviewBtn);

      copyBtn.addEventListener('click', async () => {
        const current = extractWordsFromGroups(parseTableGroups(table));
        const currentDate = detectChallengeDate().date;
        const currentLexicon = detectLexicon(modal);
        if (current.missed.length + current.reviewOnly.length === 0) {
          setAllStatus(modal, 'text-body-secondary', 'No missed or review words.');
          return;
        }
        const text = formatSubmission(
          current.missed,
          current.reviewOnly,
          currentDate,
          currentLexicon,
        );
        await copyToClipboard(text);
        setAllStatus(
          modal,
          'text-success',
          `Copied ${current.missed.length} missed + ${current.reviewOnly.length} review (${currentDate}).`,
        );
      });

      sendBtn.addEventListener('click', async () => {
        const current = extractWordsFromGroups(parseTableGroups(table));
        const currentDate = detectChallengeDate().date;
        const currentLexicon = detectLexicon(modal);
        if (current.missed.length + current.reviewOnly.length === 0) {
          setAllStatus(modal, 'text-body-secondary', 'No missed or review words.');
          return;
        }
        const token = getOrPromptToken(false);
        if (!token) {
          setAllStatus(modal, 'text-warning', 'GitHub token required.');
          return;
        }
        const text = formatSubmission(
          current.missed,
          current.reviewOnly,
          currentDate,
          currentLexicon,
        );
        setButtonsDisabled(modal, 'ws-send-btn', true);
        setAllStatus(modal, 'text-body-secondary', 'Sending to GitHub…');
        try {
          await sendToGitHub(text, token);
          setAllStatus(
            modal,
            'text-success',
            `Sent to word-study (${current.missed.length} missed, ${current.reviewOnly.length} review, ${currentDate}) ✓`,
          );
        } catch (err) {
          setButtonsDisabled(modal, 'ws-send-btn', false);
          setAllStatus(modal, 'text-danger', `Send failed: ${err.message}`);
        }
      });

      uploadAerolithBtn.addEventListener('click', async () => {
        const token = getOrPromptToken(false);
        if (!token) {
          setAllStatus(modal, 'text-warning', 'GitHub token required.');
          return;
        }
        const currentDate = detectChallengeDate().date;
        const currentLexicon = detectLexicon(modal);
        setButtonsDisabled(modal, 'ws-upload-btn', true);
        try {
          const result = await uploadReviewListToAerolith(
            modal,
            currentDate,
            currentLexicon,
            token,
          );
          if (result.action === 'cancelled') {
            setAllStatus(modal, 'text-body-secondary', 'Upload cancelled.');
          } else {
            setAllStatus(
              modal,
              'text-success',
              `${result.action === 'replaced' ? 'Replaced' : 'Uploaded'} ${result.listName} (${result.wordCount} words) in Aerolith ✓`,
            );
          }
        } catch (err) {
          setAllStatus(modal, 'text-danger', `Upload failed: ${err.message}`);
        } finally {
          setButtonsDisabled(modal, 'ws-upload-btn', false);
        }
      });

      tokenBtn.addEventListener('click', () => {
        const result = getOrPromptToken(true);
        if (result === null) {
          return;
        }
        setAllStatus(
          modal,
          'text-body-secondary',
          result ? 'GitHub token saved.' : 'GitHub token cleared.',
        );
      });

      col.appendChild(primaryRow);
      col.appendChild(categoryRow);
      barRow.appendChild(col);
      return barRow;
    }

    const parent = tableRow.parentElement;
    parent.insertBefore(buildBarRow('top'), tableRow);
    parent.insertBefore(buildBarRow('bottom'), tableRow.nextSibling);
  }

  // Watch for the Show Solutions modal opening or updating (including Mark missed).
  if (window.__wsAerolithEnsureExportBar) {
    window.__wsAerolithEnsureExportBar();
    return;
  }
  window.__wsAerolithEnsureExportBar = ensureExportBar;

  let scheduled = false;
  const observer = new MutationObserver(() => {
    if (scheduled) {
      return;
    }
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      ensureExportBar();
    });
  });

  observer.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['class'],
  });
  ensureExportBar();
})();
