// School calendar page: month view, school years, day entries
(function () {
    const T = () => (appTranslations && appTranslations.calendar) || {};
    const pad = n => String(n).padStart(2, '0');
    const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    const parse = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
    const fmt = s => {
        const d = parse(s);
        return currentLang === 'hu' ? `${d.getFullYear()}.${pad(d.getMonth() + 1)}.${pad(d.getDate())}.` : s;
    };
    const SHORT = currentLang === 'hu' ? ['H', 'K', 'Sze', 'Cs', 'P', 'Szo', 'V']
                                       : ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

    let year, month, data = null;

    async function api(url, method, body) {
        const r = await fetch(url, {
            method: method || 'GET',
            headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
            body: body ? JSON.stringify(body) : undefined
        });
        const j = await r.json().catch(() => ({}));
        if (!r.ok || j.success === false) throw new Error(j.error || ('HTTP ' + r.status));
        return j;
    }

    function dayClass(dateStr, plan) {
        if (plan.silent) return plan.reason === 'holiday' ? 'd-holiday' : 'd-outside';
        if (plan.reason === 'workday') return 'd-workday';
        if (plan.reason === 'other_list') return 'd-other';
        return parse(dateStr).getDay() % 6 === 0 ? 'd-weekend' : 'd-normal';
    }

    function dayLabel(plan) {
        const t = T();
        if (plan.reason === 'outside_year') return '';
        if (plan.reason === 'other_list') return plan.note || plan.list_name || t.other_list;
        if (plan.reason === 'workday') return plan.note || t.workday;
        return plan.note || '';
    }

    async function load() {
        const first = new Date(year, month, 1);
        const start = new Date(first);
        start.setDate(1 - ((first.getDay() + 6) % 7));          // Monday before
        const last = new Date(year, month + 1, 0);
        const end = new Date(last);
        end.setDate(last.getDate() + (6 - ((last.getDay() + 6) % 7)));  // Sunday after
        try {
            data = await api(`/calendar/data?from=${iso(start)}&to=${iso(end)}`);
        } catch (e) { showMessageModal('', e.message); return; }
        render(start, end);
    }
    window.reloadCalendar = load;

    function render(start, end) {
        const t = T();
        document.getElementById('calTitle').textContent =
            currentLang === 'hu' ? `${year}. ${(t.months || [])[month] || month + 1}`
                                 : `${(t.months || [])[month] || month + 1} ${year}`;
        const grid = document.getElementById('calGrid');
        grid.innerHTML = '';
        SHORT.forEach(n => {
            const h = document.createElement('div');
            h.className = 'cal-dow';
            h.textContent = n;
            grid.appendChild(h);
        });
        for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
            const ds = iso(d);
            const plan = data.days[ds] || {};
            const cell = document.createElement('button');
            cell.type = 'button';
            cell.className = 'btn cal-day ' + dayClass(ds, plan) +
                (d.getMonth() !== month ? ' other-month' : '') +
                (ds === data.today ? ' is-today' : '') +
                (plan.overridden ? ' overridden' : '');
            const num = document.createElement('span');
            num.className = 'cal-num';
            num.textContent = d.getDate();
            const lab = document.createElement('span');
            lab.className = 'cal-label';
            lab.textContent = plan.overridden ? (t.play_anyway_on || '') : dayLabel(plan);
            cell.append(num, lab);
            cell.title = lab.textContent;
            cell.addEventListener('click', () => openDay(ds));
            grid.appendChild(cell);
        }
        renderYears();
    }

    function renderYears() {
        const t = T();
        const box = document.getElementById('yearList');
        box.innerHTML = '';
        (data.years || []).forEach(y => {
            const row = document.createElement('div');
            row.className = 'year-row';
            const txt = document.createElement('span');
            txt.textContent = `${fmt(y.start)} – ${fmt(y.end)}`;
            const del = document.createElement('button');
            del.type = 'button';
            del.className = 'action-btn delete';
            del.title = t.delete || 'Delete';
            del.innerHTML = '<i class="fas fa-trash"></i>';
            del.addEventListener('click', async () => {
                if (!confirm(t.delete_year_confirm || 'Delete?')) return;
                try { await api(`/calendar/years/${y.id}`, 'DELETE'); } catch (e) { showMessageModal('', e.message); }
                refreshAll();
            });
            row.append(txt, del);
            box.appendChild(row);
        });
        document.getElementById('yearHelp').textContent = (data.years || []).length ? t.year_help : t.no_year_help;
        // Suggest a school year in the form: the current one if today is not
        // covered yet, otherwise the one after the last
        const ys = document.getElementById('yearStart'), ye = document.getElementById('yearEnd');
        const today = data.today;
        const covered = (data.years || []).some(y => y.start <= today && today <= y.end);
        const lastEnd = (data.years || []).map(y => y.end).sort().pop();
        const now = new Date();
        let sy = now.getMonth() >= 6 ? now.getFullYear() : now.getFullYear() - 1;  // from July: the coming year
        if (covered && lastEnd) sy = parse(lastEnd).getFullYear();
        ys.value = `${sy}-09-01`;
        ye.value = `${sy + 1}-06-20`;
    }

    function refreshAll() {
        load();
        if (window.updateStatusBar) window.updateStatusBar();
    }

    // ---------------------------------------------------------- day window
    function entriesOn(ds) {
        return (data.entries || []).filter(e => e.start <= ds && ds <= e.end);
    }

    function kindText(kind) {
        const t = T();
        return { holiday: t.holiday, workday: t.workday, other_list: t.other_list }[kind] || kind;
    }

    function openDay(ds) {
        const t = T();
        const plan = (data.days || {})[ds] || {};
        document.getElementById('entryModalTitle').textContent =
            fmt(ds) + ' ' + (((appTranslations.days_list || {})[['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'][(parse(ds).getDay() + 6) % 7]]) || '');
        document.getElementById('dayInfo').textContent = plan.silent ? (t.silent || '')
            : (t.plays || '{list}').replace('{list}', plan.list_name || '');
        const box = document.getElementById('dayEntries');
        box.innerHTML = '';
        const list = entriesOn(ds);
        if (!list.length) {
            const p = document.createElement('p');
            p.className = 'kind-help';
            p.textContent = t.no_entries || '';
            box.appendChild(p);
        }
        list.forEach(e => {
            const row = document.createElement('div');
            row.className = 'entry-row';
            const txt = document.createElement('span');
            const range = e.start === e.end ? fmt(e.start) : `${fmt(e.start)} – ${fmt(e.end)}`;
            txt.textContent = `${kindText(e.kind)}: ${e.note || ''} (${range})` + (e.auto ? ` · ${t.auto}` : '');
            const edit = document.createElement('button');
            edit.type = 'button';
            edit.className = 'action-btn';
            edit.title = t.edit || 'Edit';
            edit.innerHTML = '<i class="fas fa-pen"></i>';
            edit.addEventListener('click', () => fillForm(e));
            const del = document.createElement('button');
            del.type = 'button';
            del.className = 'action-btn delete';
            del.title = t.delete || 'Delete';
            del.innerHTML = '<i class="fas fa-trash"></i>';
            del.addEventListener('click', async () => {
                if (!confirm(t.delete_confirm || 'Delete?')) return;
                try { await api(`/calendar/entries/${e.id}`, 'DELETE'); } catch (err) { showMessageModal('', err.message); }
                closeModal();
                refreshAll();
            });
            row.append(txt, edit, del);
            box.appendChild(row);
        });
        const weekend = parse(ds).getDay() % 6 === 0;
        fillForm({ kind: weekend ? 'workday' : 'holiday', start: ds, end: ds, note: '', weekday: 0, list_id: null });
        document.getElementById('entryModal').style.display = 'flex';
    }

    function fillForm(e) {
        const t = T();
        document.getElementById('entryFormTitle').textContent = e.id ? t.edit_entry : t.new_entry;
        document.getElementById('entryId').value = e.id || '';
        (document.querySelector(`input[name="entryKind"][value="${e.kind}"]`) || {}).checked = true;
        document.getElementById('entryStart').value = e.start;
        document.getElementById('entryEnd').value = e.end;
        document.getElementById('entryNote').value = e.note || '';
        document.getElementById('entryWeekday').value = String(e.weekday || 0);
        const sel = document.getElementById('entryList');
        sel.innerHTML = '';
        (data.lists || []).forEach(l => {
            const o = document.createElement('option');
            o.value = l.id;
            o.textContent = l.name;
            sel.appendChild(o);
        });
        const nonActive = (data.lists || []).find(l => !l.is_active);
        sel.value = e.list_id || (nonActive ? nonActive.id : (data.lists[0] || {}).id);
        syncKind();
    }

    function syncKind() {
        const kind = (document.querySelector('input[name="entryKind"]:checked') || {}).value;
        document.getElementById('entryWeekdayRow').hidden = kind !== 'workday';
        document.getElementById('entryListRow').hidden = kind !== 'other_list';
    }

    function closeModal() {
        document.getElementById('entryModal').style.display = 'none';
    }

    async function saveEntry() {
        const id = document.getElementById('entryId').value;
        const body = {
            id: id ? parseInt(id, 10) : null,
            kind: (document.querySelector('input[name="entryKind"]:checked') || {}).value,
            start: document.getElementById('entryStart').value,
            end: document.getElementById('entryEnd').value || document.getElementById('entryStart').value,
            note: document.getElementById('entryNote').value,
            weekday: parseInt(document.getElementById('entryWeekday').value, 10),
            list_id: parseInt(document.getElementById('entryList').value, 10)
        };
        try { await api('/calendar/entries', 'POST', body); }
        catch (e) { showMessageModal('', e.message); return; }
        closeModal();
        refreshAll();
    }

    async function addYear() {
        const t = T();
        const start = document.getElementById('yearStart').value, end = document.getElementById('yearEnd').value;
        const today = data.today;
        const covered = (data.years || []).some(y => y.start <= today && today <= y.end);
        // Adding a later year while today is not in any school year silences today
        if (!covered && start > today && !confirm((t.today_outside_confirm || '{d}').replace('{d}', fmt(today)))) return;
        try {
            const r = await api('/calendar/years', 'POST', {
                start: document.getElementById('yearStart').value,
                end: document.getElementById('yearEnd').value,
                holidays: document.getElementById('yearHolidays').checked
            });
            if (r.holidays_added) showMessageModal('', (t.holidays_added || '{n}').replace('{n}', r.holidays_added));
            refreshAll();
        } catch (e) { showMessageModal('', e.message); }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!document.getElementById('calGrid')) return;
        const now = new Date();
        year = now.getFullYear();
        month = now.getMonth();
        const step = n => { month += n; if (month < 0) { month = 11; year--; } if (month > 11) { month = 0; year++; } load(); };
        document.getElementById('calPrev').addEventListener('click', () => step(-1));
        document.getElementById('calNext').addEventListener('click', () => step(1));
        document.getElementById('calToday').addEventListener('click', () => { year = now.getFullYear(); month = now.getMonth(); load(); });
        document.getElementById('calNew').addEventListener('click', () => openDay(iso(new Date())));
        document.getElementById('entrySave').addEventListener('click', saveEntry);
        document.getElementById('entryCancel').addEventListener('click', closeModal);
        document.querySelectorAll('input[name="entryKind"]').forEach(r => r.addEventListener('change', syncKind));
        document.getElementById('entryStart').addEventListener('change', () => {
            const s = document.getElementById('entryStart').value, e = document.getElementById('entryEnd');
            if (!e.value || e.value < s) e.value = s;
        });
        document.getElementById('addYearBtn').addEventListener('click', addYear);
        load();
    });
})();
