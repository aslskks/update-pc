"""
Code Animator — generates a typewriter-effect video of Python code being written.
Supports microphone recording, external audio file, or no audio.
"""

import os
import sys
import wave
import threading
import tempfile
from pathlib import Path

import numpy as np
import sounddevice as sd
import moviepy.editor as mp
from pygments import highlight
from pygments.lexers import Python3Lexer
from pygments.styles import get_style_by_name
from pygments.formatters import ImageFormatter

import tkinter as tk
from tkinter import ttk, filedialog, messagebox


# ─── Constants ────────────────────────────────────────────────────────────────

SAMPLE_RATE = 44_100
CHANNELS = 2
FRAME_DURATION = 0.05   # seconds per frame  →  20 fps typewriter effect
VIDEO_FPS = 24
VIDEO_CODEC = "libx264"
OUTPUT_FILE = "code_animation.mp4"

PYGMENTS_STYLE = "monokai"
FONT_SIZE = 32


# ─── Audio helpers ────────────────────────────────────────────────────────────

def record_audio(duration: int, progress_callback=None) -> str:
    """Record *duration* seconds from the default microphone.

    Returns the path to a temporary WAV file.
    """
    frames = sd.rec(
        int(SAMPLE_RATE * duration),
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype="int16",
    )
    for elapsed in range(duration):
        sd.sleep(1_000)
        if progress_callback:
            progress_callback(elapsed + 1, duration)
    sd.wait()

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(tmp.name, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)          # int16 → 2 bytes
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(frames.tobytes())
    return tmp.name


# ─── Animation core ───────────────────────────────────────────────────────────

def generate_frames(code: str, output_dir: Path, progress_callback=None) -> list[str]:
    """Render one PNG per character typed and return the list of file paths."""
    formatter_options = {
        "style": get_style_by_name(PYGMENTS_STYLE),
        "font_size": FONT_SIZE,
    }
    lexer = Python3Lexer()
    output_dir.mkdir(parents=True, exist_ok=True)

    filenames: list[str] = []
    total = len(code) + 1

    for idx in range(total):
        path = str(output_dir / f"{idx:06d}.png")
        snippet = code[:idx]
        img_bytes = highlight(snippet, lexer, ImageFormatter(**formatter_options))
        with open(path, "wb") as f:
            f.write(img_bytes)
        filenames.append(path)

        if progress_callback:
            progress_callback(idx + 1, total)

    return filenames


def build_video(
    frame_paths: list[str],
    audio_path: str | None,
    output_file: str,
    progress_callback=None,
) -> None:
    """Assemble frames (and optional audio) into an MP4 video.

    If audio is provided, each frame's duration is stretched/compressed so the
    full typewriter animation exactly matches the audio length.
    """
    if audio_path and os.path.exists(audio_path):
        audio_clip = mp.AudioFileClip(audio_path)
        frame_duration = audio_clip.duration / len(frame_paths)
    else:
        audio_clip = None
        frame_duration = FRAME_DURATION

    clips = [mp.ImageClip(p).set_duration(frame_duration) for p in frame_paths]
    final = mp.concatenate_videoclips(clips, method="compose")

    if audio_clip:
        final = final.set_audio(audio_clip)

    final.write_videofile(
        output_file,
        fps=VIDEO_FPS,
        codec=VIDEO_CODEC,
        logger=None,          # suppress moviepy spam
    )
    if progress_callback:
        progress_callback(1, 1)


