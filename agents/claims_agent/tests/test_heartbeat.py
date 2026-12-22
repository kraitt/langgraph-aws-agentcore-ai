import threading

from agents.claims_agent.heartbeat import telling


def test_it_tells_again_and_again_until_the_work_is_done():
    told = threading.Semaphore(0)
    with telling(told.release, every=0.01):
        assert all(told.acquire(timeout=5) for _ in range(3))
    while told.acquire(blocking=False):
        pass
    assert not told.acquire(timeout=0.05)


def test_a_failure_to_tell_is_logged_and_the_work_goes_on(caplog):
    told = threading.Semaphore(0)

    def tell():
        told.release()
        raise RuntimeError("The app is out of reach")

    with telling(tell, every=0.01):
        assert all(told.acquire(timeout=5) for _ in range(2))
    assert "The app is out of reach" in caplog.text
