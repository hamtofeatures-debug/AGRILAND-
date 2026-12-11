/**
 * Safe DOM helpers – prefer textContent; escape when HTML is required.
 */
(function (w) {
  'use strict';
  function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (m) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[m];
    });
  }
  function setText(node, text) {
    if (!node) return;
    node.textContent = text == null ? '' : String(text);
  }
  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }
  /** Only for trusted static HTML templates with escaped user fields. */
  function setHtmlTrusted(node, html) {
    if (!node) return;
    node.innerHTML = html;
  }
  w.AgrilandEscape = escapeHtml;
  w.AgrilandSetText = setText;
  w.AgrilandClear = clear;
  w.AgrilandSetHtml = setHtmlTrusted;
})(window);
