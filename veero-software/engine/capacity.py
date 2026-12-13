"""How many cameras can one PC follow? Pure arithmetic shared by the app, the benchmark tool and the tests.

The models are shared: pictures are analysed one after the other. If one picture takes `ms` milliseconds,
the PC can analyse 1000/ms pictures per second. n cameras each analysed every `interval` seconds need n / interval pictures per second.
A safety margin keeps some room for decoding the video and for the window itself."""

import time

MARGIN = 1.25


def cameras_supported(ms, interval, margin=MARGIN):
    """Number of cameras that fit when each one is analysed every `interval` seconds."""
    return max(0, int(interval * 1000 / (max(ms, 1e-3) * margin)))


def revisit_interval(n_cameras, ms, base=1.0, margin=MARGIN):
    """Seconds between two analyses of the same camera so that n cameras fit (never faster than `base`)."""
    return max(float(base), n_cameras * max(ms, 0.0) / 1000.0 * margin)


def measure_ms(fn, runs=30, warmup=3, clock=time.perf_counter):
    """Times fn() -> {"median": ms, "p90": ms, "runs": n}. The first calls are not counted (models warm up)."""
    for _ in range(warmup):
        fn()
    times = []
    for _ in range(max(1, runs)):
        t0 = clock()
        fn()
        times.append((clock() - t0) * 1000.0)
    times.sort()
    return {"median": times[len(times) // 2], "p90": times[min(len(times) - 1, int(len(times) * 0.9))], "runs": len(times)}
