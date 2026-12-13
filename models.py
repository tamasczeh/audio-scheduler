from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class ScheduleList(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    is_active = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    schedules = db.relationship('Schedule', backref='schedule_list', lazy=True, cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'is_active': self.is_active,
            'schedule_count': len(self.schedules)
        }

class Schedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    schedule_list_id = db.Column(db.Integer, db.ForeignKey('schedule_list.id'), nullable=True)
    
    # Basic schedule info
    filename = db.Column(db.String(255), nullable=True)  # Nullable for playlist schedules
    time = db.Column(db.String(5), nullable=False)  # Format: "HH:MM"
    monday = db.Column(db.Boolean, default=False)
    tuesday = db.Column(db.Boolean, default=False)
    wednesday = db.Column(db.Boolean, default=False)
    thursday = db.Column(db.Boolean, default=False)
    friday = db.Column(db.Boolean, default=False)
    saturday = db.Column(db.Boolean, default=False)
    sunday = db.Column(db.Boolean, default=False)
    is_muted = db.Column(db.Boolean, default=False)
    volume = db.Column(db.Float, default=1.0)  # Volume level 0.0 to 1.0
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Playlist functionality
    schedule_type = db.Column(db.String(20), default='single_file')  # 'single_file' or 'playlist'
    folder_path = db.Column(db.String(500), nullable=True)  # Path to playlist folder
    playlist_duration = db.Column(db.Integer, nullable=True)  # Duration in minutes
    track_interval = db.Column(db.Integer, default=10)  # Seconds between tracks
    max_tracks = db.Column(db.Integer, nullable=True)  # Maximum number of tracks to play
    shuffle_mode = db.Column(db.Boolean, default=True)  # Random/shuffle playback

    # 'bell' or 'music'. Bells have priority: music pauses while a bell rings.
    # Empty means the default: playlists are music, single files are bells.
    kind = db.Column(db.String(10), nullable=True)

    # One-off schedules: plays once, on this date ("YYYY-MM-DD"), whatever the
    # active list is. Empty for the usual weekly schedules.
    run_date = db.Column(db.String(10), nullable=True)

    # Optional short name shown in the list, e.g. "1. óra – becsengő"
    label = db.Column(db.String(100), nullable=True)
    # Playlists: stop this many minutes before the next bell of the day
    # (None = play for playlist_duration minutes)
    stop_before = db.Column(db.Integer, nullable=True)

    @property
    def is_one_off(self):
        return bool(self.run_date)

    def one_off_datetime(self):
        """The date and time of a one-off schedule, or None."""
        if not self.run_date:
            return None
        try:
            return datetime.strptime(f"{self.run_date} {self.time}", '%Y-%m-%d %H:%M')
        except (ValueError, TypeError):
            return None

    @property
    def is_expired(self):
        """A one-off schedule whose minute has passed."""
        when = self.one_off_datetime()
        return bool(when) and when < datetime.now().replace(second=0, microsecond=0)

    @property
    def effective_kind(self):
        if self.schedule_type == 'playlist':
            return 'music'
        return self.kind if self.kind in ('bell', 'music') else 'bell'

    def to_dict(self):
        return {
            'id': self.id,
            'schedule_type': self.schedule_type,
            'kind': self.effective_kind,
            'filename': self.filename,
            'folder_path': self.folder_path,
            'time': self.time,
            'days': [
                i for i, day in enumerate([
                    self.monday, self.tuesday, self.wednesday,
                    self.thursday, self.friday, self.saturday, self.sunday
                ]) if day
            ],
            'is_muted': self.is_muted,
            'volume': self.volume if self.volume is not None else 1.0,
            'playlist_duration': self.playlist_duration,
            'track_interval': self.track_interval,
            'max_tracks': self.max_tracks,
            'shuffle_mode': self.shuffle_mode,
            'next_run': self.next_run_time(),
            'run_date': self.run_date,
            'label': self.label or '',
            'stop_before': self.stop_before,
            'one_off': self.is_one_off,
            'expired': self.is_expired,
        }
    
    def next_run_time(self):
        """Calculate the next time this schedule will run"""
        from datetime import datetime, timedelta
        now = datetime.now()
        if self.run_date:
            when = self.one_off_datetime()
            return when.isoformat() if when and when > now else None
        # A malformed stored time (e.g. "25:99") must not break the whole list
        try:
            hour, minute = map(int, self.time.split(':'))
            today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        except (ValueError, AttributeError):
            return None
        
        days = [
            self.monday, self.tuesday, self.wednesday,
            self.thursday, self.friday, self.saturday, self.sunday
        ]
        
        # If we haven't missed today's time and today is a scheduled day
        if today > now and days[now.weekday()]:
            return today.isoformat()
            
        # Find the next scheduled day
        for i in range(1, 8):
            next_day = (now.weekday() + i) % 7
            if days[next_day]:
                return (today + timedelta(days=i)).isoformat()
        
        return None
class User(db.Model):
    """A person who can log in. role: 'admin' (everything) or 'operator'
    (daily use only: switches, playing a sound, today's bells)."""
    __tablename__ = 'user'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)   # salt + PBKDF2 key, hex
    role = db.Column(db.String(10), nullable=False, default='operator')
    created_at = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        return {'id': self.id, 'username': self.username, 'role': self.role}


class AppSetting(db.Model):
    """Simple key/value settings that must survive restarts (e.g. the
    "pause bells" and "mute everything" switches)."""
    __tablename__ = 'app_setting'
    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.String(500), nullable=True)


class SchoolYear(db.Model):
    """A school year (first and last day). When at least one is set, nothing
    plays on days outside every school year (e.g. summer holiday)."""
    __tablename__ = 'school_year'
    id = db.Column(db.Integer, primary_key=True)
    start_date = db.Column(db.String(10), nullable=False)  # YYYY-MM-DD
    end_date = db.Column(db.String(10), nullable=False)

    def to_dict(self):
        return {'id': self.id, 'start': self.start_date, 'end': self.end_date}


class CalendarEntry(db.Model):
    """A day or a range of days that differs from the normal weeks.

    kind: 'holiday'   - nothing plays (school holiday, public holiday)
          'workday'   - a (Saturday) school day: plays like the given weekday
          'other_list'- plays another schedule list (e.g. shortened lessons)
    """
    __tablename__ = 'calendar_entry'
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), nullable=False)
    start_date = db.Column(db.String(10), nullable=False)
    end_date = db.Column(db.String(10), nullable=False)
    note = db.Column(db.String(200), nullable=True)
    weekday = db.Column(db.Integer, nullable=True)       # for 'workday', 0 = Monday
    list_id = db.Column(db.Integer, nullable=True)        # for 'other_list'
    auto = db.Column(db.Boolean, default=False)           # added automatically (public holiday)

    def to_dict(self):
        return {'id': self.id, 'kind': self.kind, 'start': self.start_date, 'end': self.end_date,
                'note': self.note or '', 'weekday': self.weekday, 'list_id': self.list_id,
                'auto': bool(self.auto)}
