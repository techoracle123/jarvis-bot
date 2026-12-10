"""Small, interruptible controls for the assistant's blocking PortAudio writer."""
from __future__ import annotations


def abort_and_restart(stream) -> bool:
    """Discard PortAudio's already-buffered speech, then keep the stream usable.

    `RawOutputStream.write()` can have handed audio to the device before the
    asyncio queue is drained. Aborting the device stream is what removes that
    queued tail; stopping only the Python queue cannot do so. The stream is
    restarted immediately so the next user turn can still speak.
    """
    if stream is None:
        return False
    try:
        stream.abort()
        stream.start()
        return True
    except Exception:
        return False


def prioritize_speech(queue, frames) -> tuple[int, int]:
    """Replace stale mic backlog with confirmed onset, on the asyncio loop."""
    from asyncio import QueueEmpty, QueueFull

    discarded = accepted = 0
    while True:
        try:
            queue.get_nowait()
            queue.task_done()
            discarded += 1
        except QueueEmpty:
            break
    for frame in frames:
        try:
            queue.put_nowait({'data': frame, 'mime_type': 'audio/pcm'})
            accepted += 1
        except QueueFull:
            break
    return discarded, accepted
