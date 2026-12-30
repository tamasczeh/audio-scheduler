import sys
import pathlib
import random
import threading
import time
import logging
import logging.handlers
import signal
import atexit
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, send_from_directory, make_response, abort, send_file
import csv
from io import StringIO

# Ensure local package imports work when running from different cwds
APP_ROOT = pathlib.Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))
from flask_migrate import Migrate
import pygame
import os
from datetime import datetime, timedelta
import json
from models import db, Schedule, ScheduleList, SchoolYear, CalendarEntry, AppSetting, User
import school_calendar as cal
from auth import login_required, ensure_users, check_credentials, set_password, ROLES

# Configure logging
def setup_logging():
    """Configure logging for the application"""
    # Create logs directory if it doesn't exist
    logs_dir = APP_ROOT.joinpath('logs')
    logs_dir.mkdir(exist_ok=True)
    
    # Create logger
    logger = logging.getLogger('audio_scheduler')
    logger.setLevel(logging.INFO)
    
    # Clear any existing handlers
    logger.handlers.clear()
    
    # Create formatters
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s'
    )
    simple_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s'
    )
    
    # File handler for all logs (with rotation)
    file_handler = logging.handlers.RotatingFileHandler(
        logs_dir / 'audio_scheduler.log',
        maxBytes=10*1024*1024,  # 10MB
        backupCount=5
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(detailed_formatter)
    
    # File handler for audio playback logs
    audio_handler = logging.handlers.RotatingFileHandler(
        logs_dir / 'audio_playback.log',
        maxBytes=5*1024*1024,   # 5MB
        backupCount=3
    )
    audio_handler.setLevel(logging.INFO)
    audio_handler.setFormatter(simple_formatter)
    audio_handler.addFilter(lambda record: 'audio' in record.name.lower() or 'playlist' in record.getMessage().lower())
    
    # Console handler for important messages
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(simple_formatter)
    
    # Add handlers to logger
    logger.addHandler(file_handler)
    logger.addHandler(audio_handler)
    logger.addHandler(console_handler)
    
    # Create specific loggers
    audio_logger = logging.getLogger('audio_scheduler.audio')
    playlist_logger = logging.getLogger('audio_scheduler.playlist')
    auth_logger = logging.getLogger('audio_scheduler.auth')
    
    return logger, audio_logger, playlist_logger, auth_logger

# Setup logging
logger, audio_logger, playlist_logger, auth_logger = setup_logging()

# Simple Polling-Based Scheduler
def parse_one_off(date_str, time_str):
    """Check the date of a one-off schedule. Returns (date, error)."""
    try:
        when = datetime.strptime(f"{date_str} {time_str}", '%Y-%m-%d %H:%M')
    except (ValueError, TypeError):
        return None, 'Invalid date, use YYYY-MM-DD'
    if when < datetime.now().replace(second=0, microsecond=0):
        return None, 'This date and time is already in the past'
    return when.strftime('%Y-%m-%d'), None

def one_off_schedules():
    """All one-off schedules (they do not belong to a schedule list)."""
    return Schedule.query.filter(Schedule.run_date.isnot(None), Schedule.run_date != '').all()

ONE_OFF_KEEP_DAYS = 30

def delete_old_one_offs():
    """One-off schedules are kept (greyed) for 30 days after they ran."""
    limit = (datetime.now() - timedelta(days=ONE_OFF_KEEP_DAYS)).strftime('%Y-%m-%d')
    old = [s for s in one_off_schedules() if s.run_date < limit]
    for s in old:
        logger.info(f"🗑  Deleted old one-off schedule {s.id} ({s.run_date} {s.time} "
                    f"{s.filename or s.folder_path})")
        db.session.delete(s)
    if old:
        db.session.commit()

class SimpleScheduler:
    """
    Simple polling-based scheduler that checks database every second.
    Much more reliable than APScheduler for this use case - no job lifecycle issues.
    """
    
    def __init__(self, app_instance, db_instance, schedule_model):
        self.app = app_instance
        self.db = db_instance
        self.Schedule = schedule_model
        self.running = False
        self.thread = None
        self.executed_this_minute = set()  # Track what was executed in current minute
        self.last_cleanup_minute = None
        logger.info("SimpleScheduler initialized")
    
    def start(self):
        """Start the scheduler polling thread"""
        if self.running:
            logger.warning("Scheduler already running")
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._schedule_loop, daemon=True, name="SchedulerThread")
        self.thread.start()
        logger.info("✅ Simple scheduler started - polling every second")
    
    def stop(self):
        """Stop the scheduler thread"""
        if not self.running:
            return
        
        logger.info("Stopping scheduler...")
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=5)
        logger.info("✅ Scheduler stopped")
    
    def _schedule_loop(self):
        """Main scheduling loop - checks time every second"""
        last_minute_check = None
        consecutive_errors = 0
        
        while self.running:
            try:
                now = datetime.now()
                current_minute_key = (now.year, now.month, now.day, now.hour, now.minute)
                
                # Clean up executed set when minute changes
                if current_minute_key != self.last_cleanup_minute:
                    self.executed_this_minute.clear()
                    self.last_cleanup_minute = current_minute_key
                    logger.debug(f"New minute: {now.strftime('%H:%M')} - cleared execution tracker")
                
                # Only check schedules once per minute
                if current_minute_key != last_minute_check:
                    last_minute_check = current_minute_key
                    self._check_and_execute_schedules(now)
                    consecutive_errors = 0  # Reset error counter on success
                
                # Sleep for 1 second before next check
                time.sleep(1)
                
            except Exception as e:
                consecutive_errors += 1
                logger.error(f"Error in schedule loop (attempt {consecutive_errors}): {e}", exc_info=True)
                if consecutive_errors > 5:
                    logger.critical("Too many consecutive errors, scheduler loop stopping")
                    break
                time.sleep(5)  # Wait longer on error
    
    def _check_and_execute_schedules(self, now):
        """Check which schedules should run at current time and execute them"""
        with self.app.app_context():
            try:
                from models import ScheduleList
                
                # Once a day: remove one-off schedules that ran more than 30 days ago
                today = now.strftime('%Y-%m-%d')
                if getattr(self, '_last_one_off_cleanup', None) != today:
                    self._last_one_off_cleanup = today
                    try:
                        delete_old_one_offs()
                    except Exception as e:
                        logger.error(f"Could not delete old one-off schedules: {e}")

                # Weekly schedules: the school calendar decides which list
                # plays today and as which weekday (or that nothing plays)
                plan = cal.day_plan(now.date())
                weekly_list_id = plan['list_id']
                if plan['silent']:
                    # still look at the active list, to log what is skipped
                    active_list = ScheduleList.query.filter_by(is_active=True).first()
                    weekly_list_id = active_list.id if active_list else None
                schedules = []
                if weekly_list_id:
                    schedules = self.Schedule.query.filter_by(
                        schedule_list_id=weekly_list_id,
                        is_muted=False
                    ).filter((self.Schedule.run_date.is_(None)) | (self.Schedule.run_date == '')).all()
                # One-off schedules for today play whatever list is active
                schedules += self.Schedule.query.filter_by(run_date=today, is_muted=False).all()

                current_time = now.strftime('%H:%M')
                current_day = plan['weekday']  # 0=Monday; a Saturday workday plays e.g. as Monday
                
                logger.debug(f"Checking {len(schedules)} schedules for {current_time}")
                
                for schedule in schedules:
                    # Check if schedule time matches
                    if schedule.time != current_time:
                        continue

                    if schedule.run_date:
                        day_active = [True] * 7  # the date already matched
                    else:
                        day_active = [
                            schedule.monday, schedule.tuesday, schedule.wednesday,
                            schedule.thursday, schedule.friday, schedule.saturday,
                            schedule.sunday,
                        ]
                    
                    if not day_active[current_day]:
                        continue
                    
                    # Check if already executed this minute
                    if schedule.id in self.executed_this_minute:
                        logger.debug(f"Skipping schedule {schedule.id} - already executed this minute")
                        continue
                    
                    # Mark as executed for this minute IMMEDIATELY (before starting thread)
                    self.executed_this_minute.add(schedule.id)

                    # School calendar: holiday / outside the school year
                    if plan['silent'] and not schedule.run_date:
                        why = plan['reason'] + (f" ({plan['note']})" if plan['note'] else '')
                        logger.info(f"⏭  Skipped schedule {schedule.id} at {current_time}: calendar - {why}")
                        continue

                    # Global switches: "mute everything" / "pause bells"
                    if switch_state('mute_all')['active']:
                        logger.info(f"⏭  Skipped schedule {schedule.id} at {current_time}: everything is muted (switch)")
                        continue
                    if schedule.effective_kind == 'bell' and switch_state('pause_bells')['active']:
                        logger.info(f"⏭  Skipped bell {schedule.id} at {current_time}: bells are paused (switch)")
                        continue
                    logger.info(f"🔒 Marked schedule {schedule.id} as executed for minute {current_time}")
                    
                    # Execute schedule in separate thread
                    if schedule.schedule_type == 'playlist':
                        logger.info(f"▶️  Triggering playlist: {schedule.folder_path} at {current_time}")
                        threading.Thread(
                            target=self._execute_playlist,
                            args=(schedule.id,),
                            daemon=True,
                            name=f"Playlist-{schedule.id}"
                        ).start()
                    else:
                        logger.info(f"▶️  Triggering audio: {schedule.filename} at {current_time}")
                        threading.Thread(
                            target=self._execute_audio,
                            args=(schedule.id,),
                            daemon=True,
                            name=f"Audio-{schedule.id}"
                        ).start()
                
            except Exception as e:
                logger.error(f"Error checking schedules: {e}", exc_info=True)
    
    def _execute_audio(self, schedule_id):
        """Execute single audio file playback"""
        try:
            with app.app_context():
                schedule = self.db.session.get(self.Schedule, schedule_id)
                if not schedule:
                    audio_logger.error(f"Schedule not found: {schedule_id}")
                    return
                
                file_path = resolve_audio_path(schedule.filename)
                volume = schedule.volume if schedule.volume is not None else 1.0
                kind = schedule.effective_kind
                label = os.path.splitext(schedule.filename)[0]
            # Play outside the app context: a bell or music file can last minutes
            if os.path.exists(file_path):
                play_audio(file_path, volume, kind, label)
            else:
                audio_logger.error(f"Audio file not found: {file_path}")
        except Exception as e:
            audio_logger.error(f"Error playing audio {schedule_id}: {e}", exc_info=True)
    
    def _execute_playlist(self, schedule_id):
        """Execute playlist playback"""
        try:
            play_playlist(schedule_id)
        except Exception as e:
            playlist_logger.error(f"Error playing playlist {schedule_id}: {e}", exc_info=True)

# Load translations
TRANSLATIONS_PATH = APP_ROOT.joinpath('static', 'translations.json')
with open(TRANSLATIONS_PATH, 'r', encoding='utf-8') as f:
    TRANSLATIONS = json.load(f)

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///schedules.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

def _load_or_create_secret_key():
    """Return this installation's own random session key.

    The key signs the login cookie, so it must not be a value from the public
    source code. It is generated once and kept in instance/secret_key (which is
    not tracked by git), so logins survive service restarts.
    """
    key_file = APP_ROOT.joinpath('instance', 'secret_key')
    try:
        key = key_file.read_text().strip()
        if len(key) >= 32:
            return key
    except FileNotFoundError:
        pass
    key_file.parent.mkdir(exist_ok=True)
    key = os.urandom(32).hex()
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(key)
    return key

app.secret_key = _load_or_create_secret_key()  # Required for session management

# Configure Flask's logging to be less verbose
if not app.debug:
    # Only log warnings and errors from werkzeug in production
    logging.getLogger('werkzeug').setLevel(logging.WARNING)

# ---------------------------------------------------------------------------
# Audio playback engine (bells and music, see audio_engine.py)
#
# It reconnects to the sound server before every new playback, so a
# PipeWire/PulseAudio restart (e.g. during an Ubuntu update) does not leave
# the bells silent, and it gives bells priority over music.
# ---------------------------------------------------------------------------
from audio_engine import AudioEngine
audio_engine = AudioEngine(audio_logger, playlist_logger,
                           output_status_fn=lambda: get_audio_output_status())

if audio_engine.init_mixer():
    audio_logger.info("Audio system initialized successfully")

# ---------------------------------------------------------------------------
# Audio output check
#
# After a reboot without a desktop login, or with a wrong default output, the
# sound server may only offer a "Dummy Output": playback runs but is silent.
# We ask WirePlumber which output is the default.
# ---------------------------------------------------------------------------
_audio_status_cache = {'time': 0.0, 'value': None}

