// Crest URLs are rendered on the server (aee/crests.py). This only swaps in the
// placeholder when a logo cannot be loaded.
(function () {
  function useFallback(img) {
    var fallback = img.getAttribute('data-crest-fallback');
    if (fallback && img.getAttribute('src') !== fallback) img.src = fallback;
  }
  // Errors that happen after this script runs (error events don't bubble, so listen in the capture phase).
  document.addEventListener('error', function (e) {
    var t = e.target;
    if (t && t.tagName === 'IMG' && t.hasAttribute('data-crest-fallback')) useFallback(t);
  }, true);
  // Images that already failed before this script ran.
  var imgs = document.querySelectorAll('img[data-crest-fallback]');
  for (var i = 0; i < imgs.length; i++) {
    if (imgs[i].complete && imgs[i].naturalWidth === 0 && imgs[i].getAttribute('src')) useFallback(imgs[i]);
  }
})();
