// If the login has expired, the server answers API calls with 401:
// send the user back to the login page instead of showing a confusing error.
(function () {
    const originalFetch = window.fetch;
    window.fetch = async function (...args) {
        const response = await originalFetch.apply(this, args);
        // Not on the login page itself, otherwise it would reload forever
        if (response.status === 401 && window.location.pathname !== '/login') {
            window.location.href = '/login';
        }
        return response;
    };
})();

// Store uploaded files - declared in base.html template
// let uploadedFiles = []; // Removed - declared in template
let activeListId = null;
let currentSchedules = [];

// Load schedule lists
async function loadScheduleLists() {
    console.log('Loading schedule lists...');
    try {
        const response = await fetch('/schedule_lists');
        console.log('Schedule lists response status:', response.status);
        
        const lists = await response.json();
        console.log('Schedule lists data:', lists);
        
        const tabsContainer = document.getElementById('scheduleListTabs');
        if (!tabsContainer) {
            console.log('scheduleListTabs element not found');
            return;
        }
        
        tabsContainer.innerHTML = '';
        
        // First, remove active class from all existing tabs to prevent conflicts
        const existingTabs = document.querySelectorAll('.schedule-list-tabs .tab');
        existingTabs.forEach(tab => tab.classList.remove('active'));
        
        lists.forEach(list => {
            const tab = document.createElement('div');
            // Start with basic tab class
            tab.className = 'tab';
            tab.onclick = () => activateList(list.id);
            
            if (list.is_active) {
                activeListId = list.id;
                // Add active class to the server-determined active list
                tab.classList.add('active');
                console.log('Marked schedule list tab as active:', list.name);
            }
            
            tab.innerHTML = `
                <span class="tab-name" id="tab-name-${list.id}">${list.name}</span>
                <input type="text" class="tab-name-edit" id="tab-edit-${list.id}" value="${list.name}" style="display:none;" />
                <button class="tab-action" onclick="event.stopPropagation(); startRenameList(${list.id})" title="${appTranslations.schedule_lists?.rename || 'Rename'}">
                    <i class="fas fa-edit"></i>
                </button>
                <button class="tab-action" onclick="event.stopPropagation(); deleteList(${list.id})" title="${appTranslations.schedule_lists?.delete_list || 'Delete'}">
                    <i class="fas fa-times"></i>
                </button>
            `;
            tabsContainer.appendChild(tab);
        });
        
        // Add new list button
        const newTabBtn = document.createElement('div');
        newTabBtn.className = 'tab new-tab';
        newTabBtn.onclick = createNewList;
        newTabBtn.innerHTML = `<i class="fas fa-plus"></i> ${appTranslations.schedule_lists?.new_list || 'New List'}`;
        tabsContainer.appendChild(newTabBtn);
        
        console.log('Schedule lists loaded, activeListId:', activeListId);
        
    } catch (error) {
        console.error('Error loading schedule lists:', error);
    }
}

async function createNewList() {
    const name = prompt(appTranslations.schedule_lists?.name_prompt || 'Enter list name:', '');
    if (!name) return;
    
    try {
        const response = await fetch('/schedule_lists', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name })
        });
        const data = await response.json();
        if (data.success) {
            loadScheduleLists();
        }
    } catch (error) {
        console.error('Error creating list:', error);
        showMessageModal('Error', 'Failed to create list');
    }
}

async function activateList(listId) {
    try {
        const response = await fetch(`/schedule_lists/${listId}/activate`, {
            method: 'POST'
        });
        const data = await response.json();
        if (data.success) {
            activeListId = listId;
            // Ensure only one schedule list tab is active
            ensureOnlyOneScheduleListTabActive(listId);
            loadScheduleLists();
            loadSchedules();
        }
    } catch (error) {
        console.error('Error activating list:', error);
        showMessageModal('Error', 'Failed to activate list');
    }
}

// Ensure only one schedule list tab is active at a time
function ensureOnlyOneScheduleListTabActive(activeId = null) {
    const allTabs = document.querySelectorAll('.schedule-list-tabs .tab:not(.new-tab)');
    
    // Remove active class from all tabs first
    allTabs.forEach(tab => {
        tab.classList.remove('active');
    });
    
    // If activeId is provided, find and activate that specific tab
    if (activeId) {
        const activeTab = Array.from(allTabs).find(tab => {
            const onclickAttr = tab.getAttribute('onclick');
            return onclickAttr && onclickAttr.includes(`activateList(${activeId})`);
        });
        
        if (activeTab) {
            activeTab.classList.add('active');
        }
    } else if (activeListId) {
        // If no activeId provided but we have a global activeListId, use that
        const activeTab = Array.from(allTabs).find(tab => {
            const onclickAttr = tab.getAttribute('onclick');
            return onclickAttr && onclickAttr.includes(`activateList(${activeListId})`);
        });
        
        if (activeTab) {
            activeTab.classList.add('active');
        }
    }
}

function startRenameList(listId) {
    const nameSpan = document.getElementById(`tab-name-${listId}`);
    const editInput = document.getElementById(`tab-edit-${listId}`);
    
    if (!nameSpan || !editInput) return;
    
    // Show input, hide span
    nameSpan.style.display = 'none';
    editInput.style.display = 'inline-block';
    editInput.focus();
    editInput.select();
    
    // Handle save on Enter or blur
    const saveRename = async () => {
        const newName = editInput.value.trim();
        if (!newName) {
            loadScheduleLists(); // Reset if empty
            return;
        }
        
        try {
            const response = await fetch(`/schedule_lists/${listId}/rename`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: newName })
            });
            const data = await response.json();
            if (data.success) {
                loadScheduleLists();
            }
        } catch (error) {
            console.error('Error renaming list:', error);
            showMessageModal('Error', 'Failed to rename list');
        }
    };
    
    editInput.onkeydown = (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            saveRename();
        } else if (e.key === 'Escape') {
            loadScheduleLists(); // Cancel
        }
    };
    
    editInput.onblur = saveRename;
}

function deleteList(listId) {
    showDeleteListModal(listId);
}

// Upload audio file
async function uploadFile() {
    const fileInput = document.getElementById('audioFile');
    const file = fileInput.files[0];
    
    if (!file) {
        showMessageModal(appTranslations && appTranslations.modals && appTranslations.modals.info && appTranslations.modals.info.title ? appTranslations.modals.info.title : 'Info', 'Please select a file first');
        return;
    }

    const formData = new FormData();
    formData.append('audio', file);

    try {
        const response = await fetch('/upload', {
            method: 'POST',
            body: formData
        });
        
        const data = await response.json();
        
        if (data.success) {
            showMessageModal(appTranslations && appTranslations.modals && appTranslations.modals.info && appTranslations.modals.info.title ? appTranslations.modals.info.title : 'Info', 'File uploaded successfully!');
            // Reload the page to refresh the file list after a short delay so the user can see the modal
            setTimeout(() => window.location.reload(), 800);
        } else {
            showMessageModal('Error', 'Error uploading file: ' + data.error);
        }
    } catch (error) {
        showMessageModal('Error', 'Error uploading file: ' + error);
    }
}

// Update file select dropdown
function updateFileSelect() {
    const select = document.getElementById('fileSelect');
    if (!select) return;
    
    // Keep the default option
    select.innerHTML = '<option value="">Select File</option>';
    
    uploadedFiles.forEach(filename => {
        const option = document.createElement('option');
        option.value = filename;
        option.textContent = filename;
        select.appendChild(option);
    });
}

// Show custom modal for success/error when adding a schedule instead of alert.
// Translate a message (also the server's English error texts) by the
// "messages" table of the current language. Keys may contain {placeholders}.
function trMsg(text) {
    if (text == null) return '';
    text = String(text);
    let table = window._msgTable;
    if (!table) {
        const el = document.getElementById('messages-i18n');
        try { table = JSON.parse(el ? el.textContent : '{}') || {}; } catch (e) { table = {}; }
        window._msgTable = table;
        window._msgPatterns = Object.keys(table).filter(k => k.includes('{')).map(k => {
            const names = [];
            const re = new RegExp('^' + k.replace(/[.*+?^$()|[\]\\]/g, '\\$&')
                .replace(/\{(\w+)\}/g, (m, n) => { names.push(n); return '(.+?)'; }) + '$');
            return { re, names, out: table[k] };
        });
    }
    if (table[text]) return table[text];
    for (const p of window._msgPatterns) {
        const m = p.re.exec(text);
        if (!m) continue;
        let out = p.out;
        p.names.forEach((n, i) => { out = out.split('{' + n + '}').join(trMsg(m[i + 1])); });
        return out;
    }
    return text;
}

function showMessageModal(title, message) {
    title = trMsg(title);
    message = trMsg(message);
    // The message window exists only on the main page; elsewhere use a plain alert
    if (!document.getElementById('messageModal')) { alert(message); return; }
    document.getElementById('messageModalTitle').textContent = title;
    document.getElementById('messageModalText').textContent = message;
    document.getElementById('messageModal').style.display = 'flex';
}
function hideMessageModal() {
    document.getElementById('messageModal').style.display = 'none';
}

// Audio preview functionality
let audioPlayer = null;

