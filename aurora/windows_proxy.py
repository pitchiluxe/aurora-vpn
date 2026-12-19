"""Read and write WinINet's effective LAN connection options using its native API."""
import ctypes
from ctypes import wintypes

class Value(ctypes.Union):
    _fields_=[('number',wintypes.DWORD),('text',ctypes.c_void_p),('filetime',wintypes.FILETIME)]
class Option(ctypes.Structure):
    _fields_=[('option',wintypes.DWORD),('value',Value)]
class OptionList(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('connection',wintypes.LPWSTR),('count',wintypes.DWORD),
              ('error',wintypes.DWORD),('options',ctypes.POINTER(Option))]

def connection_options(values=None):
    api=ctypes.WinDLL('wininet',use_last_error=True)
    options=(Option*4)()
    strings=[]
    for index,option in enumerate(options):
        option.option=index+1
        if values is not None:
            if index==0: option.value.number=values[index]
            elif values[index] is not None:
                text=ctypes.create_unicode_buffer(values[index]); strings.append(text)
                option.value.text=ctypes.cast(text,ctypes.c_void_p).value
    listing=OptionList(ctypes.sizeof(OptionList),None,4,0,options)
    size=wintypes.DWORD(ctypes.sizeof(listing))
    if values is None:
        query=api.InternetQueryOptionW
        query.argtypes=[ctypes.c_void_p,wintypes.DWORD,ctypes.c_void_p,ctypes.POINTER(wintypes.DWORD)]
        query.restype=wintypes.BOOL
        if not query(None,75,ctypes.byref(listing),ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        free=ctypes.WinDLL('kernel32').GlobalFree
        free.argtypes=[ctypes.c_void_p]; free.restype=ctypes.c_void_p
        try:
            return [options[0].value.number]+[ctypes.wstring_at(o.value.text) if o.value.text else None for o in options[1:]]
        finally:
            for option in options[1:]:
                if option.value.text: free(option.value.text)
    setter=api.InternetSetOptionW
    setter.argtypes=[ctypes.c_void_p,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
    setter.restype=wintypes.BOOL
    if not setter(None,75,ctypes.byref(listing),size.value):
        raise ctypes.WinError(ctypes.get_last_error())
