import ctypes


def test_imports_ctypes():
    assert ctypes.sizeof(ctypes.c_int) == 4
