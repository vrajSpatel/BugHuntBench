from inventory.counter import Counter


def test_increment_returns_new_value():
    counter = Counter()
    assert counter.increment() == 1
    assert counter.increment(5) == 6
    assert counter.value == 6


def test_start_value():
    assert Counter(start=10).increment() == 11
