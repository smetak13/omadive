import ctypes

_psl = ctypes.CDLL("libpsl.so.5")
_psl.psl_builtin.restype = ctypes.c_void_p
_psl.psl_registrable_domain.restype = ctypes.c_char_p
_psl.psl_registrable_domain.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
_SUFFIXES = _psl.psl_builtin()


def site_of(host):
    domain = _psl.psl_registrable_domain(_SUFFIXES, host.lower().encode())
    return domain.decode() if domain else host.lower()
