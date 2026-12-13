// ==UserScript==
// @name         Aerolith Wordwalls Vertical Grid
// @namespace    https://github.com/boshvark/word-study
// @version      1.0.0
// @description  Expand Aerolith's Wordwalls quiz grid vertically on narrow windows so all 50 questions stay visible.
// @match        https://aerolith.org/wordwalls/*
// @match        https://www.aerolith.org/wordwalls/*
// @grant        none
// @run-at       document-start
// ==/UserScript==

(function () {
  'use strict';

  const QUESTION_WIDTH = 176;
  const QUESTION_HEIGHT = 30;
  const LEFT_MARGIN = 5;
  const TOP_MARGIN = 4;
  const WIDE_BREAKPOINT = 1200;
  const SOURCE_COLS = 5;
  const MIN_NARROW_GRID_HEIGHT = 13;
  const TARGET_ON_SCREEN_QUESTIONS = 50;
  const VERTICAL_CHROME_PX = 220;

  // Preserve the native window.innerWidth getter so we can read the real viewport width.
  const nativeInnerWidthDesc = Object.getOwnPropertyDescriptor(window, 'innerWidth');

  function getRealWindowWidth() {
    if (nativeInnerWidthDesc && typeof nativeInnerWidthDesc.get === 'function') {
      return nativeInnerWidthDesc.get.call(window);
    }
    return document.documentElement.clientWidth || window.innerWidth;
  }

  // Report at least 1200px to Aerolith so React always renders all 50 questions at 1x scale.
  if (nativeInnerWidthDesc && nativeInnerWidthDesc.configurable) {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      get() {
        return Math.max(getRealWindowWidth(), WIDE_BREAKPOINT);
      },
    });
  }

  // Compute the desired grid dimensions from the real viewport width and height.
  function calculateTargetGrid(realWidth, realHeight) {
    if (realWidth >= WIDE_BREAKPOINT) {
      return { cols: SOURCE_COLS, rows: 10, reflow: false };
    }
    let cols;
    if (realWidth < 768) {
      cols = Math.max(Math.floor(realWidth / QUESTION_WIDTH), 1);
    } else if (realWidth < 992) {
      cols = 3;
    } else {
      cols = 4;
    }
    const targetRows = Math.ceil(TARGET_ON_SCREEN_QUESTIONS / cols);
    const availableRows = Math.floor((realHeight - VERTICAL_CHROME_PX) / QUESTION_HEIGHT);
    const rows = Math.max(MIN_NARROW_GRID_HEIGHT, Math.min(targetRows, availableRows));
    return { cols, rows, reflow: true };
  }

  // Find the active Wordwalls SVGBoard element when a quiz is on screen.
  function findBoardSvg() {
    const svgs = document.querySelectorAll('.wordwalls-app-container svg');
    for (let idx = 0; idx < svgs.length; idx += 1) {
      const svg = svgs[idx];
      const directGroups = Array.from(svg.children).filter(
        (el) => el.tagName && el.tagName.toLowerCase() === 'g',
      );
      if (directGroups.length >= 10) {
        return { svg, groups: directGroups };
      }
    }
    return null;
  }

  // Reflow the 5x10 SVG tiles into the narrower, taller grid.
  function reflowBoard() {
    const found = findBoardSvg();
    if (!found) {
      return;
    }
    const { svg, groups } = found;
    const realWidth = getRealWindowWidth();
    const realHeight = window.innerHeight;
    const { cols, rows, reflow } = calculateTargetGrid(realWidth, realHeight);

    if (!reflow) {
      return;
    }

    const desiredWidth = String(cols * QUESTION_WIDTH + 2 * LEFT_MARGIN);
    const desiredHeight = String(rows * QUESTION_HEIGHT + 2 * TOP_MARGIN);
    if (svg.getAttribute('width') !== desiredWidth) {
      svg.setAttribute('width', desiredWidth);
    }
    if (svg.getAttribute('height') !== desiredHeight) {
      svg.setAttribute('height', desiredHeight);
    }

    const maxVisible = cols * rows;
    for (let idx = 0; idx < groups.length; idx += 1) {
      const group = groups[idx];
      if (idx >= maxVisible) {
        if (group.style.display !== 'none') {
          group.style.display = 'none';
        }
        continue;
      }
      if (group.style.display === 'none') {
        group.style.display = '';
      }
      const origX = (idx % SOURCE_COLS) * QUESTION_WIDTH;
      const origY = Math.floor(idx / SOURCE_COLS) * QUESTION_HEIGHT;
      const newX = (idx % cols) * QUESTION_WIDTH;
      const newY = Math.floor(idx / cols) * QUESTION_HEIGHT;
      const dx = newX - origX;
      const dy = newY - origY;
      const transform = `translate(${dx}, ${dy})`;
      if (group.getAttribute('transform') !== transform) {
        group.setAttribute('transform', transform);
      }
    }
  }

  // Watch for board renders, question solves, and window resizes.
  let scheduled = false;
  function scheduleReflow() {
    if (scheduled) {
      return;
    }
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      reflowBoard();
    });
  }

  function startObserver() {
    const observer = new MutationObserver(scheduleReflow);
    observer.observe(document.body, { childList: true, subtree: true });
    window.addEventListener('resize', scheduleReflow);
    scheduleReflow();
  }

  if (document.body) {
    startObserver();
  } else {
    document.addEventListener('DOMContentLoaded', startObserver, { once: true });
  }
})();
