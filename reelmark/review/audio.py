"""Movie soundtrack playback, kept in step with the timeline."""

from PySide6 import QtCore

from reelmark._optional import QTMULTIMEDIA, QtMultimedia


class AudioTrack(QtCore.QObject):
    """
    Sound for a movie, played alongside the picture.

    The timeline stays in charge. This follows it: it is told where the
    playhead is and then left to run, and it is stopped the moment anything
    else takes over. Qt decodes it on its own thread with its own decoder, so
    nothing here can disturb the video path.

    Perfect lip sync is not the goal and would need a shared clock. Being able
    to hear the cut while reviewing it is.
    """

    RESYNC_MS = 120  # let drift past this much pull the sound back into line

    statusChanged = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = None
        self._output = None
        self._fps = 24.0
        self._volume = 0.8
        self._first_frame = 1
        self._pending = None
        self.enabled = True
        # None until Qt has opened the file and can answer. Unknown is treated
        # as playable, because refusing to try is how the sound went missing.
        self.has_audio = None

    @property
    def available(self) -> bool:
        return QTMULTIMEDIA

    @property
    def usable(self) -> bool:
        return bool(self.available and self._player is not None and self.has_audio is not False)

    def load(self, path: str, fps: float) -> bool:
        """
        Point the player at a file.

        Whether there is a sound track is not asked in advance. ffprobe is not
        always installed, and the bundled ffmpeg ships without it, so probing
        first meant reporting silence on files that had perfectly good audio.
        Qt opens the file anyway, so Qt is asked, and it answers once the media
        has loaded.
        """
        self.close()
        self._fps = fps if fps and fps > 0.1 else 24.0
        if not self.available:
            return False
        try:
            self._output = QtMultimedia.QAudioOutput()
            self._output.setVolume(self._volume)
            player = QtMultimedia.QMediaPlayer(self)
            player.setAudioOutput(self._output)
            player.mediaStatusChanged.connect(self._on_media_status)
            player.errorOccurred.connect(self._on_error)
            player.setSource(QtCore.QUrl.fromLocalFile(path))
            self._player = player
            self.statusChanged.emit("opening")
            return True
        except Exception:  # noqa: BLE001 - sound is never worth an error box
            self.close()
            return False

    def _on_media_status(self, status) -> None:
        """Qt has opened the file; now it can be asked what is inside."""
        loaded = (
            QtMultimedia.QMediaPlayer.MediaStatus.LoadedMedia,
            QtMultimedia.QMediaPlayer.MediaStatus.BufferedMedia,
        )
        if status not in loaded or self._player is None:
            return
        self.has_audio = bool(self._player.hasAudio())
        self.statusChanged.emit("audio" if self.has_audio else "no sound track")
        if self.has_audio and self._pending is not None:
            frame, first_frame, speed = self._pending
            self._pending = None
            self.play(frame, first_frame, speed)

    def _on_error(self, error, message: str = "") -> None:
        self.has_audio = False
        self.statusChanged.emit(f"audio error: {message or error}")

    def set_volume(self, volume: float) -> None:
        self._volume = float(min(max(volume, 0.0), 1.0))
        if self._output is not None:
            self._output.setVolume(self._volume)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self.stop()

    def _position_for(self, frame: int, first_frame: int) -> int:
        return max(0, int((frame - first_frame) * 1000.0 / self._fps))

    def play(self, frame: int, first_frame: int, speed: float) -> None:
        if not (self.usable and self.enabled):
            return
        if self.has_audio is None:
            # Still opening. Remember the request and start once it lands.
            self._pending = (frame, first_frame, speed)
            return
        try:
            # Qt only offers a few playback rates cleanly; anything exotic
            # would pitch shift into noise, so odd speeds play silent.
            if abs(speed - 1.0) > 0.01 and not (0.25 <= speed <= 2.0):
                self.stop()
                return
            self._player.setPlaybackRate(float(speed))
            self._player.setPosition(self._position_for(frame, first_frame))
            self._player.play()
        except Exception:  # noqa: BLE001
            pass

    def stop(self) -> None:
        if self._player is None:
            return
        try:
            self._player.pause()
        except Exception:  # noqa: BLE001
            pass

    def follow(self, frame: int, first_frame: int) -> None:
        """Nudge the sound back if the picture has drifted away from it."""
        if not (self.usable and self.enabled):
            return
        try:
            if self._player.playbackState() != QtMultimedia.QMediaPlayer.PlaybackState.PlayingState:
                return
            wanted = self._position_for(frame, first_frame)
            if abs(self._player.position() - wanted) > self.RESYNC_MS:
                self._player.setPosition(wanted)
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QtCore.QUrl())
            except Exception:  # noqa: BLE001
                pass
        self._player = None
        self._output = None
        self._pending = None
        self.has_audio = None
