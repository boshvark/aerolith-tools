// ==UserScript==
// @name         Aerolith Show Solutions -> word-study
// @namespace    https://github.com/boshvark/word-study
// @version      1.1.0
// @description  Extract missed, CSW-only (#), and high-difficulty (>=80) words from Aerolith's Show Solutions modal and copy or send them to boshvark/word-study.
// @match        https://aerolith.org/wordwalls/*
// @match        https://www.aerolith.org/wordwalls/*
// @grant        none
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const GITHUB_OWNER = 'boshvark';
  const GITHUB_REPO = 'word-study';
  const DIFFICULTY_THRESHOLD = 80;
  const TOKEN_STORAGE_KEY = 'wordStudyGithubToken';
  const BAR_CLASS = 'ws-export-bar';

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

  // Extract missed and extra review words from the Show Solutions table.
  function extractWords(table) {
    const headers = Array.from(table.querySelectorAll('thead th')).map((th) =>
      th.textContent.trim().toLowerCase(),
    );
    const diffIdx = headers.indexOf('difficulty');
    const alphaIdx = headers.indexOf('alphagram');
    const wordIdx = headers.indexOf('word');

    if (alphaIdx === -1 || wordIdx === -1) {
      return { missed: [], reviewOnly: [] };
    }

    // Group rows by alphagram so difficulty and manual mark-missed apply cleanly.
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
          difficulty,
          alphaDanger: alphaCell.classList.contains('table-danger'),
          alphaWarning: alphaCell.classList.contains('table-warning'),
          words: [],
        };
        groups.push(currentGroup);
      }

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

    const missed = [];
    const missedSet = new Set();
    const reviewCandidates = [];
    const reviewCandidateSet = new Set();

    groups.forEach((group) => {
      // If any individual word is red, only those words were missed in the quiz.
      // If the alphagram is red with no red words, the user clicked "Mark missed".
      const hasAnyWordDanger = group.words.some((item) => item.wordDanger);
      const isManuallyMarkedMissed = group.alphaDanger && !hasAnyWordDanger;
      const isHighDifficulty =
        group.difficulty !== null && group.difficulty >= DIFFICULTY_THRESHOLD;

      group.words.forEach((item) => {
        if (item.wordDanger || group.alphaWarning || isManuallyMarkedMissed) {
          if (!missedSet.has(item.word)) {
            missedSet.add(item.word);
            missed.push(item.word);
          }
        }
        if (item.hasCswHash || isHighDifficulty) {
          if (!reviewCandidateSet.has(item.word)) {
            reviewCandidateSet.add(item.word);
            reviewCandidates.push(item.word);
          }
        }
      });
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

  // Build and inject the word-study action bar into the Show Solutions modal.
  function ensureExportBar() {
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

    const { missed, reviewOnly } = extractWords(table);
    const { date: dateStr } = detectChallengeDate();
    const lexicon = detectLexicon(modal);
    const totalCount = missed.length + reviewOnly.length;
    const signature = `${dateStr}|${lexicon || ''}|${missed.join(',')}|${reviewOnly.join(',')}`;

    const existing = modal.querySelector(`.${BAR_CLASS}`);
    if (existing && existing.dataset.signature === signature) {
      return;
    }
    if (existing) {
      existing.remove();
    }

    const barRow = document.createElement('div');
    barRow.className = `row ${BAR_CLASS}`;
    barRow.dataset.signature = signature;

    const col = document.createElement('div');
    col.className = 'col-lg-12 d-flex align-items-center gap-2 flex-wrap mb-3';

    const copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'btn btn-sm btn-outline-primary';
    copyBtn.textContent = `Copy for word-study (${missed.length} missed, ${reviewOnly.length} review)`;
    copyBtn.disabled = totalCount === 0;

    const sendBtn = document.createElement('button');
    sendBtn.type = 'button';
    sendBtn.className = 'btn btn-sm btn-success';
    sendBtn.textContent = 'Send to GitHub';
    sendBtn.disabled = totalCount === 0;

    const tokenBtn = document.createElement('button');
    tokenBtn.type = 'button';
    tokenBtn.className = 'btn btn-sm btn-link text-body-secondary p-0 ms-1';
    tokenBtn.textContent = 'GitHub token';
    tokenBtn.title = 'Set or clear the GitHub token stored in this browser.';

    const statusSpan = document.createElement('span');
    statusSpan.className = 'small text-body-secondary ms-1';
    const metaLabel = lexicon ? `${lexicon} · ${dateStr}` : dateStr;
    statusSpan.textContent =
      totalCount === 0 ? `${metaLabel} · No missed or review words.` : metaLabel;

    copyBtn.addEventListener('click', async () => {
      const current = extractWords(table);
      const currentDate = detectChallengeDate().date;
      const currentLexicon = detectLexicon(modal);
      if (current.missed.length + current.reviewOnly.length === 0) {
        statusSpan.textContent = 'No missed or review words.';
        return;
      }
      const text = formatSubmission(
        current.missed,
        current.reviewOnly,
        currentDate,
        currentLexicon,
      );
      await copyToClipboard(text);
      statusSpan.className = 'small text-success ms-1';
      statusSpan.textContent = `Copied ${current.missed.length} missed + ${current.reviewOnly.length} review (${currentDate}).`;
    });

    sendBtn.addEventListener('click', async () => {
      const current = extractWords(table);
      const currentDate = detectChallengeDate().date;
      const currentLexicon = detectLexicon(modal);
      if (current.missed.length + current.reviewOnly.length === 0) {
        statusSpan.textContent = 'No missed or review words.';
        return;
      }
      const token = getOrPromptToken(false);
      if (!token) {
        statusSpan.className = 'small text-warning ms-1';
        statusSpan.textContent = 'GitHub token required.';
        return;
      }
      const text = formatSubmission(
        current.missed,
        current.reviewOnly,
        currentDate,
        currentLexicon,
      );
      sendBtn.disabled = true;
      statusSpan.className = 'small text-body-secondary ms-1';
      statusSpan.textContent = 'Sending to GitHub…';
      try {
        await sendToGitHub(text, token);
        statusSpan.className = 'small text-success ms-1';
        statusSpan.textContent = `Sent to word-study (${current.missed.length} missed, ${current.reviewOnly.length} review, ${currentDate}) ✓`;
      } catch (err) {
        sendBtn.disabled = false;
        statusSpan.className = 'small text-danger ms-1';
        statusSpan.textContent = `Send failed: ${err.message}`;
      }
    });

    tokenBtn.addEventListener('click', () => {
      const result = getOrPromptToken(true);
      if (result === null) {
        return;
      }
      statusSpan.className = 'small text-body-secondary ms-1';
      statusSpan.textContent = result ? 'GitHub token saved.' : 'GitHub token cleared.';
    });

    col.appendChild(copyBtn);
    col.appendChild(sendBtn);
    col.appendChild(tokenBtn);
    col.appendChild(statusSpan);
    barRow.appendChild(col);

    tableRow.parentElement.insertBefore(barRow, tableRow);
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