def get_audio_output_status():
    """Return {'state': 'ok'|'no_device'|'error'|'unknown', 'device': str}."""
    now = time.time()
    if _audio_status_cache['value'] and now - _audio_status_cache['time'] < 5:
        return _audio_status_cache['value']
    import subprocess
    status = {'state': 'unknown', 'device': ''}
    try:
        out = subprocess.run(['wpctl', 'inspect', '@DEFAULT_AUDIO_SINK@'],
                             capture_output=True, text=True, timeout=3)
        props = {}
        for line in out.stdout.splitlines():
            line = line.strip().lstrip('*').strip()
            if ' = ' in line:
                k, v = line.split(' = ', 1)
                props[k.strip()] = v.strip().strip('"')
        name = props.get('node.name', '')
        if out.returncode != 0 or not name or name == 'auto_null':
            status = {'state': 'no_device', 'device': props.get('node.description', '')}
        else:
            status = {'state': 'ok', 'device': props.get('node.description', name)}
    except FileNotFoundError:
        status = {'state': 'unknown', 'device': ''}  # wpctl not installed
    except Exception as e:
        status = {'state': 'unknown', 'device': str(e)}
    if not audio_engine.available and status['state'] == 'ok':
        status = {'state': 'error', 'device': status['device']}
    _audio_status_cache.update(time=now, value=status)
    return status

def _audio_watch_loop():
    """Write a log line whenever the audio output becomes unusable or recovers."""
    last = None
    while True:
        try:
            state = get_audio_output_status()
            if last is None or state['state'] != last:
                if state['state'] == 'ok':
                    audio_logger.info(f"Audio output OK: {state['device']}")
                elif state['state'] == 'unknown':
                    audio_logger.info("Audio output cannot be checked (wpctl unavailable)")
                else:
                    audio_logger.warning(
                        f"NO USABLE AUDIO OUTPUT ({state['state']}): scheduled bells will be silent! "
                        f"Device: {state['device'] or '-'}")
                last = state['state']
        except Exception as e:
            audio_logger.error(f"Audio watch error: {e}")
        time.sleep(60)

# Initialize database
db.init_app(app)
migrate = Migrate(app, db)

# Columns added by this edition. Existing databases (created by earlier
# versions with db.create_all, which never adds columns to an existing table)
# get them automatically at start-up; existing schedules stay untouched.
NEW_COLUMNS = {
    'schedule': [('kind', 'VARCHAR(10)'), ('run_date', 'VARCHAR(10)'), ('label', 'VARCHAR(100)'),
                 ('stop_before', 'INTEGER')],
}

def upgrade_database():
    """Create missing tables and add missing columns (safe to run every start)."""
    from sqlalchemy import inspect, text
    with app.app_context():
        db.create_all()
        inspector = inspect(db.engine)
        for table, columns in NEW_COLUMNS.items():
            existing = {c['name'] for c in inspector.get_columns(table)}
            for name, sql_type in columns:
                if name not in existing:
                    with db.engine.begin() as conn:
                        conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {sql_type}'))
                    logger.info(f"Database upgraded: added column {table}.{name}")

# Must run before the scheduler starts reading schedules
upgrade_database()

# ---------------------------------------------------------------------------
# Global switches
#   pause_bells: bells do not ring, music still plays (e.g. school events)
#   mute_all:    nothing plays at all
# Stored as AppSetting '<name>_until': '' = off, 'forever' = on until switched
# off, or an ISO date-time when it switches itself off.
# ---------------------------------------------------------------------------
SWITCH_NAMES = ('pause_bells', 'mute_all')

def switch_state(name):
    """{'active': bool, 'until': None | 'forever' | 'YYYY-MM-DDTHH:MM'}; expires automatically."""
    from models import AppSetting
    row = db.session.get(AppSetting, f'{name}_until')
    value = row.value if row else ''
    if not value:
        return {'active': False, 'until': None}
    if value != 'forever':
        try:
            until = datetime.fromisoformat(value)
        except ValueError:
            until = None
        if until is None or datetime.now() >= until:
            row.value = ''
            db.session.commit()
            logger.info(f"Switch '{name}' switched itself off (expired: {value})")
            return {'active': False, 'until': None}
    return {'active': True, 'until': value}

def set_switch(name, value):
    from models import AppSetting
    row = db.session.get(AppSetting, f'{name}_until')
    if row is None:
        row = AppSetting(key=f'{name}_until')
        db.session.add(row)
    row.value = value or ''
    db.session.commit()

# Initialize scheduler only once (not in reloader process)
# Flask debug mode spawns two processes: main (worker) and reloader
# WERKZEUG_RUN_MAIN is None in reloader process, 'true' in main worker
# We only want the scheduler in the main worker process
import os
werkzeug_run_main = os.environ.get('WERKZEUG_RUN_MAIN')

# Determine if we should initialize the scheduler
# In debug mode with Flask reloader: only initialize when WERKZEUG_RUN_MAIN == 'true'
# In production (Gunicorn/systemd): WERKZEUG_RUN_MAIN is None, but we're NOT the __main__ module
# The key insight: when running app.py directly, __name__ == '__main__' and Flask spawns reloader
#                  when running via Gunicorn/wsgi, __name__ != '__main__' and no reloader
should_init_scheduler = (
    werkzeug_run_main == 'true' or  # Flask debug worker process
    (werkzeug_run_main is None and __name__ != '__main__')  # Production via Gunicorn/wsgi
)

if should_init_scheduler:
    # Main worker process or production mode - initialize scheduler
    from models import Schedule
    scheduler = SimpleScheduler(app, db, Schedule)
    scheduler.start()
    logger.info("✅ Simple polling scheduler initialized and started")

    # Watch the audio output and log when it becomes unusable / recovers
    threading.Thread(target=_audio_watch_loop, daemon=True, name="AudioWatch").start()
    
    # Register cleanup handlers to ensure scheduler shuts down properly
    def cleanup_scheduler():
        """Clean up scheduler on application exit"""
        if scheduler is not None:
            logger.info("Cleaning up scheduler on exit...")
            try:
                scheduler.stop()
                logger.info("Scheduler shutdown complete")
            except Exception as e:
                logger.error(f"Error during scheduler shutdown: {e}")
    
    # Register cleanup for normal exit
    atexit.register(cleanup_scheduler)
    
    # Register cleanup for signal interrupts (Ctrl+C, kill, etc.)
    def signal_handler(signum, frame):
        """Handle shutdown signals"""
        logger.info(f"Received signal {signum}, shutting down gracefully...")
        cleanup_scheduler()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
else:
    # Reloader process - skip scheduler initialization
    scheduler = None
    logger.info("Skipping scheduler in reloader process")

# The first administrator (taken over from the old credentials.json)
with app.app_context():
    ensure_users()

def init_schedules():
    """Initialize schedules from database"""
    with app.app_context():
        # With SimpleScheduler, no job cleanup needed
        # Schedules are automatically loaded from database each minute
        if scheduler is not None:
            logger.info("✅ SimpleScheduler will automatically load schedules from database")
        
        # Get active schedule list
        active_list = ScheduleList.query.filter_by(is_active=True).first()
        
        # Create default list if none exists
        if not active_list:
            active_list = ScheduleList(name=first_list_name(), is_active=True)
            db.session.add(active_list)
            db.session.commit()
        
        # Load schedules from active list only
        schedules = Schedule.query.filter_by(schedule_list_id=active_list.id).all()
        jobs_added = 0
        for schedule in schedules:
            if add_job_to_scheduler(schedule):
                jobs_added += 1
        logger.info(f"Initialized {jobs_added} schedule jobs from database")

def reload_all_schedules():
    """
    No-op function for compatibility.
    With SimpleScheduler, schedules are automatically loaded from database each minute.
    No need to manually reload - database is the source of truth.
    """
    if scheduler is None:
        return
    logger.info("✅ Schedules will be automatically reloaded from database by SimpleScheduler")

def play_audio(file_path, volume=1.0, kind='bell', label=None):
    """Play one file. Bells pause the music; 'music' files pause for bells.

    Blocks until playback has finished (it is called from its own thread).
    """
    try:
        if kind == 'music':
            audio_engine.play_music_file(file_path, volume, label)
        else:
            audio_engine.play_bell(file_path, volume, label)
    except Exception as e:
        audio_logger.error(f"Error playing audio: {str(e)}", exc_info=True)

def next_bell_after(now):
    """Time of the next bell (not music) later today, or None."""
    plan = cal.day_plan(now.date())
    day_col = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'][plan['weekday']]
    items = []
    if not plan['silent'] and plan['list_id']:
        items += [s for s in Schedule.query.filter_by(schedule_list_id=plan['list_id']).all()
                  if getattr(s, day_col)]
    today = now.strftime('%Y-%m-%d')
    items += [s for s in one_off_schedules() if s.run_date == today]
    hm = now.strftime('%H:%M')
    times = sorted(s.time for s in items
                   if s.schedule_type != 'playlist' and s.effective_kind == 'bell'
                   and not s.is_muted and s.time > hm)
    if not times:
        return None
    return datetime.combine(now.date(), datetime.strptime(times[0], '%H:%M').time())


def playlist_options(data):
    """Duration / stop-before / max tracks / interval / shuffle from a request.
    Returns (dict, error)."""
    out = {}
    def as_int(key, low, high, allow_none=True):
        v = data.get(key)
        if v is None or v == '':
            return None, None if allow_none else f'{key} is required'
        try:
            v = int(v)
        except (TypeError, ValueError):
            return None, 'Invalid number'
        if not low <= v <= high:
            return None, 'Invalid number'
        return v, None
    if 'stop_before' in data:
        v, err = as_int('stop_before', 0, 30)
        if err: return None, err
        out['stop_before'] = v
    if 'playlist_duration' in data:
        v, err = as_int('playlist_duration', 1, 480)
        if err: return None, err
        out['playlist_duration'] = v if v is not None else 60
    if 'max_tracks' in data:
        v, err = as_int('max_tracks', 1, 1000)
        if err: return None, err
        out['max_tracks'] = v
    if 'track_interval' in data:
        v, err = as_int('track_interval', 0, 300)
        if err: return None, err
        out['track_interval'] = v if v is not None else 1
    if 'shuffle_mode' in data:
        out['shuffle_mode'] = bool(data.get('shuffle_mode'))
    return out, None


def playlist_folder_ok(folder_path):
    """True if folder_path is a folder with sound files inside playlists/."""
    if not folder_path:
        return False
    full = APP_ROOT.joinpath(folder_path)
    if not path_is_inside(full, APP_ROOT.joinpath('playlists')) or not full.is_dir():
        return False
    return any(f.suffix.lower() in ALLOWED_AUDIO_EXTENSIONS for f in full.iterdir() if f.is_file())


def play_playlist(schedule_id):
    """Play a playlist schedule (blocks until it ends; runs in its own thread)."""
    try:
        with app.app_context():
            schedule = db.session.get(Schedule, schedule_id)
            if not schedule or schedule.schedule_type != 'playlist':
                playlist_logger.error(f"Invalid playlist schedule ID: {schedule_id}")
                return
            if schedule.is_muted:
                playlist_logger.info(f"Playlist schedule {schedule_id} is muted, skipping")
                return

            folder_path = APP_ROOT.joinpath(schedule.folder_path)
            if not folder_path.exists() or not folder_path.is_dir():
                playlist_logger.error(f"Playlist folder not found: {folder_path}")
                return

            audio_files = []
            for ext in ['*.mp3', '*.wav', '*.ogg', '*.m4a', '*.flac']:
                audio_files.extend(list(folder_path.glob(ext)))
                audio_files.extend(list(folder_path.glob(ext.upper())))
            if not audio_files:
                playlist_logger.warning(f"No audio files found in playlist folder: {folder_path}")
                return

            # Sort alphabetically first to ensure consistent order, then shuffle if enabled
            audio_files = sorted(set(audio_files), key=lambda f: f.name.lower())
            if schedule.shuffle_mode:
                random.shuffle(audio_files)

            duration = schedule.playlist_duration or 60
            if schedule.stop_before is not None:
                # play until the next bell, stopping a little before it
                now = datetime.now()
                nxt = next_bell_after(now)
                if nxt is not None:
                    duration = (nxt - now).total_seconds() / 60 - schedule.stop_before
                    if duration < 0.5:
                        playlist_logger.info(f"Playlist {schedule_id}: next bell too close, not starting")
                        return
                playlist_logger.info(f"Playlist {schedule_id} plays until the next bell: "
                                     f"{duration:.1f} min")
            args = dict(files=audio_files, label=folder_path.name,
                        duration_minutes=duration,
                        track_interval=schedule.track_interval, max_tracks=schedule.max_tracks,
                        shuffle=schedule.shuffle_mode,
                        volume=schedule.volume if schedule.volume is not None else 1.0)
        audio_engine.play_playlist(**args)
    except Exception as e:
        playlist_logger.error(f"Error starting playlist {schedule_id}: {str(e)}", exc_info=True)

