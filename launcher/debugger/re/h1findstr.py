"""h1findstr.py <text> [...] - RVAs of ascii strings in H1Z1.exe data sections."""
import sys
import h1dis

pe = h1dis.pe()
for text in sys.argv[1:]:
    needle = text.encode()
    for s in pe.sections:
        data = s.get_data()
        i = data.find(needle)
        while i >= 0:
            if data[i - 1:i] in (b"\0", b""):
                print(f"{text}: {s.VirtualAddress + i:x} ({s.Name.rstrip(b'\0').decode()})")
            i = data.find(needle, i + 1)
