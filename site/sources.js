// Renders the source register (data/sources.json) for the city named in
// <div id="sources" data-city="...">. Shared by every WaterWatch city page.
(function () {
  var box = document.getElementById('sources');
  if (!box) return;
  var city = box.getAttribute('data-city');
  var TIER = {
    primary:    ['Primary source', '#2d6a35'],
    reporting:  ['Established reporting', '#1a5f7a'],
    party:      ['Interested party; unconfirmed', '#8a5a00'],
    unverified: ['Not yet sourced', '#8b2020']
  };
  function esc(t) { return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  fetch('data/sources.json?t=' + Date.now())
    .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
    .then(function (all) {
      var rows = all[city] || [];
      if (!rows.length) { box.innerHTML = '<p style="color:#8b2020">Sources for this city are still being compiled. Figures on this page have not yet been verified.</p>'; return; }
      var th = 'text-align:left;padding:8px 10px;border-bottom:1px solid rgba(0,0,0,.15);font-size:11px;letter-spacing:.04em;text-transform:uppercase;color:#5a7060';
      var td = 'padding:8px 10px;border-bottom:1px solid rgba(0,0,0,.08);vertical-align:top;font-size:13px';
      box.innerHTML = '<p style="font-size:13px;color:#5a7060;margin:0 0 10px">Every typed-in figure on this page, with its source, the date that source describes, and how far it can be trusted. River flows are fetched live; everything else is entered by hand.</p>' +
        '<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse">' +
        '<tr><th style="' + th + '">Figure</th><th style="' + th + '">Value</th><th style="' + th + '">Source</th><th style="' + th + '">As of</th><th style="' + th + '">Rating</th></tr>' +
        rows.map(function (r) {
          var t = TIER[r.tier] || TIER.unverified;
          var src = r.url ? '<a href="' + esc(r.url) + '">' + esc(r.source) + '</a>' : '<span style="color:#8b2020">' + esc(r.source) + '</span>';
          return '<tr><td style="' + td + '">' + esc(r.figure) + '</td><td style="' + td + '">' + esc(r.value) + '</td><td style="' + td + '">' + src +
            '</td><td style="' + td + ';min-width:5em">' + esc(r.as_of) + '</td><td style="' + td + ';color:' + t[1] + ';white-space:nowrap">' + t[0] + '</td></tr>';
        }).join('') + '</table></div>' +
        '<p style="font-size:12px;margin:10px 0 0"><a href="register.html?city=' + encodeURIComponent(city) + '">Full claims register for every city</a>, including figures still to be checked.</p>';
    })
    .catch(function () { box.innerHTML = '<p>Source register could not be loaded.</p>'; });
})();
