"""Bounded pipe capture and lifecycle control for runtime-owned children."""
from __future__ import annotations
import codecs
import io
import os
import select
import subprocess
import tempfile
import time
from threading import Event, Thread
from runtime.runtime_context import CURRENT, checkpoint, terminate_owned_process_tree


OUTPUT_EVENT_CHUNK_CHARACTERS = 4096


class CapturedText(str):
    """A bounded tail carrying the length before truncation."""
    def __new__(cls, value: str, original_length: int, capture_issue: str | None = None):
        instance = super().__new__(cls, value)
        instance.original_length = original_length
        instance.capture_issue = capture_issue
        return instance


def output_capture_info(stdout, stderr) -> dict:
    """Distinguish a verified empty stream from incomplete capture, without inventing output."""
    issues = {name: value.capture_issue for name, value in
              (("stdout", stdout), ("stderr", stderr))
              if getattr(value, "capture_issue", None)}
    return {
        "status": "incomplete" if issues else "complete",
        "issues": issues,
        "empty": not stdout and not stderr,
    }


def _read_available(pipe) -> bytes | None:
    """Poll only our pipe handle so inherited descendant handles cannot hang us."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        peek = kernel.PeekNamedPipe
        peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                         ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        peek.restype = wintypes.BOOL
        available = wintypes.DWORD()
        if not peek(msvcrt.get_osfhandle(pipe.fileno()), None, 0, None,
                    ctypes.byref(available), None):
            error = ctypes.get_last_error()
            if error in {109, 232}:  # broken/no-data pipe: writer closed
                return b""
            raise ctypes.WinError(error)
        if not available.value:
            return None
        return os.read(pipe.fileno(), min(available.value, 8192))
    ready, _, _ = select.select([pipe], [], [], 0)
    return os.read(pipe.fileno(), 8192) if ready else None


def controlled_run(command, *, cwd, timeout, shell=False, env=None,
                   input=None, capture_output=True, text=False,
                   creationflags=0, on_spawn=None, observe_output=True, on_terminate=None):
    """Internal run-shaped backend; termination uses the spawned handle only."""
    checkpoint()
    context = CURRENT.get()
    # A private seekable input avoids a blocked writer if a child ignores stdin.
    with tempfile.TemporaryFile() as source:
        if input is not None:
            source.write(input.encode("utf-8") if isinstance(input, str) else input)
            source.seek(0)
        process = subprocess.Popen(
            command, cwd=cwd, env=env, shell=False, stdin=source,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        tails, lengths = ["", ""], [0, 0]
        issues, eof = [None, None], [False, False]
        pending_events = ["", ""]
        stream_names = ("stdout", "stderr")
        stop = Event()

        last_published = [0.0, 0.0]

        def publish_output(index: int, value: str = "", final: bool = False) -> None:
            if not context or not observe_output:
                return
            pending_events[index] += value

            def emit(chunk: str, *, is_final: bool = False) -> None:
                context.observer("process_output", {
                    "stream": stream_names[index],
                    "content": chunk,
                    "final": is_final,
                })
                last_published[index] = time.monotonic()

            # Store bounded chunks, not one durable SQLite event per newline:
            # thousands of short lines would otherwise block the pipe reader.
            while len(pending_events[index]) >= OUTPUT_EVENT_CHUNK_CHARACTERS:
                chunk = pending_events[index][:OUTPUT_EVENT_CHUNK_CHARACTERS]
                pending_events[index] = pending_events[index][OUTPUT_EVENT_CHUNK_CHARACTERS:]
                emit(chunk)

            # Preserve live progress for sparse line-oriented output. During a
            # burst, coalesce lines for at most a short interval. Keep any
            # incomplete line until the next read or final EOF flush.
            if not final and "\n" in pending_events[index] and (
                time.monotonic() - last_published[index] >= 0.1
            ):
                end = pending_events[index].rfind("\n") + 1
                chunk = pending_events[index][:end]
                pending_events[index] = pending_events[index][end:]
                emit(chunk)

            if final and pending_events[index]:
                chunk = pending_events[index]
                pending_events[index] = ""
                emit(chunk, is_final=True)

        def read_pipe(pipe, index):
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            if text:
                decoder = io.IncrementalNewlineDecoder(decoder, translate=True)
            try:
                while not stop.is_set():
                    block = _read_available(pipe)
                    if block is None:
                        # Emit buffered complete lines even when a child pauses
                        # after a short burst. Otherwise the last short line
                        # might remain invisible until process exit.
                        if (context and "\n" in pending_events[index] and
                                time.monotonic() - last_published[index] >= 0.1):
                            publish_output(index)
                        stop.wait(.01)
                        continue
                    value = decoder.decode(block, final=not block)
                    tails[index] = (tails[index] + value)[-20_000:]
                    lengths[index] += len(value)
                    if value:
                        publish_output(index, value)
                    if not block:
                        eof[index] = True
                        publish_output(index, final=True)
                        return
                # The direct child is gone but a descendant may still own a
                # pipe. Preserve bytes already read; do not claim complete EOF.
                value = decoder.decode(b"", final=True)
                tails[index] = (tails[index] + value)[-20_000:]
                lengths[index] += len(value)
                publish_output(index, value, final=True)
            except Exception:
                issues[index] = "pipe_read_failed"
            finally:
                pipe.close()

        readers = [Thread(target=read_pipe, args=(pipe, i), daemon=True)
                   for i, pipe in enumerate((process.stdout, process.stderr))]
        timed_out = False
        termination_hook_called = False

        def terminate_child():
            nonlocal termination_hook_called
            if on_terminate is not None and not termination_hook_called:
                termination_hook_called = True
                try:
                    on_terminate()
                finally:
                    if process.poll() is None:
                        terminate_owned_process_tree(process)
            elif process.poll() is None:
                terminate_owned_process_tree(process)

        try:
            if context:
                context.register(process)
            if on_spawn is not None:
                on_spawn(process)
            for reader in readers:
                reader.start()
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                terminate_child()
            deadline = time.monotonic() + 1
            for reader in readers:
                reader.join(max(0, deadline - time.monotonic()))
            if any(reader.is_alive() for reader in readers):
                stop.set()
                for reader in readers:
                    reader.join(timeout=0.2)
            # Partial capture must preserve evidence already collected and
            # surface a failure, not turn into an apparently empty result.
            outputs = [
                CapturedText(tails[i], lengths[i],
                             issues[i] or (None if eof[i] else "pipe_eof_not_observed"))
                for i in range(2)
            ]
            if timed_out:
                raise subprocess.TimeoutExpired(command, timeout, output=outputs[0], stderr=outputs[1])
            return subprocess.CompletedProcess(command, process.returncode, *outputs)
        finally:
            stop.set()
            termination_error = None
            try:
                if on_terminate is not None and not termination_hook_called:
                    termination_hook_called = True
                    on_terminate()
            except Exception as exc:
                termination_error = exc
            finally:
                if process.poll() is None:
                    terminate_owned_process_tree(process)
            for reader in readers:
                if reader.ident is not None:
                    reader.join(timeout=1)
            if context:
                context.unregister(process)
            if termination_error is not None:
                raise RuntimeError("Shell-specific process-group cleanup could not be verified") from termination_error