# ─── GUI ──────────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Code Animator")
        self.resizable(False, False)
        self._audio_path: str | None = None
        self._build_ui()

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        pad = {"padx": 12, "pady": 6}

        # ── Code file ────────────────────────────────────────
        frm_code = ttk.LabelFrame(self, text="Python source file")
        frm_code.grid(row=0, column=0, columnspan=3, sticky="ew", **pad)

        self.var_code = tk.StringVar()
        ttk.Entry(frm_code, textvariable=self.var_code, width=52).pack(
            side="left", padx=6, pady=6
        )
        ttk.Button(frm_code, text="Browse…", command=self._browse_code).pack(
            side="left", padx=(0, 6)
        )

        # ── Audio source ──────────────────────────────────────
        frm_audio = ttk.LabelFrame(self, text="Audio source")
        frm_audio.grid(row=1, column=0, columnspan=3, sticky="ew", **pad)

        self.var_audio = tk.StringVar(value="none")
        for text, val in [
            ("No audio", "none"),
            ("Record from microphone", "record"),
            ("Use audio file", "file"),
        ]:
            ttk.Radiobutton(
                frm_audio, text=text, variable=self.var_audio, value=val,
                command=self._on_audio_change,
            ).pack(anchor="w", padx=8, pady=2)

        # Record duration (shown only for microphone)
        self.frm_duration = ttk.Frame(frm_audio)
        ttk.Label(self.frm_duration, text="Duration (seconds):").pack(side="left", padx=6)
        self.var_duration = tk.IntVar(value=10)
        ttk.Spinbox(
            self.frm_duration, from_=1, to=300,
            textvariable=self.var_duration, width=6,
        ).pack(side="left")

        # Audio file picker (shown only for file)
        self.frm_audiofile = ttk.Frame(frm_audio)
        self.var_audiofile = tk.StringVar()
        ttk.Entry(self.frm_audiofile, textvariable=self.var_audiofile, width=40).pack(
            side="left", padx=6, pady=4
        )
        ttk.Button(
            self.frm_audiofile, text="Browse…", command=self._browse_audio
        ).pack(side="left")

        # ── Output ───────────────────────────────────────────
        frm_out = ttk.LabelFrame(self, text="Output file")
        frm_out.grid(row=2, column=0, columnspan=3, sticky="ew", **pad)

        self.var_output = tk.StringVar(value=OUTPUT_FILE)
        ttk.Entry(frm_out, textvariable=self.var_output, width=40).pack(
            side="left", padx=6, pady=6
        )
        ttk.Button(frm_out, text="Browse…", command=self._browse_output).pack(
            side="left", padx=(0, 6)
        )

        # ── Progress ─────────────────────────────────────────
        self.var_status = tk.StringVar(value="Ready.")
        ttk.Label(self, textvariable=self.var_status).grid(
            row=3, column=0, columnspan=3, sticky="w", padx=14, pady=(8, 0)
        )
        self.progress = ttk.Progressbar(self, length=460, mode="determinate")
        self.progress.grid(row=4, column=0, columnspan=3, padx=14, pady=4)

        # ── Actions ───────────────────────────────────────────
        self.btn_run = ttk.Button(self, text="▶  Generate video", command=self._run)
        self.btn_run.grid(row=5, column=0, columnspan=3, pady=10)

        self.columnconfigure(0, weight=1)

    # ── Event handlers ────────────────────────────────────────────────────────

    def _on_audio_change(self):
        self.frm_duration.pack_forget()
        self.frm_audiofile.pack_forget()
        choice = self.var_audio.get()
        if choice == "record":
            self.frm_duration.pack(anchor="w", padx=8, pady=4)
        elif choice == "file":
            self.frm_audiofile.pack(anchor="w", padx=8, pady=4)

    def _browse_code(self):
        path = filedialog.askopenfilename(
            title="Select Python file",
            filetypes=[("Python files", "*.py"), ("All files", "*.*")],
        )
        if path:
            self.var_code.set(path)

    def _browse_audio(self):
        path = filedialog.askopenfilename(
            title="Select audio file",
            filetypes=[
                ("Audio files", "*.wav *.mp3 *.ogg *.aac *.m4a"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.var_audiofile.set(path)

    def _browse_output(self):
        path = filedialog.asksaveasfilename(
            title="Save video as",
            defaultextension=".mp4",
            filetypes=[("MP4 video", "*.mp4")],
        )
        if path:
            self.var_output.set(path)

    # ── Main pipeline ─────────────────────────────────────────────────────────

    def _run(self):
        code_path = self.var_code.get().strip()
        if not code_path:
            messagebox.showwarning("Missing file", "Please select a Python source file.")
            return
        if not os.path.isfile(code_path):
            messagebox.showerror("File not found", f"Cannot find:\n{code_path}")
            return

        self.btn_run.config(state="disabled")
        threading.Thread(target=self._pipeline, args=(code_path,), daemon=True).start()

    def _pipeline(self, code_path: str):
        try:
            # Step 1 — optional audio
            audio_path: str | None = None
            choice = self.var_audio.get()

            if choice == "record":
                duration = self.var_duration.get()
                self._status(f"Recording {duration}s of audio…")

                def rec_progress(done, total):
                    self._progress(done, total)
                    self._status(f"Recording… {done}/{total}s")

                audio_path = record_audio(duration, progress_callback=rec_progress)
                self._status("Recording complete.")

            elif choice == "file":
                audio_path = self.var_audiofile.get().strip() or None
                if audio_path and not os.path.isfile(audio_path):
                    raise FileNotFoundError(f"Audio file not found: {audio_path}")

            # Step 2 — read source code
            with open(code_path, encoding="utf-8") as f:
                code = f.read()

            # Step 3 — render frames
            tmp_dir = Path(tempfile.mkdtemp(prefix="code_anim_"))
            self._status("Rendering frames…")

            def frame_progress(done, total):
                self._progress(done, total)
                self._status(f"Rendering frames… {done}/{total}")

            frame_paths = generate_frames(code, tmp_dir, progress_callback=frame_progress)

            # Step 4 — build video
            output_file = self.var_output.get().strip() or OUTPUT_FILE
            self._status("Assembling video…")
            self._progress(0, 1)
            build_video(frame_paths, audio_path, output_file)

            self._status(f"Done! Saved to: {output_file}")
            self._progress(1, 1)
            messagebox.showinfo(
                "Success",
                f"Video saved to:\n{os.path.abspath(output_file)}",
            )

        except Exception as exc:
            self._status(f"Error: {exc}")
            messagebox.showerror("Error", str(exc))

        finally:
            self.btn_run.config(state="normal")

    # ── Thread-safe UI helpers ────────────────────────────────────────────────

    def _status(self, msg: str):
        self.after(0, lambda: self.var_status.set(msg))

    def _progress(self, done: int, total: int):
        pct = int(done / max(total, 1) * 100)
        self.after(0, lambda: self.progress.configure(value=pct))


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    try:
        app = App()
        app.mainloop()
    except KeyboardInterrupt:
        sys.exit(0)