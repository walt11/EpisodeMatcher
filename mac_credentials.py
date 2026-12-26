"""Update existing login Keychain items in place, with native CFData values."""
import ctypes as C
from keyring.backends.macOS import Keyring, api

security = C.CDLL("/System/Library/Frameworks/Security.framework/Security")
core = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
ptr = C.c_void_p
security.SecItemUpdate.argtypes = (ptr, ptr)
security.SecItemUpdate.restype = C.c_int32
core.CFDataCreate.argtypes = (ptr, C.c_char_p, C.c_long)
core.CFDataCreate.restype = ptr
core.CFRelease.argtypes = (ptr,)
core.CFRelease.restype = None


class LoginKeychain(Keyring):
    def set_password(self, service, username, password):
        raw = password.encode("utf-8")
        data = core.CFDataCreate(None, raw, len(raw))
        if not data:
            raise MemoryError()
        # Use the same service and account as the earlier CLI. Never delete
        # an existing secret to replace it, even if authorization fails.
        owned = [data]
        def query(**attrs):
            result = api.create_query(**attrs)
            if not result:
                raise MemoryError()
            owned.append(result)
            return result
        try:
            identity = dict(kSecClass=api.k_("kSecClassGenericPassword"),
                            kSecAttrService=service, kSecAttrAccount=username)
            value = dict(kSecValueData=ptr(data))
            status = security.SecItemUpdate(query(**identity), query(**value))
            if status == api.error.item_not_found:
                status = api.SecItemAdd(query(**identity, **value), None)
            api.Error.raise_for_status(status)
        finally:
            for item in reversed(owned):
                core.CFRelease(item)
