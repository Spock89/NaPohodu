
class HomeAssistant: pass
class ServiceCall: pass
class State: pass
class Event:
    def __init__(self, event_type="", data=None, context=None):
        self.event_type = event_type
        self.data = data or {}
        self.context = context or Context()
class Context:
    _pocet = 0
    def __init__(self, user_id=None, parent_id=None, id=None):
        Context._pocet += 1
        self.id = id or f"ctx{Context._pocet}"
        self.user_id = user_id
        self.parent_id = parent_id
ServiceResponse = dict
class SupportsResponse:
    ONLY = "only"; OPTIONAL = "optional"
def callback(f): return f
