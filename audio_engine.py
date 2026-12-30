"""Audio playback engine: bells and music, with bell priority.

Two kinds of playback:

* **Bell** (be-, kicsengő, jelző): short files, played on a reserved mixer
  channel as a pygame ``Sound``.
* **Music** (playlists, or single files marked as music): streamed with
  ``pygame.mixer.music``, one "music session" at a time.

When a bell starts while music is playing, the music fades down and pauses,
the bell plays, then the music fades back up and continues where it stopped.
A new music track never starts while a bell is ringing.

The engine also keeps what is playing right now, so the web page can show it
and change its volume, mute it or stop it ("Most szól" panel). Those changes
only affect the current playback, never the saved schedule.

Before each new playback the mixer reconnects to the sound server (as long
as nothing is playing), so a PipeWire/PulseAudio restart during an Ubuntu
update does not leave the bells silent.
"""

import os
import random
import threading
import time

import pygame

BELL_CHANNEL = 0          # reserved mixer channel for bells
MIXER_RATE = int(os.environ.get('AUDIO_RATE', 48000))      # Hz
MIXER_BUFFER = int(os.environ.get('AUDIO_BUFFER', 4096))   # samples (~85 ms)
DUCK_SECONDS = 0.8        # fade music down/up around a bell
LAST_TRACK_FADE = 5.0     # fade-out at the end of a playlist's last track


