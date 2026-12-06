(function () {
  function csrf(form) { var i = form.querySelector('input[name=_csrf]'); return i ? i.value : ''; }
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (f.dataset.confirm && !window.confirm(f.dataset.confirm)) { e.preventDefault(); return; }
    if (f.hasAttribute('data-like')) {
      e.preventDefault();
      fetch(f.action, { method: 'POST', headers: { 'X-Requested-With': 'fetch', 'X-CSRF-Token': csrf(f) }, credentials: 'same-origin' })
        .then(function (r) { if (!r.ok) throw 0; return r.json(); })
        .then(function (d) { var b = f.querySelector('button'); b.classList.toggle('on', d.liked); b.querySelector('span').textContent = d.count; })
        .catch(function () { f.removeAttribute('data-like'); f.submit(); });
    }
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-copy]');
    if (b && navigator.clipboard) { navigator.clipboard.writeText(b.dataset.copy); var t = b.textContent; b.textContent = '✓'; setTimeout(function () { b.textContent = t; }, 1200); }
  });
  document.addEventListener('change', function (e) { if (e.target.hasAttribute('data-autosubmit')) e.target.form.submit(); });
  var ta = document.querySelector('textarea[data-counter]');
  if (ta) { var c = document.querySelector(ta.dataset.counter); var upd = function () { c.textContent = ta.value.length + '/500'; }; ta.addEventListener('input', upd); upd(); }

  var pub = document.getElementById('publisher');
  if (pub) {
    var kind = document.getElementById('kind'), body = document.getElementById('body');
    var fx = document.getElementById('fixture'), tr = document.getElementById('transfer');
    var touched = body.value.trim() !== '';
    body.addEventListener('input', function () { touched = true; });
    function sync() {
      pub.querySelectorAll('[data-for]').forEach(function (el) { el.hidden = el.dataset.for !== kind.value; });
    }
    function suggest(sel) {
      var o = sel.options[sel.selectedIndex];
      if (o && o.dataset.suggest && (!touched || window.confirm('Replace the text with a new draft from the stored data?'))) { body.value = o.dataset.suggest; touched = false; }
    }
    kind.addEventListener('change', sync);
    fx.addEventListener('change', function () { suggest(fx); });
    tr.addEventListener('change', function () { suggest(tr); });
    sync();
    if (!body.value.trim()) { var s = kind.value === 'match' ? fx : kind.value === 'transfer' ? tr : null; if (s && s.value) suggest(s); }
  }
})();