@app.route('/audio/<path:filename>')
@login_required
def serve_audio(filename):
    """Serve audio files for preview"""
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

LANGUAGES = ('hu', 'en')
LANG_COOKIE = 'lang'


def default_lang():
    """The school's default language (Settings), Hungarian if not set."""
    try:
        row = db.session.get(AppSetting, 'default_lang')
        if row and row.value in LANGUAGES:
            return row.value
    except Exception:
        pass
    return 'hu'


def first_list_name():
    """Name of the schedule list made on a fresh install."""
    return 'Normál' if default_lang() == 'hu' else 'Normal'


def get_lang():
    """Language of this browser: chosen in this session, else remembered in a
    cookie, else the school's default."""
    lang = session.get('lang')
    if lang in LANGUAGES:
        return lang
    lang = request.cookies.get(LANG_COOKIE)
    if lang in LANGUAGES:
        return lang
    return default_lang()


@app.route('/set-language/<lang>')
def set_language(lang):
    """Switch the language of this browser (remembered for a year)."""
    if lang not in LANGUAGES:
        return jsonify({'success': False, 'error': 'Unknown language'}), 400
    session['lang'] = lang
    resp = jsonify({'success': True})
    resp.set_cookie(LANG_COOKIE, lang, max_age=365 * 24 * 3600, samesite='Lax')
    return resp


@app.route('/settings/default_language', methods=['POST'])
@login_required
def set_default_language():
    lang = (request.get_json(silent=True) or {}).get('lang')
    if lang not in LANGUAGES:
        return jsonify({'success': False, 'error': 'Unknown language'}), 400
    row = db.session.get(AppSetting, 'default_lang') or AppSetting(key='default_lang')
    row.value = lang
    db.session.add(row)
    db.session.commit()
    logger.info(f"Default language set to {lang} (by {session.get('username')})")
    return jsonify({'success': True})


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET':
        if 'logged_in' in session:
            return redirect(url_for('index'))
        current_lang = get_lang()
        translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
        js_translations = json.dumps({
            'login': translations.get('login', {})
        })
        return render_template('login.html', 
                               translations=translations,
                               current_lang=current_lang,
                               js_translations=js_translations)

    auth_logger.info("Login attempt received")
    data = request.get_json()
    auth_logger.debug(f"Received login data from user")
    username = data.get('username')
    password = data.get('password')
    auth_logger.debug(f"Login attempt for username: {username}")

    user = check_credentials(username, password)
    if user:
        session.clear()
        session['logged_in'] = True
        session['user_id'] = user.id
        session['username'] = user.username
        session['role'] = user.role
        auth_logger.info(f"Successful login for user: {username}")
        return jsonify({'success': True})
    auth_logger.warning(f"Failed login attempt for username: {username}")
    return jsonify({'success': False, 'error': 'Invalid username or password'})

@app.route('/manual')
@login_required
def manual():
    # Render the manual page with current language translations
    current_lang = get_lang()
    translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
    return render_template('manual.html', 
                           translations=translations,
                           current_lang=current_lang)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/settings')
@login_required
def settings():
    current_lang = get_lang()
    translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
    js_translations = json.dumps({
        'settings': translations.get('settings', {})
    })
    return render_template('settings.html', 
                           translations=translations,
                           current_lang=current_lang,
                           default_lang=default_lang(),
                           username=session.get('username', ''),
                           is_admin=is_admin(),
                           js_translations=js_translations)

@app.route('/settings/update', methods=['POST'])
@login_required
def update_settings():
    data = request.get_json(silent=True) or {}
    new_username = str(data.get('newUsername') or '').strip()
    current_password = data.get('currentPassword') or ''
    new_password = data.get('newPassword') or ''
    if not new_username:
        return jsonify({'success': False, 'error': 'Username is required'})
    if new_password and len(new_password) < 4:
        return jsonify({'success': False, 'error': 'The new password is too short (at least 4 characters)'})

    user = db.session.get(User, session.get('user_id'))
    if not user or not check_credentials(user.username, current_password):
        return jsonify({'success': False, 'error': 'Invalid current password'})
    if len(new_username) > 50:
        return jsonify({'success': False, 'error': 'The username is too long'})
    if new_username != user.username and User.query.filter_by(username=new_username).first():
        return jsonify({'success': False, 'error': 'This username is already taken'})
    try:
        old_name = user.username
        user.username = new_username
        if new_password:
            set_password(user, new_password)
        db.session.commit()
        session['username'] = new_username
        logger.info(f"👤 Own login details changed: {old_name} -> {new_username}"
                    f"{' (new password)' if new_password else ''}")
        return jsonify({'success': True, 'requireRelogin': False})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)})


# ------------------------------------------------------------------ users
def is_admin():
    return session.get('role') == 'admin'


# What an operator ("Kezelő") may open. Everything else is refused, so a
# feature added later is admin-only unless it is listed here.
OPERATOR_ENDPOINTS = {
    'static', 'login', 'logout', 'set_language', 'index', 'get_status',
    'change_switch', 'calendar_play_anyway', 'play_now', 'now_playing_control',
    'settings', 'update_settings', 'today_bells', 'manual',
}


@app.before_request
def check_user_and_role():
    if not session.get('logged_in'):
        return None
    # Load the user on every request: a deleted user or a changed role
    # takes effect at once, also in browsers that are already logged in.
    user = None
    if session.get('user_id'):
        user = db.session.get(User, session['user_id'])
    elif session.get('username'):        # logged in before this version
        user = User.query.filter_by(username=session['username']).first()
    if not user:
        session.clear()
        if request.endpoint in ('static', 'login'):
            return None
        if request.method == 'GET' and request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html':
            return redirect(url_for('login'))
        return jsonify({'success': False, 'error': 'Login required'}), 401
    session['user_id'], session['username'], session['role'] = user.id, user.username, user.role
    if user.role != 'admin' and request.endpoint not in OPERATOR_ENDPOINTS:
        if request.method == 'GET' and request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html':
            return redirect(url_for('index'))
        return jsonify({'success': False, 'error': 'Only an administrator can do this'}), 403
    return None


@app.after_request
def log_changes(response):
    """Who changed what: every successful change is written to the log."""
    if (request.method in ('POST', 'DELETE') and response.status_code < 400
            and session.get('username') and request.endpoint not in ('login', 'get_status')):
        logger.info(f"✎ {session.get('username')}: {request.method} {request.path}")
    return response


def _admins_left(excluding=None):
    q = User.query.filter_by(role='admin')
    if excluding is not None:
        q = q.filter(User.id != excluding)
    return q.count()


@app.route('/today')
@login_required
def today_bells():
    """Today's bells and music, in time order (the operator's list)."""
    now = datetime.now()
    plan = cal.day_plan(now.date())
    day_col = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'][plan['weekday']]
    items = []
    if not plan['silent'] and plan['list_id']:
        items += [s for s in Schedule.query.filter_by(schedule_list_id=plan['list_id']).all()
                  if getattr(s, day_col)]
    today = now.strftime('%Y-%m-%d')
    items += [s for s in one_off_schedules() if s.run_date == today]
    out = []
    for s in sorted(items, key=lambda x: x.time):
        if s.schedule_type == 'playlist':
            name = (s.folder_path or '').split('/')[-1]
        else:
            name = os.path.splitext(s.filename or '')[0]
        out.append({'time': s.time, 'name': s.label or name, 'kind': s.effective_kind,
                    'muted': bool(s.is_muted), 'one_off': bool(s.run_date),
                    'done': s.time <= now.strftime('%H:%M'),
                    'missing': not schedule_source_exists(s)})
    return jsonify({'items': out, 'silent': plan['silent'], 'reason': plan['reason'],
                    'note': plan.get('note') or ''})


@app.route('/users', methods=['GET'])
@login_required
def list_users():
    users = User.query.order_by(User.username).all()
    return jsonify({'users': [u.to_dict() for u in users], 'me': session.get('user_id')})


@app.route('/users', methods=['POST'])
@login_required
def create_user():
    data = request.get_json(silent=True) or {}
    username = str(data.get('username') or '').strip()
    password = data.get('password') or ''
    role = data.get('role')
    if not username:
        return jsonify({'success': False, 'error': 'Username is required'}), 400
    if len(username) > 50:
        return jsonify({'success': False, 'error': 'The username is too long'}), 400
    if role not in ROLES:
        return jsonify({'success': False, 'error': 'Invalid role'}), 400
    if len(password) < 4:
        return jsonify({'success': False, 'error': 'The new password is too short (at least 4 characters)'}), 400
    if User.query.filter_by(username=username).first():
        return jsonify({'success': False, 'error': 'This username is already taken'}), 400
    user = User(username=username, role=role)
    set_password(user, password)
    db.session.add(user)
    db.session.commit()
    logger.info(f"👤 User created: {username} ({role}) by {session.get('username')}")
    return jsonify({'success': True, 'user': user.to_dict()})


@app.route('/users/<int:user_id>', methods=['POST'])
@login_required
def update_user(user_id):
    """Change a user's role and/or give a new password."""
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({'success': False, 'error': 'User not found'}), 404
    data = request.get_json(silent=True) or {}
    role = data.get('role')
    password = data.get('password') or ''
    if role is not None:
        if role not in ROLES:
            return jsonify({'success': False, 'error': 'Invalid role'}), 400
        if user.role == 'admin' and role != 'admin' and not _admins_left(excluding=user.id):
            return jsonify({'success': False, 'error': 'There must be at least one administrator'}), 400
        user.role = role
    if password:
        if len(password) < 4:
            return jsonify({'success': False, 'error': 'The new password is too short (at least 4 characters)'}), 400
        set_password(user, password)
    db.session.commit()
    logger.info(f"👤 User changed: {user.username} (role {user.role}"
                f"{', new password' if password else ''}) by {session.get('username')}")
    return jsonify({'success': True, 'user': user.to_dict()})


@app.route('/users/<int:user_id>', methods=['DELETE'])
@login_required
def delete_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({'success': False, 'error': 'User not found'}), 404
    if user.id == session.get('user_id'):
        return jsonify({'success': False, 'error': 'You cannot delete yourself'}), 400
    if user.role == 'admin' and not _admins_left(excluding=user.id):
        return jsonify({'success': False, 'error': 'There must be at least one administrator'}), 400
    db.session.delete(user)
    db.session.commit()
    logger.info(f"👤 User deleted: {user.username} by {session.get('username')}")
    return jsonify({'success': True})

CSV_DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
CSV_DAY_ALIASES = {
    'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3, 'friday': 4, 'saturday': 5, 'sunday': 6,
    'hétfő': 0, 'kedd': 1, 'szerda': 2, 'csütörtök': 3, 'péntek': 4, 'szombat': 5, 'vasárnap': 6,
    'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6,
    'h': 0, 'k': 1, 'sze': 2, 'cs': 3, 'p': 4, 'szo': 5, 'v': 6,
}
CSV_COLUMNS = ['Schedule List Name', 'Audio File', 'Time', 'Days', 'Is Muted', 'Created Date',
               'Type', 'Folder', 'Kind', 'Volume', 'Label',
               'Playlist Duration', 'Max Tracks', 'Track Interval', 'Shuffle', 'Stop Before Bell']


@app.route('/settings/export_csv')
@login_required
def export_schedules_csv():
    """The active list as a CSV file (opens in Excel). Single files and
    playlists, with volume, type and name, so it can be imported again."""
    try:
        active_list = ScheduleList.query.filter_by(is_active=True).first()
        if not active_list:
            return jsonify({'success': False, 'error': 'No active schedule list found'})
        schedules = Schedule.query.filter_by(schedule_list_id=active_list.id).order_by(Schedule.time).all()

        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(CSV_COLUMNS)
        for s in schedules:
            flags = [s.monday, s.tuesday, s.wednesday, s.thursday, s.friday, s.saturday, s.sunday]
            days = ', '.join(CSV_DAY_NAMES[i] for i, on in enumerate(flags) if on) or 'No days selected'
            is_playlist = s.schedule_type == 'playlist'
            writer.writerow([
                active_list.name,
                '' if is_playlist else (s.filename or ''),
                s.time,
                days,
                'Yes' if s.is_muted else 'No',
                s.created_at.strftime('%Y-%m-%d %H:%M:%S') if s.created_at else '',
                'playlist' if is_playlist else 'file',
                (s.folder_path or '') if is_playlist else '',
                s.effective_kind,
                round((s.volume if s.volume is not None else 1.0) * 100),
                s.label or '',
                s.playlist_duration if is_playlist and s.playlist_duration is not None else '',
                s.max_tracks if is_playlist and s.max_tracks is not None else '',
                s.track_interval if is_playlist and s.track_interval is not None else '',
                ('Yes' if s.shuffle_mode else 'No') if is_playlist else '',
                s.stop_before if is_playlist and s.stop_before is not None else '',
            ])
        # BOM: Excel then shows accented letters correctly
        csv_content = '﻿' + output.getvalue()
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"audio_schedules_{active_list.name}_{timestamp}.csv"
        response = make_response(csv_content.encode('utf-8'))
        response.headers['Content-Type'] = 'text/csv; charset=utf-8'
        from urllib.parse import quote
        response.headers['Content-Disposition'] = (
            f"attachment; filename=\"audio_schedules_{timestamp}.csv\"; filename*=UTF-8''{quote(filename)}")
        return response
    except Exception as e:
        return jsonify({'success': False, 'error': f'Export failed: {str(e)}'})