class AudioEngine:
    def __init__(self, audio_logger, playlist_logger, output_status_fn=None):
        self.log = audio_logger
        self.plog = playlist_logger
        self.output_status = output_status_fn or (lambda: {'state': 'unknown', 'device': ''})
        self.lock = threading.RLock()
        self.available = False
        self._bell_channel = None
        # music session
        self._music_gen = 0
        self._music = None          # dict describing the running music session
        self._music_paused = False  # paused because a bell is ringing
        self._duck = 1.0            # 1.0 = full, 0.0 = silent (bell fade)
        self._fade = 1.0            # last-track fade factor
        # bells
        self._bell = None           # dict describing the ringing bell
        self._bell_gen = 0

    # ------------------------------------------------------------------ mixer
    def init_mixer(self):
        """(Re)connect to the sound server. Returns True on success."""
        # Force SDL to use PulseAudio (which works with PipeWire too)
        # This ensures audio goes to the default audio device, not HDMI
        os.environ['SDL_AUDIODRIVER'] = 'pulseaudio'
        with self.lock:
            try:
                if pygame.mixer.get_init():
                    pygame.mixer.quit()
                # 48 kHz is what PipeWire uses, so the sound is not converted on the way
                # out; a bigger buffer keeps it from crackling when the PC is busy
                pygame.mixer.init(frequency=MIXER_RATE, size=-16, channels=2, buffer=MIXER_BUFFER)
                pygame.mixer.set_reserved(1)
                self._bell_channel = pygame.mixer.Channel(BELL_CHANNEL)
                self.available = True
                return True
            except Exception as e:
                self.available = False
                self._bell_channel = None
                self.log.warning(f"Audio system not available: {e}")
                return False

    def _idle(self):
        """Nothing is audible or paused right now (safe to reconnect)."""
        try:
            if not pygame.mixer.get_init():
                return True
            if pygame.mixer.music.get_busy() or self._music_paused:
                return False
            if self._bell_channel is not None and self._bell_channel.get_busy():
                return False
        except Exception:
            return True
        return True

    def ensure_ready(self):
        """Fresh connection to the sound server, unless something is playing."""
        with self.lock:
            if not self._idle():
                return self.available
            ok = self.init_mixer()
            if ok:
                self.log.debug("Audio connection refreshed before playback")
            return ok

    def _warn_if_no_output(self, what):
        out = self.output_status()
        if out['state'] in ('no_device', 'error'):
            self.log.warning(f"{what} but there is NO USABLE AUDIO OUTPUT - nothing is heard!")
        return out

    # ------------------------------------------------------------ volumes
    def _apply_music_volume(self):
        m = self._music
        if not m:
            return
        v = 0.0 if m['muted'] else m['volume']
        try:
            pygame.mixer.music.set_volume(max(0.0, min(1.0, v * self._duck * self._fade)))
        except Exception:
            pass

    def _apply_bell_volume(self):
        b = self._bell
        if not b or self._bell_channel is None:
            return
        try:
            self._bell_channel.set_volume(0.0 if b['muted'] else b['volume'])
        except Exception:
            pass

    def _bell_busy(self):
        try:
            return self._bell_channel is not None and self._bell_channel.get_busy()
        except Exception:
            return False

    # -------------------------------------------------------------- bells
    def play_bell(self, path, volume=1.0, label=None):
        """Ring a bell. Blocks until the bell has finished (call from a thread)."""
        label = label or os.path.splitext(os.path.basename(path))[0]
        if not self.ensure_ready():
            self.log.warning(f"Audio playback skipped (no audio device): {path}")
            return
        try:
            sound = pygame.mixer.Sound(path)
        except Exception as e:
            # Format pygame cannot decode as a Sound: play it as music instead
            self.log.warning(f"Cannot load {path} as bell ({e}); playing it as music")
            self.play_music_file(path, volume, label)
            return

        with self.lock:
            music_playing = self._music is not None and pygame.mixer.music.get_busy() \
                and not self._music_paused
        if music_playing:
            self._duck_music(down=True)
            with self.lock:
                if self._music is not None and pygame.mixer.music.get_busy():
                    pygame.mixer.music.pause()
                    self._music_paused = True
                    self.plog.info("Music paused for a bell")

        with self.lock:
            self._bell_gen += 1
            gen = self._bell_gen
            self._bell = {'label': label, 'volume': float(volume), 'muted': False,
                          'started': time.time(), 'length': sound.get_length()}
            self._bell_channel.play(sound)
            self._apply_bell_volume()
        out = self._warn_if_no_output(f"Bell {path} played")
        self.log.info(f"Playing audio: {path} at volume {volume} (output: {out['device'] or out['state']})")

        while True:
            time.sleep(0.1)
            with self.lock:
                if gen != self._bell_gen or not self._bell_busy():
                    break
        with self.lock:
            if gen == self._bell_gen:
                self._bell = None
            still_ringing = self._bell_busy()
            resume = self._music_paused and not still_ringing and self._music is not None
            if resume:
                pygame.mixer.music.unpause()
                self._music_paused = False
                self.plog.info("Music resumed after the bell")
            elif self._music_paused and self._music is None:
                self._music_paused = False
        if resume:
            self._duck_music(down=False)

    def _duck_music(self, down):
        steps = 8
        for i in range(1, steps + 1):
            with self.lock:
                self._duck = (1.0 - i / steps) if down else (i / steps)
                self._apply_music_volume()
            time.sleep(DUCK_SECONDS / steps)
        with self.lock:
            self._duck = 0.0 if down else 1.0
            self._apply_music_volume()

    # -------------------------------------------------------------- music
    def play_music_file(self, path, volume=1.0, label=None):
        """Play one file as music (it pauses for bells). Blocks until done."""
        label = label or os.path.splitext(os.path.basename(path))[0]
        self._run_music_session([path], label=label, duration_minutes=None,
                                track_interval=0, max_tracks=1, shuffle=False,
                                volume=volume, fade_last=False)

    def play_playlist(self, files, label, duration_minutes, track_interval,
                      max_tracks, shuffle, volume):
        """Play a playlist. Blocks until it has finished (call from a thread)."""
        self._run_music_session(files, label=label, duration_minutes=duration_minutes or 60,
                                track_interval=track_interval or 0, max_tracks=max_tracks,
                                shuffle=shuffle, volume=volume, fade_last=True)

    def _music_current(self, gen):
        return gen == self._music_gen and self._music is not None

    def _wait(self, seconds, gen):
        """Sleep, but return early (False) if this music session was replaced/stopped."""
        end = time.time() + seconds
        while time.time() < end:
            if not self._music_current(gen):
                return False
            time.sleep(0.1)
        return self._music_current(gen)

    def _run_music_session(self, files, label, duration_minutes, track_interval,
                           max_tracks, shuffle, volume, fade_last):
        with self.lock:
            # A new music session replaces the old one
            if self._music is not None:
                self.plog.info(f"New music '{label}' replaces '{self._music['label']}'")
                try:
                    pygame.mixer.music.stop()
                except Exception:
                    pass
                self._music_paused = False
            self._music_gen += 1
            gen = self._music_gen
            start = time.time()
            end_time = start + duration_minutes * 60 if duration_minutes else None
            self._music = {'label': label, 'track': '', 'volume': float(volume), 'muted': False,
                           'started': start, 'end_time': end_time,
                           'kind': 'playlist' if fade_last else 'file'}
            self._fade = 1.0
            self._duck = 1.0

        if not self.ensure_ready():
            self.plog.warning("Audio playback skipped (no audio device)")
            with self.lock:
                if self._music_current(gen):
                    self._music = None
            return
        self._warn_if_no_output(f"Music '{label}' starting")
        if fade_last:
            self.plog.info(f"Starting playlist: {label}, Duration: {duration_minutes}min, "
                           f"Interval: {track_interval}sec, Volume: {volume}")

        file_list = list(files)
        tracks_played = 0
        try:
            while self._music_current(gen):
                if end_time and time.time() >= end_time:
                    break
                if max_tracks is not None and tracks_played >= max_tracks:
                    break
                if not file_list:
                    file_list = list(files)
                    if shuffle:
                        random.shuffle(file_list)
                track = file_list.pop(0)
                is_last = fade_last and (
                    (max_tracks is not None and tracks_played + 1 >= max_tracks) or
                    (not file_list and (max_tracks is None or tracks_played + 1 < max_tracks)))

                # Bells have priority: never start a track while a bell rings
                while self._bell_busy() and self._music_current(gen):
                    time.sleep(0.1)
                if not self._music_current(gen):
                    break

                # Fresh connection for every track (only reconnects when idle)
                self.ensure_ready()
                track_path = str(track)
                try:
                    music_length = pygame.mixer.Sound(track_path).get_length() if is_last else None
                except Exception:
                    music_length = None
                with self.lock:
                    if not self._music_current(gen):
                        break
                    self._fade = 1.0
                    pygame.mixer.music.load(track_path)
                    self._music['track'] = os.path.basename(track_path)
                    self._apply_music_volume()
                    pygame.mixer.music.play()
                if fade_last:
                    self.plog.info(f"Playing playlist track: {os.path.basename(track_path)} at volume "
                                   f"{volume}{' (LAST TRACK - will fade out)' if is_last else ''}")
                else:
                    out = self.output_status()
                    self.log.info(f"Playing audio: {track_path} at volume {volume} as music "
                                  f"(output: {out['device'] or out['state']})")

                track_start = time.time()
                playing_time = 0.0
                last_tick = track_start
                fade_start = None
                while True:
                    time.sleep(0.1)
                    now = time.time()
                    with self.lock:
                        if not self._music_current(gen):
                            break
                        if self._music_paused:
                            last_tick = now
                            continue  # paused for a bell: keep waiting
                        playing_time += now - last_tick
                        last_tick = now
                        if not pygame.mixer.music.get_busy():
                            break
                        # playlist time limit reached
                        if end_time and now >= end_time:
                            pygame.mixer.music.fadeout(1000)
                            self.plog.info("Track fading out due to playlist duration limit")
                            break
                        # fade out the last track
                        if is_last and fade_start is None:
                            due = (music_length is not None and playing_time >= music_length - LAST_TRACK_FADE) or \
                                  (music_length is None and (playing_time >= 30 or
                                   (end_time and end_time - now <= LAST_TRACK_FADE)))
                            if due:
                                fade_start = playing_time
                                self.plog.info("Starting fade-out for last track")
                        if fade_start is not None:
                            progress = (playing_time - fade_start) / LAST_TRACK_FADE
                            if progress >= 1.0:
                                pygame.mixer.music.fadeout(100)
                                self.plog.info("Fade-out complete, stopping track")
                                break
                            self._fade = max(0.0, 1.0 - progress)
                        self._apply_music_volume()

                if fade_last:
                    self.plog.info(f"Track '{os.path.basename(track_path)}' finished after "
                                   f"{time.time() - track_start:.1f}s")
                tracks_played += 1
                if is_last or not self._music_current(gen):
                    break
                if end_time and time.time() >= end_time:
                    break
                if track_interval and track_interval > 0:
                    wait = track_interval
                    if end_time:
                        wait = min(wait, max(0.0, end_time - time.time()))
                    if not self._wait(wait, gen):
                        break
        except Exception as e:
            self.plog.error(f"Error during music '{label}': {e}", exc_info=True)
        finally:
            with self.lock:
                if self._music_current(gen):
                    self._music = None
                    self._music_paused = False
                    self._fade = 1.0
                    self._duck = 1.0
            if fade_last:
                self.plog.info(f"Playlist finished: {label}, {tracks_played} tracks in "
                               f"{(time.time() - start) / 60:.1f} minutes")

    # ------------------------------------------------- live control (panel)
    def now_playing(self):
        with self.lock:
            music = None
            if self._music is not None:
                m = self._music
                music = {'label': m['label'], 'track': m['track'], 'kind': m['kind'],
                         'volume': round(m['volume'], 2), 'muted': m['muted'],
                         'paused_for_bell': self._music_paused,
                         'remaining_seconds': int(max(0, m['end_time'] - time.time())) if m['end_time'] else None}
            bell = None
            if self._bell is not None and self._bell_busy():
                b = self._bell
                bell = {'label': b['label'], 'volume': round(b['volume'], 2), 'muted': b['muted'],
                        'remaining_seconds': int(max(0, b['started'] + b['length'] - time.time()))}
            return {'music': music, 'bell': bell}

    def set_volume(self, target, volume):
        volume = max(0.0, min(1.0, float(volume)))
        with self.lock:
            item = self._music if target == 'music' else self._bell
            if item is None:
                return False
            item['volume'] = volume
            self._apply_music_volume() if target == 'music' else self._apply_bell_volume()
        self.log.info(f"Live volume of current {target} set to {volume:.2f}")
        return True

    def set_muted(self, target, muted):
        with self.lock:
            item = self._music if target == 'music' else self._bell
            if item is None:
                return False
            item['muted'] = bool(muted)
            self._apply_music_volume() if target == 'music' else self._apply_bell_volume()
        self.log.info(f"Current {target} {'muted' if muted else 'unmuted'}")
        return True

    def stop(self, target):
        with self.lock:
            if target == 'music':
                if self._music is None:
                    return False
                label = self._music['label']
                self._music_gen += 1          # ends the session thread
                self._music = None
                self._music_paused = False
                try:
                    pygame.mixer.music.stop()
                except Exception:
                    pass
            else:
                if self._bell is None:
                    return False
                label = self._bell['label']
                self._bell_gen += 1
                self._bell = None
                try:
                    if self._bell_channel is not None:
                        self._bell_channel.stop()
                except Exception:
                    pass
        self.log.info(f"Current {target} stopped by user: {label}")
        return True
