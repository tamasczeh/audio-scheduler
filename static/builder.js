// Schedule builder: works out lesson start/end bells from a few settings
(function () {
    const T = () => (appTranslations && appTranslations.builder) || {};
    const $ = id => document.getElementById(id);
    const pad = n => String(n).padStart(2, '0');
    const toMin = hhmm => { const [h, m] = (hhmm || '').split(':').map(Number); return h * 60 + m; };
    const toTime = min => `${pad(Math.floor(min / 60))}:${pad(min % 60)}`;
    const fill = (tpl, vals) => Object.keys(vals).reduce((s, k) => s.split('{' + k + '}').join(vals[k]), tpl || '');

    let DATA = { files: [], lists: [], saved: {} };
    let breaks = {};          // break length after lesson n, when it differs from the default
    let events = [];

    function num(id, def) {
        const v = parseInt($(id).value, 10);
        return Number.isFinite(v) && v >= 0 ? v : def;
    }

    function settings() {
        return {
            first: num('bFirst', 1), start: $('bStart').value || '08:00', last: num('bLast', 7),
            len: num('bLen', 45), brk: num('bBrk', 10), breaks,
            bell_in: $('bIn').value, bell_out: $('bOut').value,
            warn_on: $('bWarnOn').checked, warn_file: $('bWarnFile').value, warn_min: num('bWarnMin', 3),
            pre_on: $('bPreOn').checked, pre_file: $('bPreFile').value, pre_min: num('bPreMin', 1),
            music_on: $('bMusicOn').checked, music_folder: $('bMusicFolder').value, music_min: num('bMusicMin', 1)
        };
    }

    // Lessons with start/end minutes and the bells that go with them
    function compute(s) {
        const lessons = [];
        let t = toMin(s.start);
        const last = Math.max(s.first, s.last);
        for (let n = s.first; n <= last; n++) {
            const L = { n, start: t, end: t + s.len, bells: [] };
            if (s.warn_on && s.warn_file) L.bells.push({ min: t - s.warn_min, file: s.warn_file, what: 'ev_warn' , lesson: n });
            if (s.bell_in) L.bells.push({ min: t, file: s.bell_in, what: 'ev_in' , lesson: n });
            if (s.pre_on && s.pre_file) L.bells.push({ min: t + s.len - s.pre_min, file: s.pre_file, what: 'ev_pre' , lesson: n });
            if (s.bell_out) L.bells.push({ min: t + s.len, file: s.bell_out, what: 'ev_out' , lesson: n });
            lessons.push(L);
            const b = breaks[n] != null ? breaks[n] : s.brk;
            L.breakAfter = n < last ? b : null;
            if (s.music_on && s.music_folder && L.breakAfter != null && L.breakAfter - s.music_min >= 3) {
                L.music = { min: t + s.len + s.music_min, folder: s.music_folder, what: 'ev_music', lesson: n, music: true };
            }
            t = t + s.len + (n < last ? b : 0);
        }
        return lessons;
    }

    function render() {
        const t = T();
        const s = settings();
        const lessons = compute(s);
        const tbody = $('bPreview');
        tbody.innerHTML = '';
        events = [];
        const warnings = [];
        lessons.forEach((L, i) => {
            const tr = document.createElement('tr');
            const bellsText = L.bells.map(b => `${toTime(((b.min % 1440) + 1440) % 1440)} ${t[b.what] || b.what}`).join(' · ');
            tr.innerHTML = '<td></td><td></td><td class="b-bells"></td>';
            tr.children[0].textContent = fill(t.lesson_n || '{n}.', { n: L.n });
            tr.children[1].textContent = `${toTime(L.start)} – ${toTime(L.end)}`;
            tr.children[2].textContent = bellsText;
            tbody.appendChild(tr);
            L.bells.forEach(b => events.push(b));
            if (L.music) events.push(L.music);
            if (s.warn_on && i > 0 && s.warn_min >= lessons[i - 1].breakAfter) {
                warnings.push(fill(t.warn_overlap, { t: toTime(L.start - s.warn_min) }));
            }
            if (L.breakAfter != null) {
                const br = document.createElement('tr');
                br.className = 'b-break';
                const td = document.createElement('td');
                td.colSpan = 3;
                const inp = document.createElement('input');
                inp.type = 'number'; inp.min = 0; inp.max = 180; inp.className = 'b-num';
                inp.value = L.breakAfter;
                if (breaks[L.n] != null) br.classList.add('changed');
                inp.addEventListener('change', () => {
                    const v = parseInt(inp.value, 10);
                    if (!Number.isFinite(v) || v < 0) return;
                    if (v === s.brk) delete breaks[L.n]; else breaks[L.n] = v;
                    render();
                });
                td.append(`${t.break || 'break'}: `, inp, ` ${t.minutes || 'min'} (${toTime(L.end)} – ${toTime(L.end + L.breakAfter)})`);
                if (L.music) {
                    // it stops 1 minute before the next bell (a warning bell counts too)
                    const next = Math.min(...lessons[i + 1].bells.map(b => b.min).filter(m => m > L.music.min));
                    const end = Number.isFinite(next) ? ` – ${toTime(next - 1)}` : '';
                    td.append(` · 🎵 ${t.ev_music || 'music'} ${toTime(L.music.min)}${end}`);
                }
                br.appendChild(td);
                tbody.appendChild(br);
            }
        });
        events.sort((a, b) => a.min - b.min);
        if (events.some(e => e.min < 0 || e.min >= 1440)) warnings.push(t.warn_midnight);
        const seen = {};
        events.filter(e => !e.music).forEach(e => { seen[e.min] = (seen[e.min] || 0) + 1; });
        Object.keys(seen).filter(m => seen[m] > 1).forEach(m => warnings.push(fill(t.warn_same, { t: toTime(Number(m)) })));
        const wbox = $('bWarnings');
        wbox.innerHTML = '';
        warnings.forEach(w => {
            const p = document.createElement('p');
            p.className = 'b-warning';
            p.textContent = '⚠ ' + w;
            wbox.appendChild(p);
        });
        const nMusic = events.filter(e => e.music).length;
        $('bSave').textContent = fill(nMusic ? t.save_music : t.save, { n: events.length - nMusic, m: nMusic });
        $('bReplaceText').textContent = nMusic ? t.replace_music : t.replace;
    }

    function fillFiles() {
        const t = T();
        document.querySelectorAll('.b-file').forEach(sel => {
            sel.innerHTML = '';
            const o = document.createElement('option');
            o.value = ''; o.textContent = t.choose_file || '—';
            sel.appendChild(o);
            DATA.files.forEach(f => {
                const opt = document.createElement('option');
                opt.value = f; opt.textContent = f;
                sel.appendChild(opt);
            });
        });
        // sensible guesses by file name
        const guess = (re) => DATA.files.find(f => re.test(f.normalize('NFC').toLowerCase())) || '';
        $('bIn').value = guess(/becseng/);
        $('bOut').value = guess(/kicseng/);
        $('bWarnFile').value = guess(/jelz/);
        $('bPreFile').value = guess(/jelz/);
    }

    function loadSaved(listId) {
        const s = DATA.saved[listId];
        if (!s) return false;
        $('bFirst').value = s.first; $('bStart').value = s.start; $('bLast').value = s.last;
        $('bLen').value = s.len; $('bBrk').value = s.brk; breaks = Object.assign({}, s.breaks || {});
        const setFile = (id, v) => { if (v && DATA.files.includes(v)) $(id).value = v; };
        setFile('bIn', s.bell_in); setFile('bOut', s.bell_out);
        setFile('bWarnFile', s.warn_file); setFile('bPreFile', s.pre_file);
        $('bWarnOn').checked = !!s.warn_on; $('bWarnMin').value = s.warn_min;
        $('bPreOn').checked = !!s.pre_on; $('bPreMin').value = s.pre_min;
        $('bMusicOn').checked = !!s.music_on;
        if (s.music_folder && [...$('bMusicFolder').options].some(o => o.value === s.music_folder)) $('bMusicFolder').value = s.music_folder;
        if (s.music_min != null) $('bMusicMin').value = s.music_min;
        if (Array.isArray(s.days)) document.querySelectorAll('#bDays input:not(.workdays-cb)').forEach(cb => cb.checked = s.days.includes(Number(cb.value)));
        return true;
    }

    function syncTarget() {
        const isNew = $('bTarget').value === 'new';
        $('bNewNameRow').hidden = !isNew;
        $('bReplaceRow').hidden = isNew;
        if (!isNew && loadSaved($('bTarget').value)) render();
    }

    async function save() {
        const t = T();
        const s = settings();
        if (!s.bell_in || !s.bell_out) { showMessageModal('', t.need_files); return; }
        const days = [...document.querySelectorAll('#bDays input:not(.workdays-cb):checked')].map(cb => Number(cb.value));
        const isNew = $('bTarget').value === 'new';
        const newName = $('bNewName').value.trim();
        if (isNew && !newName) { showMessageModal('', t.need_name); return; }
        const listName = isNew ? newName : $('bTarget').selectedOptions[0].textContent;
        const replace = !isNew && $('bReplace').checked;
        const nMusic = events.filter(e => e.music).length;
        if (replace && !confirm(fill(nMusic ? t.confirm_replace_music : t.confirm_replace,
                                     { list: listName, n: events.length - nMusic, m: nMusic }))) return;
        s.days = days;
        try {
            const r = await fetch('/builder/apply', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    events: events.map(e => e.music
                        ? { time: toTime(e.min), folder: e.folder, stop_before: 1,
                            label: `${t.break_label || 'break'} – ${t.ev_music || 'music'}` }
                        : { time: toTime(e.min), filename: e.file,
                            label: `${fill(t.lesson_n || '{n}.', { n: e.lesson })} – ${t[e.what] || ''}` }),
                    days, replace, settings: s,
                    list_id: isNew ? null : parseInt($('bTarget').value, 10),
                    new_list: isNew ? newName : null
                })
            });
            const j = await r.json();
            if (!j.success) { showMessageModal('', j.error || 'Error'); return; }
            alert(fill(j.music ? t.saved_music : t.saved, { n: j.added, m: j.music, list: listName }) + (j.backup ? '\n' + t.backup : ''));
            window.location.href = '/';
        } catch (e) { showMessageModal('', String(e)); }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('bPreview')) return;
        try { DATA = JSON.parse($('builder-data').textContent); } catch (e) { /* keep defaults */ }
        fillFiles();
        // A list built here earlier is offered again with its settings;
        // otherwise a new list is the safe default (nothing is overwritten)
        const builtBefore = DATA.lists.find(l => l.is_active && DATA.saved[l.id]) ||
                            DATA.lists.find(l => DATA.saved[l.id]);
        if (builtBefore) $('bTarget').value = String(builtBefore.id);
        ['bParams', 'bSounds'].forEach(id => {
            $(id).addEventListener('change', render);
            $(id).addEventListener('input', render);
        });
        document.querySelectorAll('.b-option input, .b-option select').forEach(el => {
            el.addEventListener('change', render);
            el.addEventListener('input', render);
        });
        $('bBrk').addEventListener('change', () => { breaks = {}; render(); });
        $('bTarget').addEventListener('change', syncTarget);
        // a folder called "Zene"/"Music" is a good first guess
        const opts = [...$('bMusicFolder').options];
        const mf = opts.find(o => /^(zene|music)$/i.test(o.textContent)) || opts.find(o => o.value && /zene|music/i.test(o.textContent));
        if (mf) $('bMusicFolder').value = mf.value;
        $('bSave').addEventListener('click', save);
        syncTarget();
        render();
    });
})();