def _csv_int(value, default=None, low=None, high=None):
    try:
        v = int(float(str(value).strip().replace(',', '.')))
    except (TypeError, ValueError):
        return default
    if (low is not None and v < low) or (high is not None and v > high):
        return default
    return v


def _csv_volume(value):
    """'80', '80%', '0.8' or '0,8' -> 0.8; empty -> 1.0."""
    text = str(value or '').strip().replace('%', '').replace(',', '.')
    if not text:
        return 1.0
    try:
        v = float(text)
    except ValueError:
        return None
    if v > 1.0 or text.isdigit():
        v = v / 100.0
    return v if 0.0 <= v <= 1.0 else None


@app.route('/settings/import_csv', methods=['POST'])
@login_required
def import_schedules_csv():
    """Replace the active list's weekly schedules with the rows of a CSV file.

    Reads the files written by this version and by the original program
    (whose playlist rows carry no folder and are skipped with a note).
    Comma or semicolon separated (Excel), English or Hungarian day names.
    Missing sound files do not stop the import: they are shown as warnings.
    """
    try:
        if 'csv_file' not in request.files:
            return jsonify({'success': False, 'error': 'No file uploaded'})
        file = request.files['csv_file']
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'})
        if not file.filename.lower().endswith('.csv'):
            return jsonify({'success': False, 'error': 'File must be a CSV file'})
        active_list = ScheduleList.query.filter_by(is_active=True).first()
        if not active_list:
            return jsonify({'success': False, 'error': 'No active schedule list found'})

        raw = file.read()
        try:
            content = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            content = raw.decode('cp1250')      # older Excel on Hungarian Windows
        try:
            dialect = csv.Sniffer().sniff(content.split('\n', 1)[0], delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(StringIO(content), dialect=dialect)
        fields = [f.strip() for f in (reader.fieldnames or [])]
        reader.fieldnames = fields
        missing_headers = [h for h in ('Time', 'Days') if h not in fields]
        if 'Audio File' not in fields and 'Folder' not in fields:
            missing_headers.insert(0, 'Audio File')
        if missing_headers:
            return jsonify({'success': False, 'error': f'Missing required columns: {", ".join(missing_headers)}'})

        new_schedules, skipped = [], []
        for row_num, row in enumerate(reader, start=2):
            row = {k: (v or '').strip() for k, v in row.items() if k}
            if not any(row.values()):
                continue                                   # empty line
            kind_of_row = (row.get('Type') or '').lower()
            is_playlist = kind_of_row == 'playlist' or (not row.get('Audio File') and row.get('Folder'))
            audio_file = row.get('Audio File', '')
            folder = row.get('Folder', '')
            if is_playlist:
                if not path_is_inside(APP_ROOT.joinpath(folder), APP_ROOT.joinpath('playlists')):
                    return jsonify({'success': False, 'error': f'Row {row_num}: Playlist folder not found'})
            elif not audio_file:
                # the original program exported playlists without their folder
                skipped.append(row_num)
                continue
            elif safe_audio_filename(audio_file) != audio_file:
                return jsonify({'success': False, 'error': f'Row {row_num}: Invalid file name'})

            time_str = normalize_time(row.get('Time', ''))
            if not time_str:
                return jsonify({'success': False, 'error': f'Row {row_num}: Invalid time format. Use HH:MM (e.g., 14:30)'})

            days = set()
            days_str = row.get('Days', '').lower()
            if days_str and days_str != 'no days selected':
                for name in [d.strip() for d in days_str.replace(';', ',').split(',') if d.strip()]:
                    if name not in CSV_DAY_ALIASES:
                        return jsonify({'success': False, 'error': f'Row {row_num}: Invalid day name "{name}". Use Monday, Tuesday, etc.'})
                    days.add(CSV_DAY_ALIASES[name])

            volume = _csv_volume(row.get('Volume'))
            if volume is None:
                return jsonify({'success': False, 'error': f'Row {row_num}: Volume must be 0-100'})
            kind = (row.get('Kind') or '').lower()
            kind = kind if kind in ('bell', 'music') else ('music' if is_playlist else 'bell')
            new_schedules.append(dict(
                schedule_type='playlist' if is_playlist else 'single_file',
                filename=None if is_playlist else audio_file,
                folder_path=folder if is_playlist else None,
                time=time_str,
                monday=0 in days, tuesday=1 in days, wednesday=2 in days, thursday=3 in days,
                friday=4 in days, saturday=5 in days, sunday=6 in days,
                is_muted=row.get('Is Muted', '').lower() in ('yes', 'true', '1', 'igen'),
                volume=volume, kind=kind, label=row.get('Label') or None,
                playlist_duration=_csv_int(row.get('Playlist Duration'), 60 if is_playlist else None, 1, 1440) if is_playlist else None,
                max_tracks=_csv_int(row.get('Max Tracks'), None, 1, 10000) if is_playlist else None,
                track_interval=_csv_int(row.get('Track Interval'), 1, 0, 3600) if is_playlist else 1,
                shuffle_mode=(row.get('Shuffle', 'yes').lower() in ('yes', 'true', '1', 'igen', '')) if is_playlist else True,
                stop_before=_csv_int(row.get('Stop Before Bell'), None, 0, 30) if is_playlist else None,
            ))

        if not new_schedules:
            return jsonify({'success': False, 'error': 'No valid schedules found in CSV file'})

        try:
            backup_database('import')
            # weekly schedules of the active list are replaced (one-off ones stay)
            Schedule.query.filter_by(schedule_list_id=active_list.id).delete()
            for data in new_schedules:
                db.session.add(Schedule(schedule_list_id=active_list.id, **data))
            db.session.commit()
            logger.info(f"CSV import: {len(new_schedules)} schedules into '{active_list.name}', "
                        f"{len(skipped)} rows skipped (by {session.get('username')})")
            missing = sum(1 for d in new_schedules if not schedule_source_exists(d))
            return jsonify({'success': True, 'imported': len(new_schedules),
                            'skipped_rows': skipped, 'missing_files': missing,
                            'message': f'Successfully imported {len(new_schedules)} schedules. Existing schedules were replaced.'})
        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'error': f'Database error: {str(e)}'})
    except Exception as e:
        return jsonify({'success': False, 'error': f'Import failed: {str(e)}'})


def resolve_audio_path(name):
    """Path of an uploaded sound file. Accented letters may be stored in
    two Unicode forms (a Mac writes "ő" differently): either form is found."""
    import unicodedata
    folder = app.config['UPLOAD_FOLDER']
    for form in (name, unicodedata.normalize('NFC', name or ''), unicodedata.normalize('NFD', name or '')):
        path = os.path.join(folder, form)
        if form and os.path.isfile(path):
            return path
    return os.path.join(folder, name or '')


def schedule_source_exists(item):
    """True if the sound file (or playlist folder) of a schedule exists.
    `item` is a Schedule or a dict with the same fields."""
    get = (lambda k: item.get(k)) if isinstance(item, dict) else (lambda k: getattr(item, k))
    if get('schedule_type') == 'playlist':
        return playlist_folder_ok(get('folder_path') or '')
    name = get('filename') or ''
    return bool(name) and os.path.isfile(resolve_audio_path(name))


@app.route('/')
@login_required
def index():
    if not is_admin():
        return operator_page()
    # Get list of uploaded files
    uploaded_files = []
    if os.path.exists(app.config['UPLOAD_FOLDER']):
        uploaded_files = [f for f in os.listdir(app.config['UPLOAD_FOLDER']) 
                        if os.path.isfile(os.path.join(app.config['UPLOAD_FOLDER'], f))
                        and f != '.gitkeep']  # Exclude .gitkeep file
    
    # Get current language from session or default to English
    current_lang = get_lang()
    translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
    
    # Pre-serialize the translations data needed for JavaScript
    js_translations = json.dumps({
           'navigation': translations['navigation'],
        'days_list': translations['schedule']['days_list'],
        'kind': translations.get('kind', {}),
        'once': translations.get('once', {}),
        'days_ui': translations.get('days_ui', {}),
        'play_now': translations.get('play_now', {}),
           'current_schedules': translations['current_schedules'],
           'schedule_lists': translations.get('schedule_lists', {}),
           'playlist': translations.get('playlist', {}),
           'modals': translations['modals']
    })
    
    return render_template('index.html', 
                           uploaded_files=uploaded_files,
                           translations=translations,
                           current_lang=current_lang,
                           js_translations=js_translations)

def operator_page():
    """The operator's ("Kezelő") start page: today's bells and playing a
    sound on the speakers. Switches and "now playing" are in the top bar."""
    current_lang = get_lang()
    translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
    folder = app.config['UPLOAD_FOLDER']
    files = sorted((f for f in os.listdir(folder)
                    if os.path.isfile(os.path.join(folder, f)) and safe_audio_filename(f) == f),
                   key=lambda f: f.lower()) if os.path.isdir(folder) else []
    return render_template('operator.html', translations=translations,
                           current_lang=current_lang, files=files,
                           js_translations=json.dumps({'play_now': translations.get('play_now', {}),
                                                       'operator': translations.get('operator', {}),
                                                       'modals': translations['modals']}))

ALLOWED_AUDIO_EXTENSIONS = {'.mp3', '.wav', '.ogg', '.m4a', '.flac'}

import re
_TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')

def is_valid_time(value):
    """True for a 24-hour 'HH:MM' time such as '07:05' or '23:59'.

    The scheduler compares times as text, so '7:5' would never ring.
    """
    return isinstance(value, str) and bool(_TIME_RE.match(value))

def normalize_time(value):
    """Turn '7:30', '07:30' or '07:30:00' (as Excel may write it) into '07:30'.

    Returns None if it is not a real time of day.
    """
    m = re.match(r'^\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*$', value or '')
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"

def is_valid_days(days):
    """True for a non-empty list of weekday numbers 0 (Monday) .. 6 (Sunday)."""
    return (isinstance(days, list) and len(days) > 0 and
            all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in days))

def safe_audio_filename(name):
    """Return a plain audio file name that stays inside the uploads folder, or None.

    Accented (e.g. Hungarian) names are kept as they are; only directory parts,
    hidden files and non-audio extensions are refused.
    """
    if not name or '\x00' in name:
        return None
    name = name.replace('\\', '/').split('/')[-1].strip()
    if not name or name.startswith('.'):
        return None
    if os.path.splitext(name)[1].lower() not in ALLOWED_AUDIO_EXTENSIONS:
        return None
    return name

def path_is_inside(path, folder):
    """True if path (after resolving '..' and links) lies inside folder."""
    folder = os.path.realpath(folder)
    return os.path.commonpath([os.path.realpath(path), folder]) == folder

@app.route('/upload', methods=['POST'])
@login_required
def upload_file():
    if 'audio' not in request.files:
        return jsonify({'error': 'No file part'}), 400

    file = request.files['audio']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400

    if file:
        filename = safe_audio_filename(file.filename)
        if not filename:
            logger.warning(f"Upload refused (not an allowed audio file name): {file.filename!r}")
            return jsonify({'error': 'Only audio files (mp3, wav, ogg, m4a, flac) can be uploaded'}), 400
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        if not path_is_inside(file_path, app.config['UPLOAD_FOLDER']):
            return jsonify({'error': 'Invalid file name'}), 400
        file.save(file_path)
        logger.info(f"Audio file uploaded successfully: {filename}")
        return jsonify({'success': True, 'filename': filename})

def add_job_to_scheduler(schedule):
    """
    Validate schedule before adding to database.
    With SimpleScheduler, no manual job registration needed - automatically loaded from DB.
    """
    # Skip if scheduler not initialized (reloader process)
    if scheduler is None:
        return True
    
    # Skip muted schedules
    if schedule.is_muted:
        return True
    
    # Validate based on schedule type
    if schedule.schedule_type == 'playlist':
        return add_playlist_job_to_scheduler(schedule)
    else:
        return add_single_file_job_to_scheduler(schedule)

