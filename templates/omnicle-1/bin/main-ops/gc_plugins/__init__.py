# __init__.py: defines the record a cleanup plugin returns for each thing that could be removed.
class Candidate(object):
    def __init__(self, path, bytes=None, reason="", virtual=False, label="", **meta):
        self.virtual = bool(virtual)
        self.label = label or str(path)
        self.path = str(path)
        self.bytes = bytes
        self.reason = reason
        self.meta = meta
        self.mount = False
        self.git = []

    def __repr__(self):
        return "Candidate(%r)" % (self.path,)
