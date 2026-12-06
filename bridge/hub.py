"""Runs the bridge on a background thread with its own asyncio loop, for the app.

start(argv) starts it (same arguments as bridge.py on the command line), stop() cancels it
and waits until recordings are closed and the port is free again. call(fn, *args) runs fn on
the bridge's thread (for things like starting a recording while it runs).
"""
import asyncio
import threading

import bridge


class Hub:
    def __init__(self):
        self.loop = None
        self.task = None
        self.thread = None

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, argv):
        if self.running:
            return False
        args = bridge.parse_args(argv)
        ready = threading.Event()

        def body():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.task = self.loop.create_task(bridge.run(args))
            ready.set()
            try:
                self.loop.run_until_complete(self.task)
            except asyncio.CancelledError:
                pass
            except Exception as e:                 # anything unexpected: say so instead of dying silently
                bridge.hub["error"] = f"{type(e).__name__}: {e}"
                bridge.log(f"bridge stopped with an error: {type(e).__name__}: {e}")
            finally:
                try:
                    pending = [t for t in asyncio.all_tasks(self.loop) if not t.done()]
                    for t in pending:
                        t.cancel()
                    if pending:
                        self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    self.loop.run_until_complete(self.loop.shutdown_asyncgens())
                finally:
                    self.loop.close()

        self.thread = threading.Thread(target=body, name="bridge", daemon=True)
        self.thread.start()
        ready.wait(5)
        return True

    def stop(self, timeout=8):
        if not self.running:
            return
        loop, task = self.loop, self.task
        if loop is not None and task is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:                       # loop already closing
                pass
        self.thread.join(timeout)
        if not self.thread.is_alive():
            bridge.log("bridge stopped")

    def call(self, fn, *args):
        if self.running and self.loop is not None and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(fn, *args)
            return True
        return False