def add_single_file_job_to_scheduler(schedule):
    """
    Validate single file schedule.
    With SimpleScheduler, no job registration needed - schedules loaded from DB automatically.
    """
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], schedule.filename)
    if not os.path.exists(file_path):
        logger.warning(f"Audio file not found for schedule {schedule.id}: {file_path}")
        return False
    return True

def add_playlist_job_to_scheduler(schedule):
    """
    Validate playlist schedule.
    With SimpleScheduler, no job registration needed - schedules loaded from DB automatically.
    """
    # Validate folder exists
    folder_path = APP_ROOT.joinpath(schedule.folder_path)
    if not folder_path.exists() or not folder_path.is_dir():
        logger.warning(f"Playlist folder not found for schedule {schedule.id}: {folder_path}")
        return False
    
    # Check for audio files
    audio_files = []
    for ext in ['*.mp3', '*.wav', '*.ogg', '*.m4a', '*.flac']:
        audio_files.extend(list(folder_path.glob(ext)))
        audio_files.extend(list(folder_path.glob(ext.upper())))
    
    if not audio_files:
        logger.warning(f"No audio files found in playlist folder for schedule {schedule.id}: {folder_path}")
        return False
    
    return True

@app.route('/schedule', methods=['POST'])
@login_required
def schedule_audio():
    data = request.json
    filename = data.get('filename')
    schedule_data = data.get('schedule', [])[0]  # Get the first schedule entry
    
    if not filename or not schedule_data:
        return jsonify({'error': 'Invalid schedule data'}), 400

    # Only plain file names from the uploads folder may be scheduled
    if safe_audio_filename(filename) != filename:
        return jsonify({'error': 'Invalid file name'}), 400

    time = schedule_data.get('time')
    days = schedule_data.get('days', [])
    run_date = schedule_data.get('date') or None

    if not time or not (days or run_date):
        return jsonify({'error': 'Missing time or days'}), 400
    if not is_valid_time(time):
        return jsonify({'error': 'Invalid time, use HH:MM (00:00-23:59)'}), 400
    if run_date:
        run_date, err = parse_one_off(run_date, time)
        if err:
            return jsonify({'error': err}), 400
        days = []
    elif not is_valid_days(days):
        return jsonify({'error': 'Invalid days'}), 400
    kind = data.get('kind') or 'bell'
    if kind not in ('bell', 'music'):
        return jsonify({'error': 'Invalid kind'}), 400

    # Get active schedule list
    active_list = ScheduleList.query.filter_by(is_active=True).first()
    
    # Create default list if none exists
    if not active_list:
        active_list = ScheduleList(name=first_list_name(), is_active=True)
        db.session.add(active_list)
        db.session.commit()

    # Create new schedule in database
    schedule = Schedule(
        # one-off schedules belong to no list: they play whatever list is active
        schedule_list_id=None if run_date else active_list.id,
        run_date=run_date,
        label=str(data.get('label') or '').strip()[:100] or None,
        filename=filename,
        time=time,
        monday=0 in days,
        tuesday=1 in days,
        wednesday=2 in days,
        thursday=3 in days,
        friday=4 in days,
        saturday=5 in days,
        sunday=6 in days,
        kind=kind
    )

    db.session.add(schedule)
    db.session.commit()

    # Add to scheduler
    if add_job_to_scheduler(schedule):
        logger.info(f"Single file schedule added successfully: {filename} at {time} "
                    f"{'on ' + run_date + ' (one-off)' if run_date else 'on days ' + str(days)}")
        return jsonify({'success': True, 'id': schedule.id})
    else:
        db.session.delete(schedule)
        db.session.commit()
        logger.error(f"Failed to add schedule - audio file not found: {filename}")
        return jsonify({'error': 'Audio file not found'}), 404

@app.route('/add_playlist_schedule', methods=['POST'])
@login_required
def add_playlist_schedule():
    """Add a new playlist schedule"""
    try:
        data = request.json
        folder_path = data.get('folder_path')
        time = data.get('time')
        days = data.get('days', [])
        playlist_duration = data.get('playlist_duration')
        max_tracks = data.get('max_tracks')
        track_interval = data.get('track_interval', 1)
        shuffle_mode = data.get('shuffle_mode', True)
        
        opts, err = playlist_options({k: data[k] for k in ('stop_before', 'max_tracks', 'track_interval') if k in data})
        if err:
            return jsonify({'error': err}), 400
        stop_before = opts.get('stop_before') if 'stop_before' in data else 1   # default: until the next bell
        max_tracks = opts.get('max_tracks')
        track_interval = opts.get('track_interval', 1) if 'track_interval' in opts else 1
        # Set default duration if not provided or None
        if playlist_duration is None or playlist_duration == '':
            playlist_duration = 60  # Default to 60 minutes
        else:
            try:
                playlist_duration = int(playlist_duration)
                if playlist_duration <= 0:
                    playlist_duration = 60
            except (ValueError, TypeError):
                playlist_duration = 60
        
        run_date = data.get('date') or None
        if not folder_path or not time or not (days or run_date):
            return jsonify({'error': 'Missing required fields: folder_path, time, or days'}), 400
        if not is_valid_time(time):
            return jsonify({'error': 'Invalid time, use HH:MM (00:00-23:59)'}), 400
        if run_date:
            run_date, err = parse_one_off(run_date, time)
            if err:
                return jsonify({'error': err}), 400
            days = []
        elif not is_valid_days(days):
            return jsonify({'error': 'Invalid days'}), 400
        
        # Validate folder exists and has audio files
        full_folder_path = APP_ROOT.joinpath(folder_path)
        # Playlists may only come from folders inside the playlists/ directory
        if not path_is_inside(full_folder_path, APP_ROOT.joinpath('playlists')):
            return jsonify({'error': 'Playlist folder not found'}), 400
        if not full_folder_path.exists() or not full_folder_path.is_dir():
            return jsonify({'error': 'Playlist folder not found'}), 400
        
        # Count audio files
        audio_files = []
        for ext in ['*.mp3', '*.wav', '*.ogg', '*.m4a', '*.flac']:
            audio_files.extend(list(full_folder_path.glob(ext)))
            audio_files.extend(list(full_folder_path.glob(ext.upper())))
        
        if not audio_files:
            return jsonify({'error': 'No audio files found in the selected folder'}), 400
        
        # Get active schedule list
        active_list = ScheduleList.query.filter_by(is_active=True).first()
        if not active_list:
            active_list = ScheduleList(name=first_list_name(), is_active=True)
            db.session.add(active_list)
            db.session.commit()
        
        # Create new playlist schedule
        schedule = Schedule(
            schedule_list_id=None if run_date else active_list.id,
            run_date=run_date,
            schedule_type='playlist',
            folder_path=folder_path,
            time=time,
            monday=0 in days,
            tuesday=1 in days,
            wednesday=2 in days,
            thursday=3 in days,
            friday=4 in days,
            saturday=5 in days,
            sunday=6 in days,
            playlist_duration=playlist_duration,
            max_tracks=max_tracks,
            track_interval=track_interval,
            shuffle_mode=shuffle_mode,
            stop_before=stop_before,
            label=str(data.get('label') or '').strip()[:100] or None,
        )
        
        db.session.add(schedule)
        db.session.commit()
        
        # Add to scheduler (will be handled by modified scheduler logic)
        if add_job_to_scheduler(schedule):
            logger.info(f"Playlist schedule added successfully: {folder_path} at {time} on days {days}")
            return jsonify({'success': True, 'id': schedule.id})
        else:
            db.session.delete(schedule)
            db.session.commit()
            logger.error(f"Failed to add playlist schedule: {folder_path}")
            return jsonify({'error': 'Failed to schedule playlist'}), 500
            
    except Exception as e:
        logger.error(f"Exception in add_playlist_schedule: {str(e)}")
        return jsonify({'error': f'Failed to add playlist schedule: {str(e)}'}), 500

@app.route('/get_schedules', methods=['GET'])
@login_required
def get_schedules():
    # Get active schedule list
    active_list = ScheduleList.query.filter_by(is_active=True).first()
    
    if not active_list:
        # Create default list if none exists
        active_list = ScheduleList(name=first_list_name(), is_active=True)
        db.session.add(active_list)
        db.session.commit()
    
    # Get schedules ordered by time ascending
    schedules = Schedule.query.filter_by(schedule_list_id=active_list.id).order_by(Schedule.time.asc()).all()
    # One-off schedules (any list), in date order
    one_offs = sorted(one_off_schedules(), key=lambda s: (s.run_date, s.time))
    result = []
    for schedule in schedules + one_offs:
        d = schedule.to_dict()
        d['missing'] = not schedule_source_exists(schedule)   # shown as a red warning
        # a playlist folder that exists but has no sound files in it
        d['empty_folder'] = bool(d['missing'] and schedule.schedule_type == 'playlist'
                                 and schedule.folder_path
                                 and APP_ROOT.joinpath(schedule.folder_path).is_dir())
        if schedule.schedule_type == 'playlist':
            d['end_time'], d['end_note'] = playlist_end_time(schedule, schedules, one_offs)
        result.append(d)
    return jsonify(result)


def playlist_end_time(pl, weekly, one_offs):
    """When a playlist stops ("HH:MM"), as planned, and whether it is
    'bell' (until the next bell) or 'fixed'."""
    def plus(hm, minutes):
        t = datetime.strptime(hm, '%H:%M') + timedelta(minutes=minutes)
        return t.strftime('%H:%M') if t.day == 1 else '23:59'
    fixed = plus(pl.time, pl.playlist_duration or 60)
    if pl.stop_before is None:
        return fixed, 'fixed'
    cols = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    if pl.run_date:
        days = [datetime.strptime(pl.run_date, '%Y-%m-%d').weekday()]
        extra = [s for s in one_offs if s.run_date == pl.run_date]
    else:
        days = [i for i, c in enumerate(cols) if getattr(pl, c)]
        extra = []
    ends = []
    for day in days:
        items = [s for s in weekly if getattr(s, cols[day])] + extra
        later = sorted(s.time for s in items
                       if s.schedule_type != 'playlist' and s.effective_kind == 'bell'
                       and not s.is_muted and s.time > pl.time)
        ends.append(plus(later[0], -pl.stop_before) if later else fixed)
    return (min(ends) if ends else fixed), 'bell'


def next_planned_run(now=None, days_ahead=400):
    """The next schedule that will really play, following the school calendar
    (holidays, Saturday workdays, other lists) and one-off schedules.
    Returns (datetime, schedule) or (None, None)."""
    now = now or datetime.now()
    years = SchoolYear.query.all()
    entries = CalendarEntry.query.all()
    lists = {l.id: l for l in ScheduleList.query.all()}
    active = next((l for l in lists.values() if l.is_active), None)
    play_anyway = cal.play_anyway_today()

    best = (None, None)
    for s in one_off_schedules():
        if s.is_muted:
            continue
        when = s.one_off_datetime()
        if when and when > now and (best[0] is None or when < best[0]):
            best = (when, s)

    weekly = {}
    for s in Schedule.query.filter_by(is_muted=False).filter(
            (Schedule.run_date.is_(None)) | (Schedule.run_date == '')).all():
        weekly.setdefault(s.schedule_list_id, []).append(s)

    for i in range(days_ahead):
        day = now.date() + timedelta(days=i)
        if best[0] is not None and day > best[0].date():
            break
        plan = cal.day_plan(day, years, entries, lists, active, play_anyway)
        if plan['silent']:
            continue
        found = None
        for s in weekly.get(plan['list_id'], []):
            flags = [s.monday, s.tuesday, s.wednesday, s.thursday, s.friday, s.saturday, s.sunday]
            if not flags[plan['weekday']] or not is_valid_time(s.time or ''):
                continue
            h, m = map(int, s.time.split(':'))
            when = datetime(day.year, day.month, day.day, h, m)
            if when <= now:
                continue
            if found is None or when < found[0]:
                found = (when, s)
        if found:
            if best[0] is None or found[0] < best[0]:
                best = found
            break
    return best


