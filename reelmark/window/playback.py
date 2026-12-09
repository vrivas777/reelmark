"""Playback timing, looping and frame stepping."""

import time

from PySide6 import QtWidgets

from reelmark.color.ocio import ocio_available, ocio_version
from reelmark.constants import APP_NAME, APP_VERSION, ORG_NAME
from reelmark.media.backends import backend_report
from reelmark.window.shell import ViewerShell


class PlaybackMixin(ViewerShell):
    """Playback and window lifecycle."""

    def go_to_frame(self, frame: int) -> None:
        if self.current_source is None:
            return
        self.canvas.set_frame(frame)
        self._sync_frame_ui()

    def step(self, delta: int) -> None:
        if self.current_source is None:
            return
        self.set_playing(False)
        self.go_to_frame(self.canvas.frame_number + delta)

    def go_to_end(self, last: bool) -> None:
        source = self.current_source
        if source is None:
            return
        self.set_playing(False)
        self.go_to_frame(source.last_frame if last else source.first_frame)

    def toggle_play(self) -> None:
        self.set_playing(not self._playing)

    def set_playing(self, playing: bool) -> None:
        source = self.current_source
        if playing and (source is None or source.frame_count <= 1):
            playing = False
        if playing == self._playing:
            self.transport.set_playing(playing)
            return

        self._playing = playing
        self.transport.set_playing(playing)
        # Playback trades resampling quality for speed; stopping repaints at
        # full quality, which is also when OCIO is allowed to run.
        self.canvas.fast_mode = playing
        self.canvas._display_key = None
        self.canvas.update()
        if playing:
            self._play_direction = 1
            self._play_start_time = time.monotonic()
            self._play_start_frame = self.canvas.frame_number
            interval = max(4, int(1000.0 / max(source.fps, 1.0) / 2))
            self._play_timer.start(interval)
            self.audio.play(self.canvas.frame_number, source.first_frame, self._speed)
        else:
            self._play_timer.stop()
            self.audio.stop()

    def _load_audio(self, source) -> None:
        """Attach the sound track of a movie, if it has one."""
        self.audio.close()
        self.audio_label.setText("")
        if source is None or getattr(source, "kind", "") != "movie":
            return
        if not self.audio.available:
            self.audio_label.setText("no QtMultimedia")
            return
        if not self.audio.load(source.path, source.fps):
            self.audio_label.setText("no audio backend")

    def _on_audio_toggled(self, enabled: bool) -> None:
        self.audio.set_enabled(enabled)
        source = self.current_source
        if enabled and self._playing and source is not None:
            self.audio.play(self.canvas.frame_number, source.first_frame, self._speed)

    def _on_play_tick(self) -> None:
        source = self.current_source
        if source is None or not self._playing:
            return
        fps = source.fps if source.fps > 0 else 24.0
        elapsed = time.monotonic() - self._play_start_time
        advance = int(elapsed * fps * self._speed)
        first = self.timeline.in_point
        last = self.timeline.out_point
        span = max(1, last - first + 1)

        target = self._play_start_frame + self._play_direction * advance
        turned = False

        if self._play_direction > 0 and target > last:
            if self._loop_mode == "repeat":
                target = first + (target - first) % span
                turned = True
            elif self._loop_mode == "pingpong":
                self._play_direction = -1
                target = max(first, last - (target - last))
                turned = True
            else:
                target = last
                self.set_playing(False)
        elif self._play_direction < 0 and target < first:
            if self._loop_mode == "pingpong":
                self._play_direction = 1
                target = min(last, first + (first - target))
            else:
                target = first
                self._play_direction = 1
            turned = True

        if turned:
            # Re-base the clock at every turn or wrap, so the next tick measures
            # from here and the run cannot stall against an end.
            self._play_start_time = time.monotonic()
            self._play_start_frame = target

        if target != self.canvas.frame_number:
            self.canvas.set_frame(target)
            self._sync_frame_ui()
            # A soundtrack played backwards is noise, so audio only tracks the
            # forward leg and is muted while running in reverse.
            if self._play_direction > 0:
                self.audio.follow(target, source.first_frame)
            else:
                self.audio.stop()

    def _on_loop_mode(self, mode: str) -> None:
        self._loop_mode = mode
        if mode != "pingpong" and self._play_direction < 0:
            self._play_direction = 1
            self._play_start_time = time.monotonic()
            self._play_start_frame = self.canvas.frame_number

    def _on_fps_changed(self, fps: float) -> None:
        source = self.current_source
        if source is not None:
            source.fps = fps
        self.timeline.set_fps(fps)
        self._sync_frame_ui()

    def _on_speed_changed(self, speed: float) -> None:
        """Retime playback. Frame numbers and timecode stay honest."""
        self._speed = max(0.01, speed)
        if self._playing:
            self._play_start_time = time.monotonic()
            self._play_start_frame = self.canvas.frame_number
            source = self.current_source
            if source is not None:
                self.audio.play(self.canvas.frame_number, source.first_frame, self._speed)
        self.status.showMessage(f"Playback speed {speed:g}x", 3000)

    def toggle_display_mode(self) -> None:
        self.timeline.toggle_display_mode()
        self._sync_frame_ui()

    def set_in_point(self) -> None:
        self.timeline.set_in_point(self.canvas.frame_number)

    def set_out_point(self) -> None:
        self.timeline.set_out_point(self.canvas.frame_number)

    # -- misc -------------------------------------------------------------
    def show_about(self) -> None:
        lines = [
            f"<b>{APP_NAME}</b> {APP_VERSION}<br>{ORG_NAME}<br><br>",
            "Review player for VFX and CGI: graded playback, annotations, ",
            "sketch pages and OpenColorIO viewing.<br><br><b>Backends</b><br>",
        ]
        report = dict(backend_report())
        report[f"OpenColorIO {ocio_version()}"] = ocio_available()
        for name, available in report.items():
            lines.append(f"{'&#10003;' if available else '&#10007;'} {name}<br>")
        QtWidgets.QMessageBox.about(self, f"About {APP_NAME}", "".join(lines))

    def closeEvent(self, event) -> None:
        self.set_playing(False)
        self.audio.close()
        self.canvas.stop_decoding()
        if self.canvas.compare_cache is not None:
            self.canvas.compare_cache.shutdown()
        self.canvas.cache.shutdown()
        for source in self.sources:
            source.close()
        self.gpu.stop()
        event.accept()
