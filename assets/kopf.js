/* Aktive Stelle im Kopf und im Tour-Verzeichnis (Issue #1348, #1581). Kein Scrollen, keine Daten.
   (a) Kopf- und Fuss-Link auf die gerade offene Seite (ohne Anker) bekommt aria-current="page".
   (b) Links auf Abschnitte oder Abbildungen der gleichen Seite (Kopf, Tour-Verzeichnis):
       was in der Bildschirmmitte steht, setzt aria-current="location" am passenden Link.
   Ohne dieses Skript oder ohne IntersectionObserver bleibt die Navigation unveraendert. */
(function () {
  function pfad(p) {
    return p.replace(/index\.html$/, '');
  }

  function url(link) {
    try {
      return new URL(link.getAttribute('href'), location.href);
    } catch (e) {
      return null;
    }
  }

  /* Ein Beobachter je Gruppe von Links: nur Ziele vom Typ SECTION oder FIGURE. */
  function markiere(links) {
    var nachId = {};
    var beobachter = new IntersectionObserver(function (eintraege) {
      eintraege.forEach(function (eintrag) {
        if (!eintrag.isIntersecting) return;
        Object.keys(nachId).forEach(function (id) {
          if (id === eintrag.target.id) nachId[id].setAttribute('aria-current', 'location');
          else nachId[id].removeAttribute('aria-current');
        });
      });
    }, { rootMargin: '-45% 0px -50% 0px' });
    links.forEach(function (eintrag) {
      var ziel = document.getElementById(eintrag.id);
      if (!ziel || (ziel.tagName !== 'SECTION' && ziel.tagName !== 'FIGURE')) return;
      nachId[eintrag.id] = eintrag.link;
      beobachter.observe(ziel);
    });
  }

  /* Menue im Kopf (details): breit immer offen, schmal zu; Escape und Klick auf einen Link schliessen. */
  function menue() {
    var m = document.querySelector('.kopf-menue');
    if (!m || !window.matchMedia) return;
    var breit = window.matchMedia('(min-width: 94rem) and (min-height: 37.51rem)');
    function sync() { m.open = breit.matches; }
    sync();
    if (breit.addEventListener) breit.addEventListener('change', sync);
    function zu(fokus) {
      if (breit.matches || !m.open) return;
      m.open = false;
      if (fokus) m.querySelector('summary').focus();
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') zu(m.contains(document.activeElement));
    });
    m.addEventListener('click', function (e) {
      if (e.target.closest && e.target.closest('a')) zu(false);
    });
    document.addEventListener('click', function (e) {
      if (!m.contains(e.target)) zu(false);
    });
    m.addEventListener('focusout', function (e) {
      if (e.relatedTarget && !m.contains(e.relatedTarget)) zu(false);
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    menue();
    var hier = pfad(location.pathname);
    var kopf = [];
    var tour = [];
    Array.prototype.forEach.call(document.querySelectorAll('.kopf nav a[href]'), function (link) {
      var u = url(link);
      if (!u || u.origin !== location.origin || pfad(u.pathname) !== hier) return;
      if (u.hash.length > 1) kopf.push({ link: link, id: decodeURIComponent(u.hash.slice(1)) });
      else link.setAttribute('aria-current', 'page');
    });
    /* Fusszeile (Rechtliches, Themen): nur die offene Seite markieren, keine Abschnitte */
    Array.prototype.forEach.call(document.querySelectorAll('.fuss-nav a[href]'), function (link) {
      var u = url(link);
      if (u && u.origin === location.origin && !u.hash && pfad(u.pathname) === hier) {
        link.setAttribute('aria-current', 'page');
      }
    });
    Array.prototype.forEach.call(document.querySelectorAll('.tour-verz a[href^="#"]'), function (link) {
      if (link.getAttribute('href').length > 1) {
        tour.push({ link: link, id: link.getAttribute('href').slice(1) });
      }
    });
    if (!('IntersectionObserver' in window)) return;
    if (kopf.length) markiere(kopf);
    if (tour.length) markiere(tour);
  });
})();