function playSelectedFile() {
    const selectedFile = document.getElementById('fileSelect').value;
    const playButton = document.querySelector('.file-select-group .action-btn');
    
    if (!selectedFile) {
        showMessageModal('Error', 'Please select an audio file first');
        return;
    }

    if (audioPlayer && !audioPlayer.paused) {
        // If audio is playing, stop it
        audioPlayer.pause();
        audioPlayer.currentTime = 0;
        playButton.innerHTML = '<i class="fas fa-play"></i>';
        playButton.dataset.tip = appTranslations.play_now?.preview || 'Play';
    } else {
        // If no audio is playing, start playing
        if (!audioPlayer) {
            audioPlayer = new Audio();
            audioPlayer.onended = () => {
                playButton.innerHTML = '<i class="fas fa-play"></i>';
                playButton.dataset.tip = appTranslations.play_now?.preview || 'Play';
            };
            audioPlayer.onerror = (error) => {
                console.error('Audio error:', error);
                showMessageModal('Error', 'Failed to load audio file');
                playButton.innerHTML = '<i class="fas fa-play"></i>';
                playButton.dataset.tip = appTranslations.play_now?.preview || 'Play';
            };
        }
        
        const audioUrl = `/audio/${selectedFile}`;
        console.log('Attempting to play audio:', audioUrl);
        audioPlayer.src = audioUrl;
        audioPlayer.play()
            .then(() => {
                console.log('Audio playback started successfully');
                playButton.innerHTML = '<i class="fas fa-stop"></i>';
                playButton.dataset.tip = appTranslations.schedule?.preview_stop || 'Stop';
            })
            .catch((error) => {
                console.error('Error playing audio:', error);
                showMessageModal('Error', `Failed to play audio file: ${error.message}`);
                playButton.innerHTML = '<i class="fas fa-play"></i>';
                playButton.dataset.tip = appTranslations.play_now?.preview || 'Play';
            });
    }
}

// Add new schedule
async function addSchedule() {
    const filename = document.getElementById('fileSelect').value;
    const time = document.getElementById('timeInput').value;
    const dayCheckboxes = document.querySelectorAll('#schedulesTab input[type="checkbox"][name="days"]');
    
    if (!filename) {
        showMessageModal('Error', 'Please upload and select an audio file');
        return;
    }
    
    if (!time) {
        showMessageModal('Error', 'Please select a time');
        return;
    }
    
    const selectedDays = [];
    dayCheckboxes.forEach(checkbox => {
        if (checkbox.checked) {
            selectedDays.push(parseInt(checkbox.value));
        }
    });

    const once = isOnceSelected('scheduleRepeat');
    const runDate = once ? document.getElementById('dateInput').value : null;
    if (once) {
        const err = checkOnceDate(runDate, time);
        if (err) { showMessageModal('', err); return; }
    } else if (selectedDays.length === 0) {
        showMessageModal('Error', 'Please select at least one day');
        return;
    }

    try {
        const response = await fetch('/schedule', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                filename: filename,
                label: (document.getElementById('labelInput') || {}).value || '',
                kind: (document.querySelector('input[name="scheduleKind"]:checked') || {}).value || 'bell',
                schedule: [once ? { date: runDate, time: time } : {
                    days: selectedDays,
                    time: time
                }]
            })
        });
        
        const data = await response.json();
        
        if (data.success) {
            showMessageModal('Success', 'Schedule added successfully!');
            loadSchedules();
            // Clear the form
            document.getElementById('fileSelect').value = '';
            document.getElementById('timeInput').value = '';
            if (document.getElementById('labelInput')) document.getElementById('labelInput').value = '';
            dayCheckboxes.forEach(checkbox => checkbox.checked = false);
            syncWorkdayBoxes();
        } else {
            showMessageModal('Error', 'Error adding schedule: ' + data.error);
        }
    } catch (error) {
        showMessageModal('Error', 'Error adding schedule: ' + error);
    }
}

// Delete confirmation modal
let pendingDeleteId = null;
let pendingDeleteType = null; // 'schedule' or 'list'

function showDeleteModal(id) {
    pendingDeleteId = id;
    pendingDeleteType = 'schedule';
    document.getElementById('deleteModal').style.display = 'flex';
}

function showDeleteListModal(id) {
    pendingDeleteId = id;
    pendingDeleteType = 'list';
    document.getElementById('deleteModal').style.display = 'flex';
}

function hideDeleteModal() {
    pendingDeleteId = null;
    pendingDeleteType = null;
    document.getElementById('deleteModal').style.display = 'none';
}

async function confirmDelete() {
    if (!pendingDeleteId || !pendingDeleteType) return;
    
    try {
        let response;
        if (pendingDeleteType === 'schedule') {
            response = await fetch(`/delete_schedule/${pendingDeleteId}`, {
                method: 'DELETE'
            });
            const data = await response.json();
            if (data.success) {
                loadSchedules();
                // Also reload playlist schedules if we're on the playlists tab
                const playlistsTab = document.getElementById('playlistsTab');
                if (playlistsTab && playlistsTab.classList.contains('active')) {
                    loadPlaylistSchedules();
                }
            } else {
                showMessageModal('Error', 'Error deleting schedule');
            }
        } else if (pendingDeleteType === 'list') {
            response = await fetch(`/schedule_lists/${pendingDeleteId}`, {
                method: 'DELETE'
            });
            const data = await response.json();
            if (data.success) {
                loadScheduleLists();
                loadSchedules();
                // Also reload playlist schedules
                loadPlaylistSchedules();
            } else if (data.error) {
                showMessageModal('Error', data.error);
            }
        }
    } catch (error) {
        console.error('Error:', error);
        showMessageModal('Error', 'Error deleting item');
    }
    hideDeleteModal();
}

// Toggle mute/unmute
async function toggleMute(id) {
    try {
        const response = await fetch(`/toggle_mute/${id}`, {
            method: 'POST'
        });
        const data = await response.json();
        if (data.success) {
            loadSchedules();
            // Also refresh playlist schedules if we're on the playlists tab
            const playlistsTab = document.getElementById('playlistsTab');
            if (playlistsTab && playlistsTab.classList.contains('active')) {
                loadPlaylistSchedules();
            }
        } else {
            showMessageModal('Error', 'Error toggling mute status');
        }
    } catch (error) {
        console.error('Error:', error);
        showMessageModal('Error', 'Error toggling mute status');
    }
}

// Volume control: slider, -/+ buttons (1% steps) and a number field.
// All three show the same value; saving waits until the user stops
// clicking for a moment, so pressing + five times saves only once.
const volumeSaveTimers = {};

function clampVolume(value) {
    const n = Math.round(Number(value));
    if (!Number.isFinite(n)) return null;
    return Math.min(100, Math.max(0, n));
}

function setVolumeUI(id, value) {
    const v = clampVolume(value);
    if (v === null) return;
    const slider = document.getElementById(`volume-${id}`);
    const num = document.getElementById(`volume-num-${id}`);
    if (slider) { slider.value = v; slider.title = `${v}%`; }
    if (num && Number(num.value) !== v) num.value = v;
}

function stepVolume(id, delta) {
    const slider = document.getElementById(`volume-${id}`);
    if (!slider) return;
    setVolumeUI(id, Number(slider.value) + delta);
    queueVolumeSave(id);
}

function queueVolumeSave(id) {
    clearTimeout(volumeSaveTimers[id]);
    volumeSaveTimers[id] = setTimeout(() => {
        const slider = document.getElementById(`volume-${id}`);
        if (slider) updateVolume(id, slider.value);
    }, 600);
}

