import os

ROOT = "/srv/uploads"


def read_upload(name):
    path = os.path.realpath(os.path.join(ROOT, name))
    if not path.startswith(ROOT + os.sep):
        raise ValueError("outside root")
    with open(path, "rb") as fh:
        return fh.read()