@app.route('/status', methods=['GET'])
@login_required
def get_status():
    """Data for the status bar: audio output, next bell, today's plan."""
    active_list = ScheduleList.query.filter_by(is_active=True).first()
    next_item = None
    try:
        run_at, s = next_planned_run()
    except Exception as e:
        logger.error(f"Could not work out the next schedule: {e}", exc_info=True)
        run_at, s = None, None
    if run_at:
        if s.schedule_type == 'playlist':
            label = os.path.basename(s.folder_path or '')
        else:
            label = os.path.splitext(s.filename or '')[0]
        next_item = {
            'time': run_at.strftime('%H:%M'),
            'date': run_at.strftime('%Y-%m-%d'),
            'today': run_at.date() == datetime.now().date(),
            'weekday': run_at.weekday(),
            'label': label,
            'type': s.schedule_type or 'single_file',
            'kind': s.effective_kind,
        }
    today = cal.day_plan(datetime.now().date())
    # Schedules that would fail because their sound file / folder is missing
    missing = 0
    try:
        watched = Schedule.query.filter_by(schedule_list_id=active_list.id, is_muted=False).all() if active_list else []
        watched += [s for s in one_off_schedules() if not s.is_muted and not s.is_expired]
        missing = sum(1 for s in watched if not schedule_source_exists(s))
    except Exception as e:
        logger.error(f"Could not check sound files: {e}")
    return jsonify({
        'missing_files': missing,
        'audio': get_audio_output_status(),
        'next': next_item,
        'active_list': today.get('list_name') or (active_list.name if active_list else None),
        'today': today,
        'year_warning': cal.year_warning(),
        'server_time': datetime.now().strftime('%H:%M'),
        'now_playing': audio_engine.now_playing(),
        'switches': {name: switch_state(name) for name in SWITCH_NAMES},
    })

# ------------------------------------------------------------ schedule builder
def list_uploaded_files():
    folder = app.config['UPLOAD_FOLDER']
    if not os.path.exists(folder):
        return []
    return sorted(f for f in os.listdir(folder)
                  if os.path.isfile(os.path.join(folder, f)) and f != '.gitkeep')


BACKUP_KEEP = 50
BACKUP_THROTTLED = ('delete',)
BACKUP_NAME_RE = re.compile(r'^schedules-(\d{8})-(\d{6})-([a-z-]+?)(?:-\d+)?\.db$')


def backup_database(reason):
    """Copy the database to instance/backups/ before a big change.
    Keeps the newest 30 copies. Returns the file name or None."""
    import shutil
    src = APP_ROOT.joinpath('instance', 'schedules.db')
    if not src.exists():
        return None
    folder = APP_ROOT.joinpath('instance', 'backups')
    folder.mkdir(exist_ok=True)
    # Deleting several items one after the other needs only one backup
    if reason in BACKUP_THROTTLED:
        for f in folder.glob(f'schedules-*-{reason}*.db'):
            m = BACKUP_NAME_RE.match(f.name)
            if m and m.group(3) == reason:
                made = datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S')
                if (datetime.now() - made).total_seconds() < 600:
                    return None
    name = f"schedules-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{reason}.db"
    n = 2
    while folder.joinpath(name).exists():
        name = f"schedules-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{reason}-{n}.db"
        n += 1
    try:
        db.session.commit()
        shutil.copy2(src, folder.joinpath(name))
    except Exception as e:
        logger.error(f"Database backup failed: {e}")
        return None
    old = sorted(folder.glob('schedules-*.db'))[:-BACKUP_KEEP]
    for f in old:
        f.unlink(missing_ok=True)
    logger.info(f"💾 Database backup: {name}")
    return name


@app.route('/builder')
@login_required
def builder_page():
    current_lang = get_lang()
    translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
    lists = ScheduleList.query.order_by(ScheduleList.id).all()
    saved = {}
    for l in lists:
        row = db.session.get(AppSetting, f'builder_{l.id}')
        if row and row.value:
            try:
                saved[l.id] = json.loads(row.value)
            except ValueError:
                pass
    js_translations = json.dumps({
        'builder': translations.get('builder', {}),
        'days_list': translations.get('schedule', {}).get('days_list', {}),
        'days_ui': translations.get('days_ui', {}),
    })
    pl_dir = APP_ROOT.joinpath('playlists')
    folders = sorted(str(d.relative_to(APP_ROOT)) for d in pl_dir.iterdir() if d.is_dir()) if pl_dir.is_dir() else []
    return render_template('builder.html', translations=translations, current_lang=current_lang,
                           js_translations=js_translations, audio_files=list_uploaded_files(),
                           folders=folders,
                           lists=[{'id': l.id, 'name': l.name, 'is_active': l.is_active} for l in lists],
                           saved=saved)


@app.route('/builder/apply', methods=['POST'])
@login_required
def builder_apply():
    """Save the bells worked out by the schedule builder into a list.

    events: [{time: 'HH:MM', filename: '...'}]; replace: delete the list's
    bells first (music and playlists stay); new_list: name of a new list.
    """
    data = request.get_json(silent=True) or {}
    events = data.get('events')
    days = data.get('days')
    if not isinstance(events, list) or not events or len(events) > 200:
        return jsonify({'success': False, 'error': 'Nothing to save'}), 400
    if not is_valid_days(days):
        return jsonify({'success': False, 'error': 'Invalid days'}), 400
    files = set(list_uploaded_files())
    clean, music = [], []
    for ev in events:
        ev = ev if isinstance(ev, dict) else {}
        t, f = ev.get('time'), ev.get('filename')
        lab = str(ev.get('label') or '').strip()[:100] or None
        if not is_valid_time(t or ''):
            return jsonify({'success': False, 'error': f'Invalid time: {t}'}), 400
        if ev.get('folder'):
            # music in a break: a playlist that plays until the next bell
            folder = str(ev['folder'])
            full = APP_ROOT.joinpath(folder)
            if not path_is_inside(full, APP_ROOT.joinpath('playlists')) or not full.is_dir():
                return jsonify({'success': False, 'error': 'Playlist folder not found'}), 400
            opts, err = playlist_options({'stop_before': ev.get('stop_before', 1)})
            if err:
                return jsonify({'success': False, 'error': err}), 400
            music.append((t, folder, lab, opts['stop_before']))
            continue
        if f not in files:
            return jsonify({'success': False, 'error': f'Audio file not found: {f}'}), 400
        clean.append((t, f, lab))
    if not clean:
        return jsonify({'success': False, 'error': 'Nothing to save'}), 400

    new_name = str(data.get('new_list') or '').strip()[:100]
    if new_name:
        target = ScheduleList(name=new_name, is_active=False)
        db.session.add(target)
        db.session.commit()
    else:
        target = db.session.get(ScheduleList, data.get('list_id')) if isinstance(data.get('list_id'), int) else None
        if not target:
            return jsonify({'success': False, 'error': 'Choose a schedule'}), 400

    backup = backup_database('builder')
    removed = 0
    if data.get('replace') and not new_name:
        for s in Schedule.query.filter_by(schedule_list_id=target.id).all():
            if s.run_date:
                continue
            is_bell = s.schedule_type != 'playlist' and s.effective_kind == 'bell'
            # break music is replaced too when the builder adds new break music
            if is_bell or (music and s.schedule_type == 'playlist'):
                db.session.delete(s)
                removed += 1
    for t, f, lab in clean:
        db.session.add(Schedule(
            schedule_list_id=target.id, filename=f, time=t, kind='bell', label=lab,
            monday=0 in days, tuesday=1 in days, wednesday=2 in days, thursday=3 in days,
            friday=4 in days, saturday=5 in days, sunday=6 in days))
    for t, folder, lab, stop in music:
        db.session.add(Schedule(
            schedule_list_id=target.id, schedule_type='playlist', folder_path=folder, time=t,
            label=lab, stop_before=stop, playlist_duration=60, track_interval=1, shuffle_mode=True,
            monday=0 in days, tuesday=1 in days, wednesday=2 in days, thursday=3 in days,
            friday=4 in days, saturday=5 in days, sunday=6 in days))
    # remember the settings, so the list can be rebuilt later (e.g. a new start time)
    settings = data.get('settings')
    if isinstance(settings, dict):
        key = f'builder_{target.id}'
        row = db.session.get(AppSetting, key) or AppSetting(key=key)
        text = json.dumps(settings)
        row.value = text if len(text) <= 4000 else None
        db.session.add(row)
    db.session.commit()
    logger.info(f"🛠  Schedule builder: {len(clean)} bells and {len(music)} break music saved to "
                f"'{target.name}', {removed} old items removed (by {session.get('username')})")
    return jsonify({'success': True, 'list_id': target.id, 'added': len(clean), 'music': len(music),
                    'removed': removed, 'backup': backup})