// Update schedule volume
async function updateVolume(id, value) {
    try {
        const volume = parseFloat(value) / 100.0; // Convert percentage to 0.0-1.0
        const response = await fetch(`/update_volume/${id}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ volume: volume })
        });
        const data = await response.json();
        if (data.success) {
            setVolumeUI(id, value);
        } else {
            showMessageModal('Error', 'Error updating volume');
        }
    } catch (error) {
        console.error('Error:', error);
        showMessageModal('Error', 'Error updating volume');
    }
}

// Load current schedules
async function loadSchedules() {
    // Keep the status bar's "next bell" in step with the list
    if (window.updateStatusBar) window.updateStatusBar();
    console.log('Loading schedules...');
    try {
        const response = await fetch('/get_schedules');
        console.log('Schedules response status:', response.status);
        
        const schedules = await response.json();
        console.log('Schedules data:', schedules);
        
        currentSchedules = schedules;
        
        const schedulesList = document.getElementById('schedulesList');
        if (!schedulesList) {
            console.log('schedulesList element not found');
            // Not on a page with schedules table (e.g., login/settings)
            return;
        }
        
        console.log('Populating schedules table with', schedules.length, 'items');
        schedulesList.innerHTML = '';
        const weeklyRows = [], onceRows = [], expiredRows = [];
        const lessons = lessonGroups(schedules.filter(x => !x.one_off));
        let prevLesson = null;
        schedules.forEach(schedule => {
            const dayKeys = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
            const dayNames = schedule.days.map(d => appTranslations.days_list[dayKeys[d]]);
            const locale = mapLangToLocale(currentLang);
            const nextRun = schedule.expired
                ? ((appTranslations.once && appTranslations.once.expired) || 'past')
                : schedule.next_run
                ? formatDateTime24(schedule.next_run)
                : appTranslations.current_schedules.not_scheduled || 'Not scheduled';
            
            // Display filename for single files, folder name for playlists
            const kindIcon = schedule.kind === 'music' ? '🎵' : '🔔';
            const kindTitle = (appTranslations.kind && appTranslations.kind[schedule.kind]) || schedule.kind;
            const lessonNo = schedule.one_off ? undefined : lessons.get(schedule.id);
            const cs = appTranslations.current_schedules;
            const lessonTitle = lessonNo === 'break' ? (cs.break_label || 'break')
                : lessonNo !== undefined ? ((cs.lesson || '{n}. lesson').replace('{n}', lessonNo)) : '';
            const displayName = '<span class="sched-name"><span class="sched-prefix">' +
                `<span class="kind-badge" title="${kindTitle}">${kindIcon}</span></span>&nbsp;` +
                (schedule.schedule_type === 'playlist'
                    ? escapeHtml(schedule.folder_path ? schedule.folder_path.split('/').pop() + ' (' + (appTranslations.current_schedules.playlist_word || 'Playlist') + ')' : 'Playlist')
                    : escapeHtml(schedule.filename)) + '</span>' +
                (schedule.label ? `<div class="sched-label">${escapeHtml(schedule.label)}</div>` : '') +
                (schedule.missing ? `<div class="sched-missing">${escapeHtml(missingText(schedule))}</div>` : '');
            
            const muteButtonTitle = schedule.is_muted 
                ? (appTranslations.current_schedules.unmute || 'Unmute')
                : (appTranslations.current_schedules.mute || 'Mute');
            const muteButtonIcon = schedule.is_muted ? 'fa-volume-up' : 'fa-volume-mute';
            const muteButtonClass = schedule.is_muted ? 'unmute' : 'mute';
            const rowClass = (schedule.is_muted ? 'muted' : '') + (schedule.expired ? ' expired' : '') +
                             (schedule.missing && !schedule.expired ? ' missing' : '');
            
            const volumePercent = Math.round((schedule.volume || 1.0) * 100);
            
            const row = document.createElement('tr');
            row.className = rowClass;
            // the lesson number is written once, at the first row of the lesson
            // (lesson, break, or nothing: before the first / after the last lesson)
            let lessonCell = '';
            if (!schedule.one_off) {
                const key = lessonNo === undefined ? 'none' : lessonNo;
                if (key !== prevLesson) {
                    if (prevLesson !== null) row.classList.add('lesson-start');
                    if (lessonNo === 'break') lessonCell = `<span class="break-label">${escapeHtml(lessonTitle)}</span>`;
                    else if (lessonNo !== undefined) lessonCell = `<span title="${escapeHtml(lessonTitle)}">${lessonNo}.</span>`;
                }
                prevLesson = key;
            }
            row.innerHTML = `
                <td class="lesson-cell">${lessonCell}</td>
                <td>${displayName}</td>
                <td class="sched-time">${timeRange(schedule)}</td>
                <td>${schedule.one_off ? formatOnceDate(schedule.run_date) : formatDays(schedule.days)}</td>
                <td>${nextRun}</td>
                <td>
                    <div class="volume-control">
                        <button type="button" class="btn vol-step" aria-label="-1%"
                                onclick="stepVolume(${schedule.id}, -1)">−</button>
                        <input type="range" min="0" max="100" step="1" value="${volumePercent}"
                               class="volume-slider" id="volume-${schedule.id}"
                               oninput="setVolumeUI(${schedule.id}, this.value)"
                               onchange="queueVolumeSave(${schedule.id})">
                        <button type="button" class="btn vol-step" aria-label="+1%"
                                onclick="stepVolume(${schedule.id}, 1)">+</button>
                        <input type="number" min="0" max="100" step="1" value="${volumePercent}"
                               class="volume-number" id="volume-num-${schedule.id}"
                               onchange="setVolumeUI(${schedule.id}, this.value); queueVolumeSave(${schedule.id})">
                        <span class="volume-unit">%</span>
                    </div>
                </td>
                <td>
                    <button class="action-btn" title="${appTranslations.current_schedules?.edit || 'Edit'}" onclick="openEditModal(${schedule.id})">
                        <i class="fas fa-pen"></i>
                    </button>
                    <button class="action-btn ${muteButtonClass}" title="${muteButtonTitle}" onclick="toggleMute(${schedule.id})">
                        <i class="fas ${muteButtonIcon}"></i>
                    </button>
                    <button class="action-btn delete" title="${appTranslations.current_schedules.delete || 'Delete'}" onclick="showDeleteModal(${schedule.id})">
                        <i class="fas fa-trash"></i>
                    </button>
                </td>
            `;
            (schedule.one_off ? (schedule.expired ? expiredRows : onceRows) : weeklyRows).push(row);
        });
        const o = appTranslations.once || {};
        appendGroup(schedulesList, '', weeklyRows, 7);
        appendGroup(schedulesList, '📅 ' + (o.group_once || 'One-off plays'), onceRows, 7);
        appendGroup(schedulesList, o.group_expired || 'Past one-off plays', expiredRows, 7, 'expired');
    } catch (error) {
        console.error('Error loading schedules:', error);
    }
}

// Edit schedule modal logic
async function openEditModal(id) {
    const schedule = currentSchedules.find(s => s.id === id);
    if (!schedule) return;
    if (schedule.schedule_type === 'playlist' && !(playlistFolders || []).length) {
        await loadPlaylistFolders();     // folders for the folder choice
    }

    // Set hidden id
    document.getElementById('editScheduleId').value = id;

    // Set time
    const timeInput = document.getElementById('editScheduleTime');
    timeInput.value = schedule.time;
    const labelInput = document.getElementById('editLabel');
    if (labelInput) labelInput.value = schedule.label || '';

    // One-off: a date instead of week days
    document.getElementById('editDateRow').style.display = schedule.one_off ? '' : 'none';
    document.getElementById('editDaysRow').style.display = schedule.one_off ? 'none' : '';
    const editDate = document.getElementById('editScheduleDate');
    editDate.value = schedule.run_date || '';
    editDate.min = todayISO();
    document.getElementById('editModal').dataset.oneOff = schedule.one_off ? '1' : '';

    // Set days
    const dayCheckboxes = document.querySelectorAll('#editDaysCheckboxes input[type="checkbox"]:not(.workdays-cb)');
    dayCheckboxes.forEach(cb => cb.checked = false);
    schedule.days.forEach(d => {
        const cb = document.querySelector(`#editDaysCheckboxes input[type="checkbox"][value="${d}"]`);
        if (cb) cb.checked = true;
    });
    syncWorkdayBoxes();

    // Type (bell / music): only for single files, playlists are always music
    const kindRow = document.getElementById('editKindRow');
    if (kindRow) {
        kindRow.style.display = schedule.schedule_type === 'playlist' ? 'none' : '';
        const radio = document.querySelector(`input[name="editKind"][value="${schedule.kind || 'bell'}"]`);
        if (radio) radio.checked = true;
    }

    // What is played: a file, or a playlist folder with its options
    const isPl = schedule.schedule_type === 'playlist';
    document.getElementById('editFileRow').style.display = isPl ? 'none' : '';
    document.getElementById('editPlaylistRows').style.display = isPl ? '' : 'none';
    const fill = (sel, values, current, text) => {
        sel.innerHTML = '';
        const list = values.slice();
        if (current && !list.includes(current)) list.unshift(current);   // missing one stays selectable
        list.forEach(v => {
            const o = document.createElement('option');
            o.value = v; o.textContent = text ? text(v) : v; o.selected = v === current;
            sel.appendChild(o);
        });
    };
    if (isPl) {
        fill(document.getElementById('editFolder'), (playlistFolders || []).map(f => f.path), schedule.folder_path,
             v => v.split('/').pop());
        const until = schedule.stop_before !== null && schedule.stop_before !== undefined;
        document.querySelector(`input[name="editDurMode"][value="${until ? 'until' : 'fixed'}"]`).checked = true;
        document.getElementById('editStopBefore').value = until ? schedule.stop_before : 1;
        document.getElementById('editDuration').value = schedule.playlist_duration || 60;
        document.getElementById('editMaxTracks').value = schedule.max_tracks || '';
        document.getElementById('editInterval').value = schedule.track_interval ?? 1;
        document.getElementById('editShuffle').checked = !!schedule.shuffle_mode;
    } else {
        fill(document.getElementById('editFile'), (typeof uploadedFiles !== 'undefined' ? uploadedFiles : []).slice().sort(),
             schedule.filename);
    }

    // Show modal
    document.getElementById('editModal').style.display = 'flex';
}

function hideEditModal() {
    document.getElementById('editModal').style.display = 'none';
}

