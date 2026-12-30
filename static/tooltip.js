// Quick tooltips for the whole program: any element with a title (or
// data-tip) shows its text in a small box half a second after the mouse
// rests on it. The browser's own tooltip waits about twice as long.
(function () {
    const DELAY = 500;
    let box = null, timer = null, current = null;

    function ensureBox() {
        if (!box) {
            box = document.createElement('div');
            box.className = 'quick-tip';
            box.setAttribute('role', 'tooltip');
            document.body.appendChild(box);
        }
        return box;
    }
    function textOf(el) {
        // move the title away, so the browser does not show its own box too
        if (el.hasAttribute('title')) {
            const t = el.getAttribute('title');
            el.removeAttribute('title');
            if (t) el.dataset.tip = t;
        }
        return el.dataset.tip || '';
    }
    function show(el) {
        const text = textOf(el);
        if (!text || current !== el) return;
        const b = ensureBox();
        b.textContent = text;
        b.style.left = '0px'; b.style.top = '0px';
        b.classList.add('show');
        const r = el.getBoundingClientRect(), w = b.offsetWidth, h = b.offsetHeight;
        let left = Math.min(Math.max(6, r.left + r.width / 2 - w / 2), window.innerWidth - w - 6);
        let top = r.bottom + 6;
        if (top + h > window.innerHeight - 6) top = r.top - h - 6;    // no room below: above
        b.style.left = left + 'px';
        b.style.top = top + 'px';
    }
    function hide() {
        clearTimeout(timer);
        current = null;
        if (box) box.classList.remove('show');
    }
    document.addEventListener('mouseover', e => {
        const el = e.target.closest && e.target.closest('[title], [data-tip]');
        if (el === current) return;
        hide();
        if (!el) return;
        textOf(el);
        current = el;
        timer = setTimeout(() => show(el), DELAY);
    });
    document.addEventListener('mouseout', e => {
        if (current && !current.contains(e.relatedTarget)) hide();
    });
    document.addEventListener('mousedown', hide);
    window.addEventListener('scroll', hide, true);
})();
