import io, os, sys, contextlib
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, ROOT)


def fixture(name, mode="r"):
    """Fixture contents (str, or bytes with mode='rb'); file handles are closed."""
    with open(os.path.join(FIX, name), mode) as f:
        return f.read()


@contextlib.contextmanager
def captured():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield buf