async function confirmEdit() {
    const id = parseInt(document.getElementById('editScheduleId').value, 10);
    const time = document.getElementById('editScheduleTime').value;
    const dayCheckboxes = document.querySelectorAll('#editDaysCheckboxes input[type="checkbox"]:not(.workdays-cb)');
    const days = [];
    dayCheckboxes.forEach(cb => { if (cb.checked) days.push(parseInt(cb.value)); });

    const oneOff = !!document.getElementById('editModal').dataset.oneOff;
    const date = oneOff ? document.getElementById('editScheduleDate').value : null;
    if (oneOff) {
        const err = checkOnceDate(date, time);
        if (err) { showMessageModal('', err); return; }
    } else if (!time || days.length === 0) {
        showMessageModal('Error', 'Please select time and at least one day');
        return;
    }

    const payload = {
        time, days, date,
        label: (document.getElementById('editLabel') || {}).value || '',
        kind: (document.querySelector('input[name="editKind"]:checked') || {}).value
    };
    const sched = currentSchedules.find(s => s.id === id) || {};
    if (sched.schedule_type === 'playlist') {
        const until = (document.querySelector('input[name="editDurMode"]:checked') || {}).value === 'until';
        Object.assign(payload, {
            folder_path: document.getElementById('editFolder').value,
            stop_before: until ? parseInt(document.getElementById('editStopBefore').value || '0') : null,
            playlist_duration: parseInt(document.getElementById('editDuration').value || '60'),
            max_tracks: document.getElementById('editMaxTracks').value || null,
            track_interval: document.getElementById('editInterval').value || 1,
            shuffle_mode: document.getElementById('editShuffle').checked
        });
    } else {
        payload.filename = document.getElementById('editFile').value;
    }
    try {
        const resp = await fetch(`/update_schedule/${id}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await resp.json();
        if (data.success) {
            hideEditModal();
            loadSchedules();
            if (document.getElementById('playlistsTab')?.classList.contains('active')) loadPlaylistSchedules();
        } else {
            showMessageModal('Error', trMsg(data.error || 'Failed to update schedule'));
        }
    } catch (e) {
        console.error(e);
        showMessageModal('Error', 'Failed to update schedule');
    }
}

// Language menu toggle
function toggleLanguageMenu() {
    const menu = document.getElementById('languageMenu');
    menu.classList.toggle('show');
}

// Handle clicking outside language menu
document.addEventListener('click', function(event) {
    const menu = document.getElementById('languageMenu');
    const langBtn = document.querySelector('.lang-btn');
    if (!menu.contains(event.target) && !langBtn.contains(event.target)) {
        menu.classList.remove('show');
    }
});

// Change language
async function changeLanguage(lang) {
    try {
        const response = await fetch(`/set-language/${lang}`, {
            method: 'GET',
            credentials: 'same-origin'
        });
        const data = await response.json();
        if (data && data.success) {
            // Close menu and reload
            const menu = document.getElementById('languageMenu');
            if (menu) menu.classList.remove('show');
            window.location.reload();
            return false;
        } else {
            showMessageModal('Error', 'Failed to change language');
            return false;
        }
    } catch (error) {
        console.error('Error changing language:', error);
        showMessageModal('Error', 'Failed to change language');
        return false;
    }
}

// Modal event listeners and initialization
document.addEventListener('DOMContentLoaded', () => {
    console.log('DOM Content Loaded - Starting initialization');
    console.log('appTranslations:', appTranslations);
    console.log('uploadedFiles:', uploadedFiles);
    
    try {
        // Initialize tab states - ensure only one main tab is active
        initializeTabStates();
        
        // Initialize modal buttons
        const confirmDeleteBtn = document.getElementById('confirmDeleteBtn');
        const cancelDeleteBtn = document.getElementById('cancelDeleteBtn');
        const closeMessageModalBtn = document.getElementById('closeMessageModalBtn');
        const confirmEditBtn = document.getElementById('confirmEditBtn');
        const cancelEditBtn = document.getElementById('cancelEditBtn');
        
        if (confirmDeleteBtn) confirmDeleteBtn.onclick = confirmDelete;
        if (cancelDeleteBtn) cancelDeleteBtn.onclick = hideDeleteModal;
        if (closeMessageModalBtn) closeMessageModalBtn.onclick = hideMessageModal;
        if (confirmEditBtn) confirmEditBtn.onclick = confirmEdit;
        if (cancelEditBtn) cancelEditBtn.onclick = hideEditModal;
        
        console.log('Modal buttons initialized');
        
        // Initialize clock
        startRealtimeClock();
        console.log('Clock started');
        
        // Load initial data (not on the login page: there is nothing to load yet)
        if (window.location.pathname !== '/login') {
            console.log('Loading schedule lists...');
            loadScheduleLists();
            console.log('Loading schedules...');
            loadSchedules();
        }
        
        // Initialize playlist folder selection
        const folderSelect = document.getElementById('folderSelect');
        if (folderSelect) {
            console.log('Playlist folder select found, adding event listener');
            folderSelect.addEventListener('change', function() {
                const selectedPath = this.value;
                const preview = document.getElementById('folderPreview');
                
                if (!selectedPath || !preview) {
                    if (preview) preview.classList.remove('show');
                    return;
                }
                
                const folder = playlistFolders.find(f => f.path === selectedPath);
                if (folder) {
                    const folderPreviewText = appTranslations.playlist?.folder_preview || 'Audio files:';
                    preview.innerHTML = `
                        <div class="folder-info">
                            <strong>${folder.name}</strong> - ${folder.file_count} audio files
                        </div>
                        <div class="folder-files">
                            <strong>${folderPreviewText}</strong>
                            <ul>
                                ${folder.files.map(file => `<li>${file}</li>`).join('')}
                                ${folder.file_count > 5 ? `<li><em>... and ${folder.file_count - 5} more</em></li>` : ''}
                            </ul>
                        </div>
                    `;
                    preview.classList.add('show');
                }
            });
        }
        
        console.log('Initialization completed successfully');
    } catch (error) {
        console.error('Error during initialization:', error);
    }
});

// Initialize tab states to ensure only proper tabs are active
function initializeTabStates() {
    console.log('Initializing tab states...');
    
    // For main tabs, ensure HTML template state is respected
    const schedulesBtn = document.getElementById('schedulesTabBtn');
    const playlistsBtn = document.getElementById('playlistsTabBtn');
    const schedulesTab = document.getElementById('schedulesTab');
    const playlistsTab = document.getElementById('playlistsTab');
    
    // Force reset all main tabs first
    if (schedulesBtn) schedulesBtn.classList.remove('active');
    if (playlistsBtn) playlistsBtn.classList.remove('active');
    if (schedulesTab) schedulesTab.classList.remove('active');
    if (playlistsTab) playlistsTab.classList.remove('active');
    
    // Activate only schedules tab (default)
    if (schedulesBtn) {
        schedulesBtn.classList.add('active');
        console.log('Activated schedules button');
    }
    
    if (schedulesTab) {
        schedulesTab.classList.add('active');
        console.log('Activated schedules tab');
    }
    
    console.log('Main tab states initialized - only schedules should be active');
}

// Realtime clock updater
function startRealtimeClock() {
    const el = document.getElementById('realtimeClock');
    if (!el) return;
    const update = () => {
        try {
            const now = new Date();
            const locale = mapLangToLocale(currentLang);
            const time = now.toLocaleTimeString(locale, { hour12: false });
            el.textContent = time;
            el.title = now.toLocaleString(locale, { hour12: false });
        } catch (e) {
            // Fallback
            el.textContent = new Date().toISOString().slice(11, 19);
        }
    };
    update();
    setInterval(update, 1000);
}

// Map app language code to full locale
// Date and time always in 24-hour form, independent of the computer's
// locale: "2026.12.14. 07:17" (Hungarian) or "2026-12-14 07:17" (English).
function formatDateTime24(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso || '');
    if (!m) return iso || '';
    const [, y, mo, d, h, mi] = m;
    return (currentLang === 'hu' ? `${y}.${mo}.${d}.` : `${y}-${mo}-${d}`) + ` ${h}:${mi}`;
}

function mapLangToLocale(lang) {
    switch (lang) {
        case 'hu': return 'hu-HU';
        case 'en':
        default: return 'en-US';
    }
}

// Tab switching functionality
function showTab(tabName) {
    console.log('Switching to tab:', tabName);
    
    // Hide all tabs
    const tabs = document.querySelectorAll('.tab-content');
    tabs.forEach(tab => {
        tab.classList.remove('active');
        console.log('Removed active from tab content:', tab.id);
    });
    
    // Remove active class from all main tab buttons
    const buttons = document.querySelectorAll('.tab-button');
    buttons.forEach(btn => {
        btn.classList.remove('active');
        console.log('Removed active from button:', btn.id);
    });
    
    // Show selected tab
    const selectedTab = document.getElementById(tabName + 'Tab');
    const selectedButton = document.getElementById(tabName + 'TabBtn');
    
    if (selectedTab) {
        selectedTab.classList.add('active');
        console.log('Activated tab:', tabName + 'Tab');
    } else {
        console.log('Tab not found:', tabName + 'Tab');
    }
    
    if (selectedButton) {
        selectedButton.classList.add('active');
        console.log('Activated button:', tabName + 'TabBtn');
    } else {
        console.log('Button not found:', tabName + 'TabBtn');
    }
    
    // Load data for the selected tab
    if (tabName === 'playlists') {
        console.log('Loading playlist data...');
        loadPlaylistFolders();
        loadPlaylistSchedules();
    } else if (tabName === 'schedules') {
        console.log('Loading schedules data...');
        loadSchedules();
    }
}

// Playlist functionality
let playlistFolders = [];

async function loadPlaylistFolders() {
    console.log('Loading playlist folders...');
    try {
        const response = await fetch('/get_playlist_folders');
        console.log('Playlist folders response status:', response.status);
        
        playlistFolders = await response.json();
        console.log('Playlist folders data:', playlistFolders);
        
        const folderSelect = document.getElementById('folderSelect');
        if (!folderSelect) {
            console.log('folderSelect element not found');
            return;
        }
        
        folderSelect.innerHTML = `<option value="">${appTranslations.playlist?.select_folder || 'Select a playlist folder'}</option>`;
        
        if (playlistFolders.length === 0) {
            const option = document.createElement('option');
            option.value = '';
            option.textContent = appTranslations.playlist?.no_folders || 'No playlist folders found';
            option.disabled = true;
            folderSelect.appendChild(option);
        } else {
            playlistFolders.forEach(folder => {
                const option = document.createElement('option');
                option.value = folder.path;
                option.textContent = `${folder.name} (${folder.file_count} files)`;
                folderSelect.appendChild(option);
            });
        }
        
    } catch (error) {
        console.error('Error loading playlist folders:', error);
    }
}

async function addPlaylistSchedule() {
    const folderPath = document.getElementById('folderSelect').value;
    const time = document.getElementById('playlistTimeInput').value;
    const untilBell = (document.querySelector('input[name="plDurMode"]:checked') || {}).value !== 'fixed';
    const duration = document.getElementById('playlistDuration').value;
    const stopBefore = document.getElementById('playlistStopBefore').value;
    const maxTracks = document.getElementById('maxTracks').value;
    const trackInterval = document.getElementById('trackInterval').value;
    const shuffleMode = document.getElementById('shuffleMode').checked;
    
    if (!folderPath || !time) {
        const errorMsg = appTranslations.playlist?.select_folder_time_error || 'Please select a folder and time';
        showMessageModal('Error', errorMsg);
        return;
    }
    
    // Get selected days
    const dayCheckboxes = document.querySelectorAll('input[name="playlist_days"]:checked');
    const days = Array.from(dayCheckboxes).map(cb => parseInt(cb.value));
    const plOnce = isOnceSelected('playlistRepeat');
    const plDate = plOnce ? document.getElementById('playlistDateInput').value : null;
    if (plOnce) {
        const err = checkOnceDate(plDate, time);
        if (err) { showMessageModal('', err); return; }
    } else if (days.length === 0) {
        const errorMsg = appTranslations.playlist?.select_days_error || 'Please select at least one day';
        showMessageModal('Error', errorMsg);
        return;
    }
    
    try {
        const response = await fetch('/add_playlist_schedule', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                folder_path: folderPath,
                time: time,
                days: plOnce ? [] : days,
                date: plDate,
                playlist_duration: duration ? parseInt(duration) : null,
                stop_before: untilBell ? parseInt(stopBefore || '0') : null,
                max_tracks: maxTracks ? parseInt(maxTracks) : null,
                track_interval: parseInt(trackInterval),
                shuffle_mode: shuffleMode
            })
        });
        
        const data = await response.json();
        if (data.success) {
            const successMsg = appTranslations.playlist?.add_success || 'Playlist schedule added successfully';
            showMessageModal('Success', successMsg);
            // Reset form
            document.getElementById('folderSelect').value = '';
            document.getElementById('playlistTimeInput').value = '';
            document.getElementById('playlistDuration').value = '8';
            document.getElementById('maxTracks').value = '';
            document.getElementById('trackInterval').value = '1';
            document.getElementById('shuffleMode').checked = true;
            document.getElementById('folderPreview').classList.remove('show');
            
            // Clear day selections
            document.querySelectorAll('input[name="playlist_days"]').forEach(cb => cb.checked = false);
            syncWorkdayBoxes();
            
            // Reload playlist schedules
            loadPlaylistSchedules();
        } else {
            showMessageModal('Error', data.error || 'Failed to add playlist schedule');
        }
    } catch (error) {
        console.error('Error adding playlist schedule:', error);
        showMessageModal('Error', 'Failed to add playlist schedule');
    }
}

async function loadPlaylistSchedules() {
    try {
        const response = await fetch('/get_schedules');
        const schedules = await response.json();
        currentSchedules = schedules;   // so the edit window finds them
        
        // Filter only playlist schedules
        const playlistSchedules = schedules.filter(s => s.schedule_type === 'playlist');
        
        const tbody = document.getElementById('playlistsList');
        if (!tbody) return;
        
        tbody.innerHTML = '';
        
        playlistSchedules.forEach(schedule => {
            const row = document.createElement('tr');
            
            const folderName = schedule.folder_path ? schedule.folder_path.split('/').pop() : 'Unknown';
            const dayKeys = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
            const daysText = schedule.one_off ? formatOnceDate(schedule.run_date) : formatDays(schedule.days);
            if (schedule.expired) row.classList.add('expired');
            if (schedule.missing && !schedule.expired) row.classList.add('missing');
            
            // Create combined configuration text
            const durationText = (schedule.stop_before !== null && schedule.stop_before !== undefined)
                ? (appTranslations.playlist?.until_bell_short || 'until next bell')
                : schedule.playlist_duration ? `${schedule.playlist_duration} min` : (appTranslations.playlist?.unlimited || 'Unlimited');
            const tracksText = schedule.max_tracks ? `${schedule.max_tracks} tracks` : (appTranslations.playlist?.unlimited || 'Unlimited');
            const intervalText = schedule.track_interval ? `${schedule.track_interval}s` : 'No interval';
            const shuffleText = schedule.shuffle_mode ? (appTranslations.playlist?.shuffle_enabled || 'On') : (appTranslations.playlist?.shuffle_disabled || 'Off');
            
            const configurationText = `
                <div class="config-item"><strong>${appTranslations.playlist?.config_duration || 'Duration'}:</strong> ${durationText}</div>
                <div class="config-item"><strong>${appTranslations.playlist?.config_tracks || 'Max tracks'}:</strong> ${tracksText}</div>
                <div class="config-item"><strong>${appTranslations.playlist?.config_interval || 'Interval'}:</strong> ${intervalText}</div>
                <div class="config-item"><strong>${appTranslations.playlist?.config_shuffle || 'Shuffle'}:</strong> ${shuffleText}</div>
            `;
            
            const nextRun = schedule.expired
                ? ((appTranslations.once && appTranslations.once.expired) || 'past')
                : schedule.next_run
                ? formatDateTime24(schedule.next_run)
                : (appTranslations.current_schedules?.not_scheduled || 'Not scheduled');
            
            const muteTitle = schedule.is_muted 
                ? (appTranslations.current_schedules?.unmute || 'Unmute')
                : (appTranslations.current_schedules?.mute || 'Mute');
            const deleteTitle = appTranslations.current_schedules?.delete || 'Delete';
            
            row.innerHTML = `
                <td>${escapeHtml(folderName)}${schedule.missing ? `<div class="sched-missing">${escapeHtml(missingText(schedule))}</div>` : ''}</td>
                <td class="sched-time">${timeRange(schedule)}</td>
                <td>${daysText}</td>
                <td>${configurationText}</td>
                <td>${nextRun}</td>
                <td>
                    <button onclick="openEditModal(${schedule.id})" class="action-btn" title="${appTranslations.current_schedules?.edit || 'Edit'}">
                        <i class="fas fa-pen"></i>
                    </button>
                    <button onclick="toggleMute(${schedule.id})" class="action-btn" title="${muteTitle}">
                        <i class="fas fa-volume-${schedule.is_muted ? 'mute' : 'up'}"></i>
                    </button>
                    <button onclick="showDeleteModal(${schedule.id})" class="action-btn delete" title="${deleteTitle}">
                        <i class="fas fa-trash"></i>
                    </button>
                </td>
            `;
            
            tbody.appendChild(row);
        });
        
    } catch (error) {
        console.error('Error loading playlist schedules:', error);
    }
}
// "Eye" button on every password field: click to show / hide the password.
// Inline SVG icons, so it also works when the icon font (CDN) is unreachable.
(function () {
    const EYE = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>';
    const EYE_OFF = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 19c-7 0-11-7-11-7a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 7 11 7a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';

    function addToggle(input) {
        const hu = (document.documentElement.lang || '').startsWith('hu');
        const labels = hu ? ['Jelszó megjelenítése', 'Jelszó elrejtése']
                          : ['Show password', 'Hide password'];
        const wrap = document.createElement('span');
        wrap.className = 'password-wrap';
        input.parentNode.insertBefore(wrap, input);
        wrap.appendChild(input);

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn password-toggle';
        btn.innerHTML = EYE;
        btn.title = labels[0];
        btn.setAttribute('aria-label', labels[0]);
        btn.addEventListener('click', () => {
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            btn.innerHTML = show ? EYE_OFF : EYE;
            btn.title = labels[show ? 1 : 0];
            btn.setAttribute('aria-label', labels[show ? 1 : 0]);
            input.focus();
        });
        wrap.appendChild(btn);
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('input[type="password"]').forEach(addToggle);
    });
})();

// Status bar: sound output, next bell, active schedule list.
// Refreshes every 30 seconds.
(function () {
    function t() {
        const el = document.getElementById('status-i18n');
        try { return el ? JSON.parse(el.textContent) : {}; } catch (e) { return {}; }
    }

    async function updateStatusBar() {
        const bar = document.getElementById('statusBar');
        if (!bar) return;
        const s = t();
        const audioText = document.getElementById('statusAudioText');
        const nextEl = document.getElementById('statusNext');
        const listEl = document.getElementById('statusList');
        try {
            const response = await fetch('/status', { headers: { 'Accept': 'application/json' } });
            if (!response.ok) throw new Error('HTTP ' + response.status);
            const data = await response.json();

            const state = (data.audio && data.audio.state) || 'unknown';
            bar.classList.remove('status-loading', 'status-ok', 'status-bad', 'status-unknown');
            bar.classList.add(state === 'ok' ? 'status-ok' : (state === 'unknown' ? 'status-unknown' : 'status-bad'));
            const texts = { ok: s.audio_ok, no_device: s.audio_no_device, error: s.audio_error, unknown: s.audio_unknown };
            audioText.textContent = texts[state] || state;
            const device = data.audio && data.audio.device;
            audioText.title = device ? (s.output || 'Output') + ': ' + device : '';

            if (data.next) {
                const daysAway = Math.round((new Date(data.next.date + 'T00:00') - new Date(todayISO() + 'T00:00')) / 86400000);
                const day = data.next.today ? ''
                    : (daysAway > 6 ? formatOnceDate(data.next.date)
                                    : ((s.weekdays || [])[data.next.weekday] || data.next.date)) + ' ';
                nextEl.textContent = (s.next || 'Next:') + ' ' + day + data.next.time + ' ' + data.next.label;
            } else {
                nextEl.textContent = s.next_none || '';
            }
            renderToday(listEl, data, s);
            if (data.missing_files && window.userRole === 'admin') {
                const a = document.createElement('a');
                a.className = 'missing-warning';
                a.href = '/#missing';
                a.title = s.missing_hint || '';
                a.addEventListener('click', ev => {
                    if (location.pathname !== '/') return;      // other page: go to the list
                    ev.preventDefault();
                    showFirstMissing();
                });
                a.textContent = (s.missing || '{n}').replace('{n}', data.missing_files);
                listEl.appendChild(a);
            }
            if (window.renderNowPlaying) window.renderNowPlaying(data.now_playing);
            if (window.renderSwitches) window.renderSwitches(data.switches, data.next, nextEl);
        } catch (e) {
            bar.classList.remove('status-loading', 'status-ok', 'status-unknown');
            bar.classList.add('status-bad');
            audioText.textContent = s.unreachable || 'Status unavailable';
            nextEl.textContent = '';
            listEl.textContent = '';
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!document.getElementById('statusBar')) return;
        // Every 2 s while something is playing (for the "Now playing" panel);
        // otherwise every 15 s and right after each new minute starts, since
        // schedules always start at the beginning of a minute.
        const tick = async () => {
            await updateStatusBar();
            let wait = 2000;
            if (!window.nowPlayingActive) {
                const now = new Date();
                const toNextMinute = (60 - now.getSeconds()) * 1000 - now.getMilliseconds() + 1500;
                wait = Math.min(15000, toNextMinute);
            }
            setTimeout(tick, wait);
        };
        tick();
    });
    // Let other code refresh it right after a change (e.g. new schedule)
    window.updateStatusBar = updateStatusBar;

    // Today's plan from the school calendar, "Play today anyway", year warning
    function renderToday(el, data, s) {
        el.innerHTML = '';
        const today = data.today || {};
        const add = (tag, cls, text) => {
            const x = document.createElement(tag);
            if (cls) x.className = cls;
            if (text) x.textContent = text;
            el.appendChild(x);
            return x;
        };
        const listText = data.active_list ? (s.active_list || '') + ' ' + data.active_list : '';
        let silentText = '';
        if (today.silent && today.reason === 'holiday') silentText = (s.today_holiday || 'Silent – {n}').replace('{n}', today.note || s.today_holiday_plain || 'no school');
        else if (today.silent && today.reason === 'outside_year') silentText = s.today_outside || 'Outside the school year';
        if (silentText) {
            add('span', 'today-silent', silentText);
            playAnywayButton(s.play_anyway || 'Play today anyway', true, s);
        } else {
            let extra = '';
            if (today.overridden) extra = s.today_overridden || 'playing anyway today';
            else if (today.reason === 'workday') extra = (s.today_workday || 'as {d}').replace('{d}', (s.weekdays_full || [])[today.weekday] || '');
            else if (today.reason === 'other_list') extra = (s.today_other || 'by the calendar') + (today.note ? ': ' + today.note : '');
            add('span', '', listText + (extra ? ` (${extra})` : ''));
            if (today.overridden) playAnywayButton(s.undo || 'Undo', false, s);
        }
        if (data.year_warning && window.userRole === 'admin') {
            const a = add('a', 'year-warning', data.year_warning === 'none' ? s.warn_none : s.warn_ending);
            a.href = '/calendar';
        }
        function playAnywayButton(label, on, s) {
            const b = add('button', 'btn sw-btn play-anyway-btn', label);
            b.type = 'button';
            b.addEventListener('click', async () => {
                if (on && !confirm(s.play_anyway_confirm || 'Play today anyway?')) return;
                await fetch('/calendar/play_anyway', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ on })
                });
                updateStatusBar();
                if (window.reloadCalendar) window.reloadCalendar();
            });
        }
    }
})();

// 24-hour time picker: the browser's own time field follows the computer's
// locale and may show AM/PM. Every <input type="time"> is replaced by two
// drop-downs (hour 00-23, minute 00-59). The original input stays (hidden)
// and still holds the value as "HH:MM", so existing code keeps working.
(function () {
    const pad = n => String(n).padStart(2, '0');
    const valueDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');

    function makeSelect(max, label) {
        const sel = document.createElement('select');
        sel.className = 'time24-part';
        sel.setAttribute('aria-label', label);
        const empty = document.createElement('option');
        empty.value = ''; empty.textContent = '--';
        sel.appendChild(empty);
        for (let i = 0; i <= max; i++) {
            const o = document.createElement('option');
            o.value = pad(i); o.textContent = pad(i);
            sel.appendChild(o);
        }
        return sel;
    }

    function enhance(input) {
        const hu = (document.documentElement.lang || '').startsWith('hu');
        const hour = makeSelect(23, hu ? 'Óra' : 'Hour');
        const minute = makeSelect(59, hu ? 'Perc' : 'Minute');
        const wrap = document.createElement('span');
        wrap.className = 'time24';
        const sep = document.createElement('span');
        sep.className = 'time24-sep';
        sep.textContent = ':';
        wrap.append(hour, sep, minute);
        input.parentNode.insertBefore(wrap, input);
        input.type = 'hidden';
        // a <label for="..."> should focus the hour drop-down
        if (input.id) {
            document.querySelectorAll(`label[for="${input.id}"]`).forEach(l => l.htmlFor = input.id + '__hour');
            hour.id = input.id + '__hour';
        }

        function showValue(v) {
            const m = /^(\d{1,2}):(\d{2})/.exec(v || '');
            hour.value = m ? pad(m[1]) : '';
            minute.value = m ? m[2] : '';
        }
        // Keep the drop-downs in step when other code sets input.value
        Object.defineProperty(input, 'value', {
            configurable: true,
            get() { return valueDesc.get.call(input); },
            set(v) { valueDesc.set.call(input, v); showValue(v); }
        });
        function sync() {
            // choosing only the hour fills the minute with 00
            if (hour.value && !minute.value) minute.value = '00';
            const v = hour.value && minute.value ? hour.value + ':' + minute.value : '';
            valueDesc.set.call(input, v);
            input.dispatchEvent(new Event('change', { bubbles: true }));
        }
        hour.addEventListener('change', sync);
        minute.addEventListener('change', sync);
        showValue(valueDesc.get.call(input));
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('input[type="time"]').forEach(enhance);
    });
})();

// "Now playing" panel: what is playing right now, with volume, mute and stop.
// These controls only affect the current playback, never the saved schedule.
(function () {
    const i18n = () => {
        const el = document.getElementById('now-playing-i18n');
        try { return el ? JSON.parse(el.textContent) : {}; } catch (e) { return {}; }
    };
    const lastUserChange = { music: 0, bell: 0 };
    const sendTimers = {};

    function fmtRemaining(sec, t) {
        if (sec == null) return '';
        const m = Math.floor(sec / 60), s = String(sec % 60).padStart(2, '0');
        return `${t.remaining || 'remaining'} ${m}:${s}`;
    }

    async function control(target, action, body) {
        try {
            const r = await fetch(`/now_playing/${target}/${action}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body || {})
            });
            const data = await r.json();
            if (data.now_playing) render(data.now_playing);
        } catch (e) { console.error('now playing control failed', e); }
    }

    function setVol(target, value, send) {
        const v = Math.min(100, Math.max(0, Math.round(Number(value))));
        if (!Number.isFinite(v)) return;
        const row = document.getElementById(`np-${target}`);
        if (!row) return;
        row.querySelector('.volume-slider').value = v;
        row.querySelector('.volume-number').value = v;
        if (send) {
            lastUserChange[target] = Date.now();
            clearTimeout(sendTimers[target]);
            sendTimers[target] = setTimeout(() => control(target, 'volume', { volume: v / 100 }), 150);
        }
    }

    function buildRow(target, t) {
        const row = document.createElement('div');
        row.className = 'np-row';
        row.id = `np-${target}`;
        row.innerHTML = `
            <span class="np-icon">${target === 'bell' ? '🔔' : '🎵'}</span>
            <span class="np-text"><strong class="np-label"></strong> <span class="np-info"></span></span>
            <span class="volume-control">
                <button type="button" class="btn vol-step np-minus" aria-label="-1%">−</button>
                <input type="range" min="0" max="100" step="1" class="volume-slider">
                <button type="button" class="btn vol-step np-plus" aria-label="+1%">+</button>
                <input type="number" min="0" max="100" step="1" class="volume-number">
                <span class="volume-unit">%</span>
            </span>
            <button type="button" class="btn np-btn np-mute"></button>
            <button type="button" class="btn np-btn np-stop" title="${t.stop || 'Stop'}">⏹</button>`;
        const slider = row.querySelector('.volume-slider');
        const num = row.querySelector('.volume-number');
        slider.addEventListener('input', () => setVol(target, slider.value, true));
        num.addEventListener('change', () => setVol(target, num.value, true));
        row.querySelector('.np-minus').addEventListener('click', () => setVol(target, Number(slider.value) - 1, true));
        row.querySelector('.np-plus').addEventListener('click', () => setVol(target, Number(slider.value) + 1, true));
        row.querySelector('.np-mute').addEventListener('click', () => {
            lastUserChange[target] = Date.now();
            control(target, 'mute', { muted: row.dataset.muted !== 'true' });
        });
        row.querySelector('.np-stop').addEventListener('click', () => {
            if (confirm(t.confirm_stop || 'Stop?')) control(target, 'stop');
        });
        return row;
    }

    function render(np) {
        const panel = document.getElementById('nowPlaying');
        if (!panel) return;
        const t = i18n();
        np = np || {};
        const active = !!(np.music || np.bell);
        window.nowPlayingActive = active;
        panel.hidden = !active;
        for (const target of ['bell', 'music']) {
            const item = np[target];
            let row = document.getElementById(`np-${target}`);
            if (!item) { if (row) row.remove(); continue; }
            if (!row) {
                row = buildRow(target, t);
                // bell row first: it is the one that matters while it rings
                if (target === 'bell') panel.insertBefore(row, panel.querySelector('.np-row'));
                else panel.appendChild(row);
            }
            row.querySelector('.np-label').textContent = item.label;
            row.querySelector('.np-label').title = item.track || '';
            const info = [];
            if (item.paused_for_bell) info.push('⏸ ' + (t.paused || 'paused'));
            else if (item.remaining_seconds != null) info.push(fmtRemaining(item.remaining_seconds, t));
            row.querySelector('.np-info').textContent = info.join(' ');
            row.dataset.muted = item.muted ? 'true' : 'false';
            row.classList.toggle('np-muted', !!item.muted);
            const muteBtn = row.querySelector('.np-mute');
            muteBtn.textContent = item.muted ? '🔇' : '🔊';
            muteBtn.title = item.muted ? (t.unmute || 'Unmute') : (t.mute || 'Mute');
            // don't fight the user while they are moving the slider
            const busy = Date.now() - lastUserChange[target] < 1500 || row.contains(document.activeElement);
            if (!busy) setVol(target, Math.round(item.volume * 100), false);
        }
    }
    window.renderNowPlaying = render;
})();

