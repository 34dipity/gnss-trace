import sys

from gi.repository import GLib

from gnss.receiver import Phase, Receiver, clock


def summary(receiver: Receiver) -> str:
    session = receiver.session
    geometry = session.geometry
    systems = sorted({s.system for s in session.satellites})
    return (
        f"{receiver.phase.value}  fixes={len(session.track)}  "
        f"rate={session.rate or 0:.1f} Hz  "
        f"used={geometry.used if geometry else '-'}  "
        f"in_view={len(session.satellites)}  systems={','.join(systems)}  "
        f"signals={sum(s.signal is not None for s in session.satellites)}  "
        f"rejected={session.stream.rejected}  {receiver.detail}"
    ).strip()


def main() -> int:
    loop = GLib.MainLoop()
    receiver = Receiver()
    start = clock()
    receiver.start(start)
    observed: float | None = None

    def poll() -> bool:
        nonlocal observed
        now = clock()
        receiver.tick(now)
        if receiver.session.received is not None and observed is None:
            observed = now
        if (
            receiver.phase == Phase.ERROR
            or now - start > 25
            or (observed is not None and now - observed >= 6)
        ):
            loop.quit()
            return False
        return True

    GLib.timeout_add(50, poll)
    try:
        loop.run()
        sys.stdout.write(summary(receiver) + "\n")
        return 0 if receiver.phase in {Phase.LIVE, Phase.SEARCHING} else 1
    finally:
        receiver.stop()


if __name__ == "__main__":
    sys.exit(main())
