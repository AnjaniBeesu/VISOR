"""Check CUDA in a short-lived process so a driver failure cannot hang the report."""

import ctypes
import sys


def cuda_available() -> bool | None:
    try:
        if sys.platform == "win32":
            driver = ctypes.WinDLL("nvcuda.dll")
        else:
            driver = ctypes.CDLL("libcuda.so.1")
    except PermissionError:
        return None
    except OSError:
        # Without a loadable driver, CUDA is unavailable to this process.
        return False

    status = driver.cuInit(0)
    if status == 100:  # CUDA_ERROR_NO_DEVICE
        return False
    if status != 0:
        return None
    count = ctypes.c_int()
    if driver.cuDeviceGetCount(ctypes.pointer(count)) != 0:
        return None
    return count.value > 0


if __name__ == "__main__":
    print(cuda_available())
