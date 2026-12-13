// ==UserScript==
// @name         Aerolith Wordwalls Vertical Grid
// @namespace    https://github.com/boshvark/word-study
// @version      1.1.0
// @description  Expand Aerolith's Wordwalls quiz grid vertically on narrow desktop/tablet windows so all 50 questions stay visible.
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
  const PHONE_BREAKPOINT = 768;
  const MEDIUM_BREAKPOINT = 992;
  const WIDE_BREAKPOINT = 1200;
  // Reporting 1000px makes Aerolith render a 4x13 = 52 slot board (all 50 questions).
  const SPOOF_WIDTH = 1000;
  const SOURCE_COLS = 4;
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

  // Only spoof window.innerWidth on narrow desktop/tablet windows (768px-991px).
  // Leave phone viewports (< 768px) untouched so mobile modals and layouts stay intact.
  if (nativeInnerWidthDesc && nativeInnerWidthDesc.configurable) {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      get() {
        const realWidth = getRealWindowWidth();
        if (realWidth >= PHONE_BREAKPOINT && realWidth < MEDIUM_BREAKPOINT) {
          return SPOOF_WIDTH;
        }
        return realWidth;
      },
    });
  }

  // Compute the desired grid dimensions from the real viewport width and height.
  function calculateTargetGrid(realWidth, realHeight) {
    if (realWidth < PHONE_BREAKPOINT || realWidth >= MEDIUM_BREAKPOINT) {
      return { cols: SOURCE_COLS, rows: MIN_NARROW_GRID_HEIGHT, reflow: false };
    }
    const cols = 3;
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

  // Reflow the 4x13 SVG tiles into the 3x17 grid on 768px-991px viewports.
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
