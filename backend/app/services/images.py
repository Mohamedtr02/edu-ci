"""Type réel et dimensions des images, lus dans le contenu (sans bibliothèque externe)."""
import re
import struct

ACTIVE_SVG = re.compile(rb"<script|javascript:|vbscript:|<foreignobject|<iframe|<embed|<object|<!entity|<[^>]*\son[a-z]+\s*=")
SIGNATURES = {".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".pdf": (b"%PDF",)}


def real_type_matches(ext: str, data: bytes) -> bool:
    if ext == ".svg":
        low = data.lower()
        # Contenu actif refusé : scripts, gestionnaires d'événements (onload=…), contenus HTML intégrés, entités XML.
        return b"<svg" in low[:4096] and not ACTIVE_SVG.search(low)
    sigs = SIGNATURES.get(ext)
    return sigs is None or data.startswith(sigs)


def dimensions(ext: str, data: bytes) -> tuple[int | None, int | None]:
    try:
        if ext == ".png" and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            return w, h
        if ext in (".jpg", ".jpeg"):
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                length = struct.unpack(">H", data[i + 2 : i + 4])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                    return w, h
                i += 2 + length
        if ext == ".svg":
            head = data[:4096].decode("utf-8", "ignore")
            w = re.search(r'\bwidth="([\d.]+)', head)
            h = re.search(r'\bheight="([\d.]+)', head)
            if w and h:
                return round(float(w.group(1))), round(float(h.group(1)))
            vb = re.search(r'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)', head)
            if vb:
                return round(float(vb.group(1))), round(float(vb.group(2)))
    except (struct.error, ValueError):
        pass
    return None, None