# ------------------------------------------------------------ backups
@app.route('/backups', methods=['GET'])
@login_required
def list_backups():
    folder = APP_ROOT.joinpath('instance', 'backups')
    items = []
    if folder.exists():
        for f in sorted(folder.glob('schedules-*.db'), reverse=True):
            m = BACKUP_NAME_RE.match(f.name)
            if not m:
                continue
            d, t, reason = m.groups()
            items.append({'name': f.name, 'reason': reason, 'size': f.stat().st_size,
                          'time': f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}"})
    return jsonify({'success': True, 'backups': items})


@app.route('/backups/create', methods=['POST'])
@login_required
def create_backup():
    name = backup_database('manual')
    return jsonify({'success': bool(name), 'name': name})


@app.route('/backups/restore', methods=['POST'])
@login_required
def restore_backup():
    """Put a backup back in place of the current database. The current state
    is backed up first, so a restore can be undone too."""
    import shutil
    name = (request.get_json(silent=True) or {}).get('name', '')
    if not BACKUP_NAME_RE.match(name or ''):
        return jsonify({'success': False, 'error': 'Invalid backup'}), 400
    src = APP_ROOT.joinpath('instance', 'backups', name)
    if not src.is_file():
        return jsonify({'success': False, 'error': 'Invalid backup'}), 404
    before = backup_database('restore')
    replace_database(src)
    ensure_users()
    logger.warning(f"♻️  Database restored from {name} (previous state saved as {before}) "
                   f"by {session.get('username')}")
    return jsonify({'success': True, 'previous': before})


def clean_tmp_folder():
    """Remove temporary backup files left over (e.g. after a power cut)."""
    for f in APP_ROOT.joinpath('instance', 'tmp').glob('tmp*'):
        try:
            if time.time() - f.stat().st_mtime > 3600:
                f.unlink()
        except OSError:
            pass


def replace_database(src):
    """Put the database file `src` in place of the current one."""
    import shutil
    db.session.remove()
    db.engine.dispose()
    shutil.copy2(src, APP_ROOT.joinpath('instance', 'schedules.db'))
    db.engine.dispose()
    upgrade_database()   # an older backup may lack newer columns/tables


# ---------------------------------------------------- full backup (ZIP file)
# Everything needed to set the program up on another computer: the database
# (schedule lists, one-off bells, calendar, settings), the sound files, the
# playlist folders and the login details.
FULL_BACKUP_ID = 'audio-scheduler-full-backup'
FULL_BACKUP_MAX = 4 * 1024 ** 3          # unpacked size limit, 4 GB


def _full_backup_members():
    """(path on disk, name in the ZIP) of the sound files and playlists."""
    out = []
    uploads = APP_ROOT.joinpath(app.config['UPLOAD_FOLDER'])
    if uploads.is_dir():
        for f in sorted(uploads.iterdir()):
            if f.is_file() and safe_audio_filename(f.name) == f.name:
                out.append((f, f'uploads/{f.name}'))
    playlists = APP_ROOT.joinpath('playlists')
    if playlists.is_dir():
        for f in sorted(playlists.rglob('*')):
            rel = f.relative_to(playlists)
            if f.is_file() and len(rel.parts) >= 2 and not any(p.startswith('.') for p in rel.parts):
                out.append((f, 'playlists/' + rel.as_posix()))
    return out


@app.route('/backups/full')
@login_required
def download_full_backup():
    import sqlite3, tempfile, zipfile
    tmpdir = APP_ROOT.joinpath('instance', 'tmp')
    tmpdir.mkdir(exist_ok=True)
    clean_tmp_folder()
    fd, zip_path = tempfile.mkstemp(suffix='.zip', dir=tmpdir)
    os.close(fd)
    db_copy = zip_path + '.db'
    try:
        db.session.commit()
        # a consistent copy even if the scheduler writes meanwhile
        src = sqlite3.connect(str(APP_ROOT.joinpath('instance', 'schedules.db')))
        dst = sqlite3.connect(db_copy)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
        members = _full_backup_members()
        manifest = {
            'id': FULL_BACKUP_ID, 'format': 1,
            'created': datetime.now().isoformat(timespec='seconds'),
            'schedules': Schedule.query.count(),
            'lists': [l.name for l in ScheduleList.query.order_by(ScheduleList.id)],
            'files': len(members),
        }
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
            z.write(db_copy, 'schedules.db')
            for path, name in members:
                # sound files are already compressed
                z.write(path, name, compress_type=zipfile.ZIP_STORED)
    except Exception as e:
        logger.error(f"Full backup failed: {e}")
        for p in (zip_path, db_copy):
            try: os.unlink(p)
            except OSError: pass
        return jsonify({'success': False, 'error': f'Backup failed: {e}'}), 500
    finally:
        try: os.unlink(db_copy)
        except OSError: pass
    logger.info(f"💾 Full backup downloaded ({len(members)} sound files) by {session.get('username')}")
    stamp = datetime.now().strftime('%Y%m%d-%H%M')
    # open, then remove the name: the open file is still sent, and the disk
    # space is freed as soon as the download ends (also if it is cancelled)
    fh = open(zip_path, 'rb')
    os.unlink(zip_path)
    return send_file(fh, mimetype='application/zip', as_attachment=True,
                     download_name=f'hangutemezo-mentes-{stamp}.zip')


def _check_full_backup(z):
    """Return (problem or None, list of (zip member, target path))."""
    import sqlite3
    names = z.namelist()
    if 'manifest.json' not in names or 'schedules.db' not in names:
        return 'This is not a full backup file of this program', []
    try:
        manifest = json.loads(z.read('manifest.json').decode('utf-8'))
    except Exception:
        return 'This is not a full backup file of this program', []
    if manifest.get('id') != FULL_BACKUP_ID:
        return 'This is not a full backup file of this program', []
    if manifest.get('format', 1) > 1:
        return 'The backup was made by a newer version of the program', []
    if sum(i.file_size for i in z.infolist()) > FULL_BACKUP_MAX:
        return 'The backup file is too large', []
    uploads = APP_ROOT.joinpath(app.config['UPLOAD_FOLDER'])
    playlists = APP_ROOT.joinpath('playlists')
    targets = []
    for info in z.infolist():
        name = info.filename
        if info.is_dir() or name in ('manifest.json', 'schedules.db', 'credentials.json'):
            continue
        parts = name.split('/')
        if '..' in parts or name.startswith('/') or '\\' in name or any(p.startswith('.') for p in parts if p):
            return 'The backup file contains an invalid file name', []
        if parts[0] == 'uploads' and len(parts) == 2 and safe_audio_filename(parts[1]) == parts[1]:
            target = uploads.joinpath(parts[1])
        elif parts[0] == 'playlists' and len(parts) >= 3:
            target = playlists.joinpath(*parts[1:])
            if not path_is_inside(target, playlists):
                return 'The backup file contains an invalid file name', []
        else:
            return 'The backup file contains an invalid file name', []
        targets.append((info, target))
    return None, targets


@app.route('/backups/full_restore', methods=['POST'])
@login_required
def restore_full_backup():
    """Set the program up from a full backup ZIP. Sound files and playlist
    folders are added (a file with the same name is overwritten, nothing is
    deleted); the database and the login details are replaced. The current
    database is backed up first, so this can be undone from the list."""
    import shutil, sqlite3, tempfile, zipfile
    from auth import CREDENTIALS_FILE
    upload = request.files.get('backup_file')
    if not upload or not upload.filename:
        return jsonify({'success': False, 'error': 'No file selected'}), 400
    tmpdir = APP_ROOT.joinpath('instance', 'tmp')
    tmpdir.mkdir(exist_ok=True)
    clean_tmp_folder()
    fd, zip_path = tempfile.mkstemp(suffix='.zip', dir=tmpdir)
    os.close(fd)
    db_tmp = zip_path + '.db'
    try:
        upload.save(zip_path)
        if not zipfile.is_zipfile(zip_path):
            return jsonify({'success': False, 'error': 'This is not a full backup file of this program'}), 400
        with zipfile.ZipFile(zip_path) as z:
            problem, targets = _check_full_backup(z)
            if problem:
                return jsonify({'success': False, 'error': problem}), 400
            with open(db_tmp, 'wb') as out:
                shutil.copyfileobj(z.open('schedules.db'), out)
            try:
                c = sqlite3.connect(f'file:{db_tmp}?mode=ro', uri=True)
                ok = c.execute("PRAGMA integrity_check").fetchone()[0] == 'ok'
                tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                c.close()
            except sqlite3.DatabaseError:
                ok, tables = False, set()
            if not ok or not {'schedule', 'schedule_list'} <= tables:
                return jsonify({'success': False, 'error': 'The database in the backup is damaged'}), 400
            cred = None
            if 'credentials.json' in z.namelist():
                try:
                    cred = json.loads(z.read('credentials.json').decode('utf-8'))
                    bytes.fromhex(cred['password'])
                    if not str(cred.get('username', '')).strip():
                        cred = None
                except Exception:
                    cred = None

            before = backup_database('full-restore')
            for info, target in targets:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
        if cred:
            # backup of an older version: its one login becomes the admin
            # (used by ensure_users() below if the database has no users)
            path = APP_ROOT.joinpath(CREDENTIALS_FILE)
            fd2 = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd2, 'w') as f:
                json.dump({'username': cred['username'], 'password': cred['password']}, f)
        replace_database(db_tmp)
        ensure_users()
        me = User.query.filter_by(username=session.get('username')).first()
        relogin = not me
        if me:
            session['user_id'], session['role'] = me.id, me.role
        missing = 0
        for sch in Schedule.query.all():
            if not sch.is_expired and not schedule_source_exists(sch):
                missing += 1
        logger.warning(f"♻️  Full backup restored: {len(targets)} files, database replaced "
                       f"(previous state saved as {before}) by {session.get('username')}")
        if relogin:
            session.clear()
        return jsonify({'success': True, 'files': len(targets), 'schedules': Schedule.query.count(),
                        'missing_files': missing, 'relogin': relogin, 'previous': before})
    except zipfile.BadZipFile:
        return jsonify({'success': False, 'error': 'This is not a full backup file of this program'}), 400
    except Exception as e:
        logger.error(f"Full restore failed: {e}")
        return jsonify({'success': False, 'error': f'Restore failed: {e}'}), 500
    finally:
        for p in (zip_path, db_tmp):
            try: os.unlink(p)
            except OSError: pass


# ------------------------------------------------------------ school calendar
@app.route('/calendar')
@login_required
def calendar_page():
    current_lang = get_lang()
    translations = TRANSLATIONS.get(current_lang, TRANSLATIONS['en'])
    js_translations = json.dumps({
        'calendar': translations.get('calendar', {}),
        'days_list': translations.get('schedule', {}).get('days_list', {}),
    })
    return render_template('calendar.html', translations=translations,
                           current_lang=current_lang, js_translations=js_translations)


def _date_arg(value):
    try:
        return cal.parse_date(value)
    except (TypeError, ValueError):
        return None


@app.route('/calendar/data', methods=['GET'])
@login_required
def calendar_data():
    """School years, entries and the plan of every day between from and to."""
    start = _date_arg(request.args.get('from'))
    end = _date_arg(request.args.get('to'))
    if not start or not end or end < start or (end - start).days > 62:
        return jsonify({'success': False, 'error': 'Invalid date range'}), 400
    years = SchoolYear.query.order_by(SchoolYear.start_date).all()
    entries = CalendarEntry.query.order_by(CalendarEntry.start_date).all()
    lists = {l.id: l for l in ScheduleList.query.all()}
    active = next((l for l in lists.values() if l.is_active), None)
    play_anyway = cal.play_anyway_today()
    days = {}
    d = start
    while d <= end:
        days[d.isoformat()] = cal.day_plan(d, years, entries, lists, active, play_anyway)
        d += timedelta(days=1)
    return jsonify({
        'success': True,
        'years': [y.to_dict() for y in years],
        'entries': [e.to_dict() for e in entries
                    if e.end_date >= start.isoformat() and e.start_date <= end.isoformat()],
        'lists': [{'id': l.id, 'name': l.name, 'is_active': l.is_active} for l in lists.values()],
        'days': days,
        'today': date_today_iso(),
        'year_warning': cal.year_warning(),
    })


def date_today_iso():
    return datetime.now().date().isoformat()


@app.route('/calendar/years', methods=['POST'])
@login_required
def calendar_add_year():
    data = request.get_json(silent=True) or {}
    start, end = _date_arg(data.get('start')), _date_arg(data.get('end'))
    if not start or not end:
        return jsonify({'success': False, 'error': 'Invalid date'}), 400
    if end <= start or (end - start).days > 400:
        return jsonify({'success': False, 'error': 'The last day must be after the first day (within a year)'}), 400
    for y in SchoolYear.query.all():
        if not (end.isoformat() < y.start_date or start.isoformat() > y.end_date):
            return jsonify({'success': False, 'error': 'It overlaps another school year'}), 400
    db.session.add(SchoolYear(start_date=start.isoformat(), end_date=end.isoformat()))
    db.session.commit()
    added = cal.add_public_holidays(start, end) if data.get('holidays', True) else 0
    logger.info(f"📅 School year added: {start} - {end}, {added} public holidays added "
                f"(by {session.get('username')})")
    return jsonify({'success': True, 'holidays_added': added})


@app.route('/calendar/years/<int:year_id>', methods=['DELETE'])
@login_required
def calendar_delete_year(year_id):
    y = db.session.get(SchoolYear, year_id) or abort(404)
    backup_database('year-delete')
    # the automatically added public holidays of that year go too
    for e in CalendarEntry.query.filter_by(auto=True).all():
        if y.start_date <= e.start_date <= y.end_date:
            db.session.delete(e)
    logger.info(f"📅 School year deleted: {y.start_date} - {y.end_date} (by {session.get('username')})")
    db.session.delete(y)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/calendar/entries', methods=['POST'])
@login_required
def calendar_save_entry():
    """Create (no id) or change (with id) a calendar entry."""
    data = request.get_json(silent=True) or {}
    kind = data.get('kind')
    start, end = _date_arg(data.get('start')), _date_arg(data.get('end') or data.get('start'))
    if kind not in cal.KINDS:
        return jsonify({'success': False, 'error': 'Invalid type'}), 400
    if not start or not end or end < start:
        return jsonify({'success': False, 'error': 'Invalid date'}), 400
    if (end - start).days > 366:
        return jsonify({'success': False, 'error': 'Too long'}), 400
    note = str(data.get('note') or '').strip()[:200]
    weekday = list_id = None
    if kind == 'workday':
        weekday = data.get('weekday', 0)
        if not isinstance(weekday, int) or isinstance(weekday, bool) or not 0 <= weekday <= 4:
            return jsonify({'success': False, 'error': 'Invalid weekday'}), 400
    if kind == 'other_list':
        list_id = data.get('list_id')
        if not isinstance(list_id, int) or not db.session.get(ScheduleList, list_id):
            return jsonify({'success': False, 'error': 'Choose a schedule'}), 400
    if data.get('id'):
        entry = db.session.get(CalendarEntry, data.get('id')) or abort(404)
    else:
        entry = CalendarEntry()
        db.session.add(entry)
    entry.kind, entry.start_date, entry.end_date = kind, start.isoformat(), end.isoformat()
    entry.note, entry.weekday, entry.list_id = note, weekday, list_id
    entry.auto = False
    db.session.commit()
    logger.info(f"📅 Calendar entry saved: {kind} {start} - {end} {note!r} (by {session.get('username')})")
    return jsonify({'success': True, 'entry': entry.to_dict()})


@app.route('/calendar/entries/<int:entry_id>', methods=['DELETE'])
@login_required
def calendar_delete_entry(entry_id):
    entry = db.session.get(CalendarEntry, entry_id) or abort(404)
    logger.info(f"📅 Calendar entry deleted: {entry.kind} {entry.start_date} - {entry.end_date} "
                f"{entry.note!r} (by {session.get('username')})")
    db.session.delete(entry)
    db.session.commit()
    return jsonify({'success': True})


@app.route('/calendar/play_anyway', methods=['POST'])
@login_required
def calendar_play_anyway():
    """"Play today anyway" on a holiday; switches itself off at midnight."""
    on = bool((request.get_json(silent=True) or {}).get('on'))
    cal.set_play_anyway(on)
    logger.info(f"📅 Play today anyway: {'ON' if on else 'off'} (by {session.get('username')})")
    return jsonify({'success': True, 'today': cal.day_plan(datetime.now().date())})


