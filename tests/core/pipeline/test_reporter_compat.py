from core.pipeline.types import ProgressReporter


class DummyReporter:
    def __init__(self):
        self.calls = []

    def on_stage(self, stage):
        self.calls.append(("stage", stage))

    def on_pin_start(self, pin_id):
        self.calls.append(("pin_start", pin_id))

    def on_pin_done(self, pin_id, ok):
        self.calls.append(("pin_done", pin_id, ok))

    def on_warning(self, warning):
        self.calls.append(("warning", warning))


def test_reporter_protocol_check():
    r = DummyReporter()
    assert isinstance(r, ProgressReporter)
