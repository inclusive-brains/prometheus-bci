"""Tests for the camera shared by the vision nodes (cv2 is mocked in conftest)."""

from types import SimpleNamespace

import pytest

import nodes.vision.camera as camera
from nodes.vision.camera import SharedCamera


class FakeCapture:
    opened = 0

    def __init__(self, device):
        FakeCapture.opened += 1
        self.frame = 0
        self.released = False

    def isOpened(self):
        return True

    def read(self):
        self.frame += 1
        return True, self.frame

    def release(self):
        self.released = True


@pytest.fixture(autouse=True)
def fake_cv2(monkeypatch):
    FakeCapture.opened = 0
    monkeypatch.setattr(camera, "cv2", SimpleNamespace(VideoCapture=FakeCapture))
    SharedCamera._open.clear()
    yield
    SharedCamera._open.clear()


def test_one_capture_per_device():
    a, b, c = (SharedCamera.acquire(0) for _ in range(3))
    assert a is b is c
    assert FakeCapture.opened == 1


def test_each_reader_sees_every_frame_once():
    cam = SharedCamera.acquire(0)
    readers = [object(), object(), object()]
    seen = {id(r): [] for r in readers}
    for _ in range(4):  # four graph cycles, the nodes in order
        for r in readers:
            seen[id(r)].append(cam.read(r)[1])
    for frames in seen.values():
        assert frames == [1, 2, 3, 4]


def test_released_when_the_last_user_leaves():
    a, b = object(), object()
    cam = SharedCamera.acquire(0)
    SharedCamera.acquire(0)
    capture = cam._cap
    cam.release(a)
    assert not capture.released
    cam.release(b)
    assert capture.released
    assert 0 not in SharedCamera._open


def test_unopened_device_raises(monkeypatch):
    class Closed(FakeCapture):
        def isOpened(self):
            return False

    monkeypatch.setattr(camera, "cv2", SimpleNamespace(VideoCapture=Closed))
    with pytest.raises(ValueError):
        SharedCamera.acquire(1)