@app.route('/switches/<name>', methods=['POST'])
@login_required
def change_switch(name):
    """Turn a global switch on or off.

    JSON: {"mode": "off"} | {"mode": "forever"} |
          {"mode": "until_time", "time": "HH:MM"} (today, or tomorrow if already past) |
          {"mode": "days", "days": N} (until midnight after N days)
    """
    from datetime import timedelta
    if name not in SWITCH_NAMES:
        abort(404)
    data = request.get_json(silent=True) or {}
    mode = data.get('mode')
    now = datetime.now()
    if mode == 'off':
        value = ''
    elif mode == 'forever':
        value = 'forever'
    elif mode == 'until_time':
        t = data.get('time')
        if not is_valid_time(t):
            return jsonify({'success': False, 'error': 'Invalid time, use HH:MM'}), 400
        h, m = map(int, t.split(':'))
        until = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if until <= now:
            until += timedelta(days=1)
        value = until.strftime('%Y-%m-%dT%H:%M')
    elif mode == 'days':
        try:
            days = int(data.get('days'))
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= 365:
            return jsonify({'success': False, 'error': 'Days must be 1-365'}), 400
        until = (now + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
        value = until.strftime('%Y-%m-%dT%H:%M')
    else:
        return jsonify({'success': False, 'error': 'Invalid mode'}), 400

    set_switch(name, value)
    logger.info(f"Switch '{name}' set to: {value or 'off'} (by {session.get('username')})")
    # Muting everything also silences what is playing right now
    if name == 'mute_all' and value:
        audio_engine.stop('bell')
        audio_engine.stop('music')
    if name == 'pause_bells' and value:
        audio_engine.stop('bell')
    return jsonify({'success': True, 'switches': {n: switch_state(n) for n in SWITCH_NAMES}})

@app.route('/play_now', methods=['POST'])
@login_required
def play_now():
    """Play an uploaded file right now on the bell computer's speakers.

    Plays as a bell (music pauses for it). It is a deliberate manual action
    (e.g. a siren for a fire drill), so the pause/mute switches do not block it.
    """
    data = request.get_json(silent=True) or {}
    filename = data.get('filename')
    if not filename or safe_audio_filename(filename) != filename:
        return jsonify({'success': False, 'error': 'Invalid file name'}), 400
    # Accented letters can be stored in two Unicode forms (a Mac writes "ő"
    # differently); accept the name in either form.
    import unicodedata
    file_path = None
    for form in (filename, unicodedata.normalize('NFC', filename), unicodedata.normalize('NFD', filename)):
        candidate = os.path.join(app.config['UPLOAD_FOLDER'], form)
        if os.path.isfile(candidate):
            file_path, filename = candidate, form
            break
    if not file_path:
        return jsonify({'success': False, 'error': 'Audio file not found'}), 404
    logger.info(f"▶️  Manual play on speakers: {filename} (by {session.get('username')})")
    threading.Thread(target=play_audio,
                     args=(file_path, 1.0, 'bell', os.path.splitext(filename)[0]),
                     daemon=True, name="ManualPlay").start()
    return jsonify({'success': True})

@app.route('/now_playing/<target>/<action>', methods=['POST'])
@login_required
def now_playing_control(target, action):
    """Live control of what is playing now. Never changes the saved schedule."""
    if target not in ('music', 'bell'):
        abort(404)
    data = request.get_json(silent=True) or {}
    if action == 'volume':
        try:
            volume = float(data.get('volume'))
        except (TypeError, ValueError):
            return jsonify({'success': False, 'error': 'Volume must be 0.0-1.0'}), 400
        if not 0.0 <= volume <= 1.0:
            return jsonify({'success': False, 'error': 'Volume must be 0.0-1.0'}), 400
        ok = audio_engine.set_volume(target, volume)
    elif action == 'mute':
        ok = audio_engine.set_muted(target, bool(data.get('muted')))
    elif action == 'stop':
        ok = audio_engine.stop(target)
    else:
        abort(404)
    return jsonify({'success': ok, 'now_playing': audio_engine.now_playing()})

@app.route('/get_playlist_folders', methods=['GET'])
@login_required
def get_playlist_folders():
    """Get list of available playlist folders"""
    try:
        playlists_dir = APP_ROOT.joinpath('playlists')
        
        # Create playlists directory if it doesn't exist
        if not playlists_dir.exists():
            playlists_dir.mkdir(exist_ok=True)
            return jsonify([])
        
        folders = []
        for item in playlists_dir.iterdir():
            if item.is_dir():
                # Count audio files in the folder
                audio_files = []
                for ext in ['*.mp3', '*.wav', '*.ogg', '*.m4a', '*.flac']:
                    audio_files.extend(list(item.glob(ext)))
                    audio_files.extend(list(item.glob(ext.upper())))
                
                folders.append({
                    'name': item.name,
                    'path': str(item.relative_to(APP_ROOT)),
                    'file_count': len(audio_files),
                    'files': [f.name for f in audio_files[:5]]  # Show first 5 files as preview
                })
        
        # Sort folders by name
        folders.sort(key=lambda x: x['name'])
        return jsonify(folders)
        
    except Exception as e:
        return jsonify({'error': f'Failed to get playlist folders: {str(e)}'}), 500

@app.route('/delete_schedule/<int:schedule_id>', methods=['DELETE'])
@login_required
def delete_schedule(schedule_id):
    schedule = db.session.get(Schedule, schedule_id) or abort(404)
    backup_database('delete')
    schedule_info = f"ID:{schedule_id}, File:{schedule.filename if schedule.schedule_type != 'playlist' else schedule.folder_path}"
    
    # With SimpleScheduler, no manual job removal needed
    # Just delete from database and it won't be executed anymore
    
    # Remove from database
    db.session.delete(schedule)
    db.session.commit()
    
    logger.info(f"Schedule deleted: {schedule_info}")
    return jsonify({'success': True})

@app.route('/update_schedule/<int:schedule_id>', methods=['POST'])
@login_required
def update_schedule(schedule_id):
    """Update an existing schedule's time and days, then refresh its job."""
    schedule = db.session.get(Schedule, schedule_id) or abort(404)
    data = request.get_json() or {}

    # Extract fields
    new_time = data.get('time')
    new_days = data.get('days', [])  # expects list of indices 0..6

    # Basic validation
    if not new_time or not isinstance(new_days, list):
        return jsonify({'success': False, 'error': 'Invalid update payload'}), 400
    if not is_valid_time(new_time):
        return jsonify({'success': False, 'error': 'Invalid time, use HH:MM (00:00-23:59)'}), 400
    if schedule.run_date:
        # One-off: a new date (and time) instead of week days
        new_date, err = parse_one_off(data.get('date') or schedule.run_date, new_time)
        if err:
            return jsonify({'success': False, 'error': err}), 400
        schedule.run_date = new_date
        new_days = []
    elif not is_valid_days(new_days):
        return jsonify({'success': False, 'error': 'Invalid days'}), 400
    new_kind = data.get('kind')
    if new_kind is not None and new_kind not in ('bell', 'music'):
        return jsonify({'success': False, 'error': 'Invalid kind'}), 400
    if new_kind and schedule.schedule_type != 'playlist':
        schedule.kind = new_kind
    if 'label' in data:
        schedule.label = str(data.get('label') or '').strip()[:100] or None
    if schedule.schedule_type == 'playlist':
        if 'folder_path' in data and data.get('folder_path') != schedule.folder_path:
            if not playlist_folder_ok(data.get('folder_path')):
                return jsonify({'success': False, 'error': 'Playlist folder not found'}), 400
            schedule.folder_path = data['folder_path']
        opts, err = playlist_options(data)
        if err:
            return jsonify({'success': False, 'error': err}), 400
        for k, v in opts.items():
            setattr(schedule, k, v)
    elif data.get('filename'):
        name = data['filename']
        if safe_audio_filename(name) != name or not os.path.isfile(resolve_audio_path(name)):
            return jsonify({'success': False, 'error': 'Audio file not found'}), 400
        schedule.filename = name

    # Update fields
    schedule.time = new_time
    schedule.monday = 0 in new_days
    schedule.tuesday = 1 in new_days
    schedule.wednesday = 2 in new_days
    schedule.thursday = 3 in new_days
    schedule.friday = 4 in new_days
    schedule.saturday = 5 in new_days
    schedule.sunday = 6 in new_days

    db.session.commit()

    # With SimpleScheduler, changes automatically picked up from database
    # No need to manually update jobs - database is the source of truth
    if scheduler is not None:
        logger.debug(f"Schedule {schedule.id} updated - SimpleScheduler will use new values automatically")

    return jsonify({'success': True, 'schedule': schedule.to_dict()})

@app.route('/toggle_mute/<int:schedule_id>', methods=['POST'])
@login_required
def toggle_mute(schedule_id):
    schedule = db.session.get(Schedule, schedule_id) or abort(404)
    schedule_info = f"ID:{schedule_id}, File:{schedule.filename if schedule.schedule_type != 'playlist' else schedule.folder_path}"
    
    # Toggle mute status
    schedule.is_muted = not schedule.is_muted
    db.session.commit()
    
    # With SimpleScheduler, mute status automatically checked from database
    # No manual job removal needed - scheduler checks is_muted flag automatically
    if scheduler is not None:
        if schedule.is_muted:
            logger.info(f"Schedule muted: {schedule_info}")
        else:
            logger.info(f"Schedule unmuted: {schedule_info}")
    
    return jsonify({'success': True, 'is_muted': schedule.is_muted})

@app.route('/update_volume/<int:schedule_id>', methods=['POST'])
@login_required
def update_volume(schedule_id):
    schedule = db.session.get(Schedule, schedule_id) or abort(404)
    data = request.json
    volume = data.get('volume')
    
    if volume is None or not (0.0 <= volume <= 1.0):
        return jsonify({'success': False, 'error': 'Volume must be between 0.0 and 1.0'}), 400
    
    schedule.volume = volume
    db.session.commit()
    
    schedule_info = f"ID:{schedule_id}, File:{schedule.filename if schedule.schedule_type != 'playlist' else schedule.folder_path}"
    logger.info(f"Schedule volume updated to {volume}: {schedule_info}")
    
    return jsonify({'success': True, 'volume': schedule.volume})

@app.route('/schedule_lists', methods=['GET'])
@login_required
def get_schedule_lists():
    lists = ScheduleList.query.all()
    return jsonify([list.to_dict() for list in lists])

@app.route('/schedule_lists', methods=['POST'])
@login_required
def create_schedule_list():
    data = request.json
    name = data.get('name')
    
    if not name:
        return jsonify({'error': 'Name is required'}), 400
    
    # Create new schedule list
    schedule_list = ScheduleList(name=name, is_active=False)
    db.session.add(schedule_list)
    db.session.commit()
    
    return jsonify({'success': True, 'list': schedule_list.to_dict()})

@app.route('/schedule_lists/<int:list_id>/activate', methods=['POST'])
@login_required
def activate_schedule_list(list_id):
    # Deactivate all lists
    db.session.query(ScheduleList).update({ScheduleList.is_active: False})
    
    # Activate the selected list
    schedule_list = db.session.get(ScheduleList, list_id) or abort(404)
    schedule_list.is_active = True
    db.session.commit()
    
    # Reload all schedules using the proper function
    reload_all_schedules()
    
    logger.info(f"Activated schedule list: {schedule_list.name}")
    return jsonify({'success': True})

@app.route('/schedule_lists/<int:list_id>', methods=['DELETE'])
@login_required
def delete_schedule_list(list_id):
    schedule_list = db.session.get(ScheduleList, list_id) or abort(404)
    backup_database('list-delete')
    
    # Don't allow deleting the active list if it's the only one
    if schedule_list.is_active and ScheduleList.query.count() == 1:
        return jsonify({'error': 'Cannot delete the last schedule list'}), 400
    
    # If deleting active list, activate another one
    if schedule_list.is_active:
        other_list = ScheduleList.query.filter(ScheduleList.id != list_id).first()
        if other_list:
            other_list.is_active = True
    
    db.session.delete(schedule_list)
    db.session.commit()
    
    # Reload schedules using the proper function
    reload_all_schedules()
    
    logger.info(f"Deleted schedule list: {schedule_list.name}")
    return jsonify({'success': True})

@app.route('/get_server_ip')
@login_required
def get_server_ip():
    """Get the server's local IP address"""
    import socket
    try:
        # Connect to a remote address to determine local IP
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        return jsonify({'ip': local_ip})
    except Exception:
        try:
            # Fallback method
            hostname = socket.gethostname()
            local_ip = socket.gethostbyname(hostname)
            return jsonify({'ip': local_ip})
        except Exception:
            return jsonify({'ip': None, 'error': 'Unable to determine IP'}), 500

@app.route('/schedule_lists/<int:list_id>/rename', methods=['POST'])
@login_required
def rename_schedule_list(list_id):
    data = request.json
    new_name = data.get('name')
    
    if not new_name:
        return jsonify({'error': 'Name is required'}), 400
    
    schedule_list = db.session.get(ScheduleList, list_id) or abort(404)
    schedule_list.name = new_name
    db.session.commit()
    
    return jsonify({'success': True})

if __name__ == '__main__':
    logger.info("Starting Audio Scheduler application...")
    
    # Create database tables
    with app.app_context():
        db.create_all()
        logger.info("Database tables created/verified")
        
    # Initialize schedules from database
    init_schedules()
    logger.info("Schedules initialized from database")
    
    logger.info("Starting Flask server on 0.0.0.0:5000")
    
    try:
        app.run(debug=True, host='0.0.0.0', port=5000)
    finally:
        # Ensure scheduler is properly shut down on exit
        if scheduler is not None:
            logger.info("Shutting down scheduler...")
            scheduler.stop()
            logger.info("Scheduler shut down complete")