// Global switches: "Pause bells" (music still plays) and "Mute everything".
(function () {
    const i18n = () => {
        const el = document.getElementById('switches-i18n');
        try { return el ? JSON.parse(el.textContent) : {}; } catch (e) { return {}; }
    };
    let pendingSwitch = null;

    function untilText(until, t) {
        if (!until || until === 'forever') return '';
        const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(until);
        if (!m) return '';
        let d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]));
        if (m[4] === '00' && m[5] === '00') d = new Date(d.getTime() - 60000);  // midnight -> 23:59 the day before
        const pad = n => String(n).padStart(2, '0');
        const time = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
        const now = new Date();
        const sameDay = d.toDateString() === now.toDateString();
        const text = sameDay ? time
            : (currentLang === 'hu' ? `${pad(d.getMonth() + 1)}.${pad(d.getDate())}. ${time}`
                                    : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${time}`);
        return (t.until_fmt || 'until {t}').replace('{t}', text);
    }

    async function send(name, body) {
        try {
            const r = await fetch(`/switches/${name}`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
            });
            const data = await r.json();
            if (!data.success && data.error) showMessageModal('Error', data.error);
        } catch (e) { console.error(e); }
        if (window.updateStatusBar) window.updateStatusBar();
    }

    function openModal(name) {
        const t = i18n();
        pendingSwitch = name;
        document.getElementById('switchModalTitle').textContent = t[name] || name;
        document.getElementById('switchModalHelp').textContent = t[name + '_help'] || '';
        // the confirm button says what it does: "Szüneteltetés" / "Némítás"
        document.getElementById('switchOk').textContent = t[name] || t.ok || 'OK';
        document.querySelector('input[name="switchMode"][value="forever"]').checked = true;
        document.getElementById('switchModal').style.display = 'flex';
    }
    function closeModal() {
        document.getElementById('switchModal').style.display = 'none';
        pendingSwitch = null;
    }

    function render(switches, next, nextEl) {
        const t = i18n();
        if (!switches) return;
        let any = false;
        for (const name of ['pause_bells', 'mute_all']) {
            const st = switches[name] || {};
            const btn = document.querySelector(`.sw-btn[data-switch="${name}"]`);
            if (!btn) continue;
            const icon = name === 'mute_all' ? '🔇' : '⏸';
            btn.classList.toggle('sw-on', !!st.active);
            if (st.active) {
                any = true;
                const until = untilText(st.until, t);
                btn.textContent = `${icon} ${t[name + '_on'] || name}${until ? ' ' + until : ''} ✕`;
                btn.dataset.tip = t.off_hint || '';
            } else {
                btn.textContent = `${icon} ${t[name] || name}`;
                btn.dataset.tip = t[name + '_help'] || '';
            }
        }
        const bar = document.getElementById('statusBar');
        if (bar) bar.classList.toggle('status-switch-on', any);
        // Say in the status bar if the next bell will not ring
        if (nextEl && next) {
            const nextAt = `${next.date}T${next.time}`;
            const covers = st => st && st.active && (st.until === 'forever' || st.until > nextAt);
            const silenced = covers(switches.mute_all) || (next.kind === 'bell' && covers(switches.pause_bells));
            if (silenced) nextEl.textContent += ` (${t.will_not_ring || 'will not ring'})`;
        }
    }
    window.renderSwitches = render;

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('.sw-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const name = btn.dataset.switch;
                if (btn.classList.contains('sw-on')) send(name, { mode: 'off' });
                else openModal(name);
            });
        });
        const ok = document.getElementById('switchOk');
        if (!ok) return;
        document.getElementById('switchCancel').addEventListener('click', closeModal);
        ok.addEventListener('click', () => {
            const t = i18n();
            const mode = (document.querySelector('input[name="switchMode"]:checked') || {}).value || 'forever';
            const body = { mode };
            if (mode === 'until_time') {
                body.time = document.getElementById('switchUntilTime').value;
                if (!body.time) { showMessageModal('', t.need_time || 'Choose a time.'); return; }
            }
            if (mode === 'days') body.days = parseInt(document.getElementById('switchDays').value, 10);
            const name = pendingSwitch;
            closeModal();
            if (name) send(name, body);
        });
        // choosing a time or a number of days selects that option
        document.getElementById('switchUntilTime').addEventListener('change', () =>
            document.querySelector('input[name="switchMode"][value="until_time"]').checked = true);
        document.getElementById('switchDays').addEventListener('input', () =>
            document.querySelector('input[name="switchMode"][value="days"]').checked = true);
    });
})();

// Play the selected file now on the bell computer's speakers (not in the browser)
async function playOnSpeakers() {
    const t = appTranslations.play_now || {};
    const select = document.getElementById('fileSelect');
    const filename = select ? select.value : '';
    if (!filename) { showMessageModal('', t.select_first || 'Choose a file first.'); return; }
    if (!confirm((t.confirm || 'Play "{f}" now on the speakers?').replace('{f}', filename))) return;
    try {
        const r = await fetch('/play_now', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ filename })
        });
        const data = await r.json();
        if (!data.success) { showMessageModal('Error', data.error || 'Error'); return; }
        // show it in "Now playing" right away
        setTimeout(() => window.updateStatusBar && window.updateStatusBar(), 700);
    } catch (e) {
        showMessageModal('Error', String(e));
    }
}


// ---- One-off (date) schedules ----
function todayISO() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function isOnceSelected(name) {
    const r = document.querySelector(`input[name="${name}"]:checked`);
    return !!r && r.value === 'once';
}

// Returns an error text, or '' if the date and time are fine
function checkOnceDate(date, time) {
    const o = appTranslations.once || {};
    if (!date) return o.need_date || 'Choose a date.';
    if (!time) return 'Please select a time';
    if (new Date(`${date}T${time}`) < new Date(Date.now() - 60000)) return o.past || 'This time is already in the past.';
    return '';
}

// "2026.12.15. kedd" (HU) / "2026-12-15 Tuesday" (EN)
function formatOnceDate(iso) {
    if (!iso) return '';
    const [y, m, d] = iso.split('-').map(Number);
    const wd = (new Date(y, m - 1, d).getDay() + 6) % 7;
    const keys = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
    const dayName = (appTranslations.days_list || {})[keys[wd]] || '';
    const pad = n => String(n).padStart(2, '0');
    return currentLang === 'hu' ? `${y}.${pad(m)}.${pad(d)}. ${dayName}` : `${y}-${pad(m)}-${pad(d)} ${dayName}`;
}

// Rows of one group under a heading row (no heading for an empty title)
function appendGroup(tbody, title, rows, cols, extraClass) {
    if (!rows.length) return;
    if (title) {
        const head = document.createElement('tr');
        head.className = 'group-row' + (extraClass ? ' ' + extraClass : '');
        const td = document.createElement('td');
        td.colSpan = cols;
        td.textContent = title;
        head.appendChild(td);
        tbody.appendChild(head);
    }
    rows.forEach(r => tbody.appendChild(r));
}

// "Every week" / "Once" switch in the add forms
document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.repeat-choice').forEach(box => {
        const prefix = box.dataset.prefix;
        const update = () => {
            const once = box.querySelector('input:checked')?.value === 'once';
            document.querySelectorAll(`.once-only[data-prefix="${prefix}"]`).forEach(el => el.hidden = !once);
            document.querySelectorAll(`.weekly-only[data-prefix="${prefix}"]`).forEach(el => el.hidden = once);
            const dateInput = document.querySelector(`.once-only[data-prefix="${prefix}"] input[type="date"]`);
            if (dateInput) {
                dateInput.min = todayISO();
                if (once && !dateInput.value) dateInput.value = todayISO();
            }
        };
        box.querySelectorAll('input').forEach(r => r.addEventListener('change', update));
        update();
    });
});


// ---- Day helpers: compact day text, "Weekdays (Mon–Fri)" checkbox ----
function escapeHtml(text) {
    const d = document.createElement('div');
    d.textContent = text == null ? '' : String(text);
    return d.innerHTML;
}

function daysUi() {
    return (window.appTranslations && appTranslations.days_ui) || {};
}

// [0,1,2,3,4] -> "H–P"; all days -> "minden nap"; otherwise short names
function formatDays(days) {
    const u = daysUi();
    const short = u.short || ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const set = [...new Set(days || [])].sort();
    if (set.length === 7) return u.every_day || 'every day';
    if (set.join() === '0,1,2,3,4') return u.mon_fri || 'Mon–Fri';
    return set.map(d => short[d]).join(', ');
}

// Adds a "Weekdays (Mon–Fri)" checkbox in front of every group of day boxes
function setupWorkdayBoxes() {
    const groups = document.querySelectorAll('.days-selector, #editDaysCheckboxes');
    groups.forEach(group => {
        if (group.querySelector('.workdays-toggle')) return;
        const boxes = () => [...group.querySelectorAll('input[type="checkbox"]:not(.workdays-cb)')];
        const label = document.createElement('label');
        label.className = 'day-checkbox workdays-toggle';
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.className = 'workdays-cb';
        label.append(cb, ' ' + (daysUi().workdays || (currentLang === 'hu' ? 'Munkanapok (H–P)' : 'Weekdays (Mon–Fri)')));
        group.prepend(label);
        cb.addEventListener('change', () => {
            boxes().forEach(b => {
                const d = Number(b.value);
                b.checked = cb.checked ? d <= 4 : (d <= 4 ? false : b.checked);
            });
            boxes().forEach(b => b.dispatchEvent(new Event('input', { bubbles: true })));
        });
        group.addEventListener('change', e => { if (e.target !== cb) syncWorkdayBoxes(); });
    });
    syncWorkdayBoxes();
}

// Ticks the Mon–Fri box exactly when Monday..Friday are all ticked
function syncWorkdayBoxes() {
    document.querySelectorAll('.workdays-cb').forEach(cb => {
        const group = cb.closest('.days-selector, #editDaysCheckboxes');
        const boxes = [...group.querySelectorAll('input[type="checkbox"]:not(.workdays-cb)')];
        const weekdays = boxes.filter(b => Number(b.value) <= 4);
        cb.checked = weekdays.length === 5 && weekdays.every(b => b.checked);
    });
}

document.addEventListener('DOMContentLoaded', setupWorkdayBoxes);

// Own "Choose file" button for the upload (the browser's own control shows
// its texts in the browser's language, e.g. "Choose File / No file chosen")
document.addEventListener('DOMContentLoaded', () => {
    const input = document.getElementById('audioFile');
    const name = document.getElementById('audioFileName');
    if (!input || !name) return;
    const empty = name.textContent;
    input.addEventListener('change', () => {
        name.textContent = input.files && input.files[0] ? input.files[0].name : empty;
    });
});

// Scroll to the first schedule whose sound file is missing and flash it
function showFirstMissing(tries = 0) {
    const rows = [...document.querySelectorAll('tr.missing')];
    const row = rows.find(r => r.offsetParent !== null) || rows[0];
    if (!row) {
        if (tries < 20) setTimeout(() => showFirstMissing(tries + 1), 150);   // list still loading
        return;
    }
    const tab = row.closest('.tab-content');
    if (tab && !tab.classList.contains('active') && typeof showTab === 'function') {
        showTab(tab.id.replace('Tab', ''));
    }
    row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    document.querySelectorAll('tr.missing').forEach(r => {
        r.classList.remove('flash'); void r.offsetWidth; r.classList.add('flash');
    });
}
document.addEventListener('DOMContentLoaded', () => {
    if (location.hash === '#missing') showFirstMissing();
});


// Which lesson ("óra") a weekly schedule belongs to, for numbering and
// colouring the list. Taken from the name ("3. óra – becsengő", written by
// the schedule builder); for lists without such names it is worked out from
// the times and file names: every "becsengő" starts a new lesson (counting
// from 0), "kicsengő" ends it and a "jelző" belongs to the next lesson.
function lessonNumbers(weekly) {
    const result = new Map();
    const fromLabel = s => {
        const m = /^\s*(\d{1,2})\s*\.\s*(óra|lesson)/i.exec(s.label || '');
        return m ? parseInt(m[1], 10) : undefined;
    };
    const labelled = weekly.filter(s => fromLabel(s) !== undefined);
    if (labelled.length) {
        labelled.forEach(s => result.set(s.id, fromLabel(s)));
        return result;
    }
    const role = s => {
        if (s.kind === 'music' || s.schedule_type === 'playlist') return '';
        const n = (s.filename || '').normalize('NFC').toLowerCase();
        if (n.includes('becseng')) return 'in';
        if (n.includes('kicseng')) return 'out';
        if (n.includes('jelz')) return 'warn';
        return '';
    };
    // Use the day pattern most of the "becsengő" bells have (e.g. Monday-Friday),
    // so a Friday-only extra does not shift the numbers of the other days.
    const key = s => (s.days || []).slice().sort().join(',');
    const counts = {};
    weekly.filter(s => role(s) === 'in').forEach(s => counts[key(s)] = (counts[key(s)] || 0) + 1);
    const main = Object.keys(counts).sort((a, b) => counts[b] - counts[a])[0];
    if (main === undefined) return result;
    let lesson = -1;
    weekly.filter(s => key(s) === main).sort((a, b) => a.time.localeCompare(b.time)).forEach(s => {
        const r = role(s);
        if (r === 'in') { lesson++; result.set(s.id, lesson); }
        else if (r === 'out' && lesson >= 0) result.set(s.id, lesson);
        else if (r === 'warn') result.set(s.id, lesson + 1);
    });
    return result;
}


// Lesson number, 'break' or undefined for every weekly schedule. A lesson
// lasts from its first sound (jelző / becsengő) to its last one (kicsengő);
// anything between two lessons is in the break, anything during a lesson
// belongs to it, and anything before the first or after the last lesson is
// neither.
function lessonGroups(weekly) {
    const nums = lessonNumbers(weekly);
    const span = {};
    weekly.forEach(s => {
        const n = nums.get(s.id);
        if (n === undefined) return;
        if (!span[n]) span[n] = { start: s.time, end: s.time };
        if (s.time < span[n].start) span[n].start = s.time;
        if (s.time > span[n].end) span[n].end = s.time;
    });
    const order = Object.keys(span).map(Number).sort((a, b) => span[a].start.localeCompare(span[b].start));
    const result = new Map(nums);
    weekly.forEach(s => {
        if (result.has(s.id)) return;
        for (let i = 0; i < order.length; i++) {
            const cur = span[order[i]];
            if (s.time >= cur.start && s.time <= cur.end) { result.set(s.id, order[i]); return; }
            const next = order[i + 1] !== undefined ? span[order[i + 1]] : null;
            if (next && s.time > cur.end && s.time < next.start) { result.set(s.id, 'break'); return; }
        }
    });
    return result;
}


// Red note under a schedule whose sound cannot be played
function missingText(schedule) {
    const cs = appTranslations.current_schedules || {};
    if (schedule.schedule_type !== 'playlist') return cs.missing || 'missing sound file';
    return schedule.empty_folder ? (cs.empty_folder || 'empty folder') : (cs.missing_folder || 'missing folder');
}


// "12:51" or, for music, "12:51 – 13:09" (with a small note when it follows the next bell)
function timeRange(schedule) {
    if (schedule.schedule_type !== 'playlist' || !schedule.end_time) return schedule.time;
    const note = schedule.end_note === 'bell'
        ? `<div class="time-note">${escapeHtml(appTranslations.playlist?.until_bell_short || 'until next bell')}</div>` : '';
    return `${schedule.time}&nbsp;–&nbsp;${schedule.end_time}${note}`;
}
