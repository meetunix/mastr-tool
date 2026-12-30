"""Read the records of a MaStR XML file one block at a time.

An XML parser cannot continue after an error, so parsing a whole file at once
means that a single broken record costs all records behind it. The files are
flat lists of records: they are cut into blocks at the end tag of a record, and
only the records of a block that cannot be parsed are looked at one by one.
"""

import codecs
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Iterator

# characters per block (about 150 solar units), bounds the memory of a worker
BLOCK_SIZE = 1 << 18

CHARACTER_REFERENCE = re.compile(r"&#(?:x([0-9a-fA-F]+)|([0-9]+));")
# everything outside of the "Char" production of XML 1.0
FORBIDDEN_CHARACTER = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def remove_forbidden_characters(xml: str) -> tuple[str, list[str]]:
    """Remove the characters XML 1.0 forbids, raw or as reference (&#x02;).

    Returns the cleaned text and the removed characters as U+XXXX.
    """
    removed = []

    def remove_reference(match: re.Match) -> str:
        code = int(match[1], 16) if match[1] else int(match[2])
        if code <= 0x10FFFF and not FORBIDDEN_CHARACTER.match(chr(code)):
            return match[0]
        removed.append(f"U+{code:04X}")
        return ""

    def remove_raw(match: re.Match) -> str:
        removed.append(f"U+{ord(match[0]):04X}")
        return ""

    xml = CHARACTER_REFERENCE.sub(remove_reference, xml)
    return FORBIDDEN_CHARACTER.sub(remove_raw, xml), removed


def detect_encoding(file: Path) -> str:
    """The dump is encoded as UTF-16 with BOM, everything else is read as UTF-8."""
    with open(file, "rb") as source:
        bom = source.read(2)
    return "utf-16" if bom in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) else "utf-8-sig"


def read_records(
    file: Path,
    record_tag: str,
    id_tag: str,
    on_repair: Callable[[str | None, list[str]], None],
    on_error: Callable[[str | None, Exception], None],
) -> Iterator[ET.Element]:
    """Yield all records of the file.

    on_repair is called with the ID of a record and the characters that had to
    be removed from it, on_error with the ID of a record that cannot be parsed
    and is left out. A file without the expected records or without a proper end
    raises an error: an unknown number of records is missing.
    """
    end_tag = f"</{record_tag}>"

    def parse_single(xml: str) -> ET.Element | None:
        try:
            return ET.fromstring(xml)
        except (ET.ParseError, UnicodeEncodeError):  # UnicodeEncodeError: unpaired surrogate
            pass
        match = re.search(rf"<{id_tag}>([^<]*)</{id_tag}>", xml)
        record_id = match[1] if match else None
        xml, removed = remove_forbidden_characters(xml)
        try:
            record = ET.fromstring(xml)
        except ET.ParseError as error:
            on_error(record_id, error)
            return None
        on_repair(record_id, removed)
        return record

    def parse_block(xml: str) -> Iterator[ET.Element]:
        try:
            yield from ET.fromstring(f"<records>{xml}</records>")
            return
        except (ET.ParseError, UnicodeEncodeError):
            pass
        for part in xml.split(end_tag)[:-1]:
            record = parse_single(part + end_tag)
            if record is not None:
                yield record

    # surrogatepass: an unpaired surrogate is a problem of a single record
    with open(file, encoding=detect_encoding(file), errors="surrogatepass", newline="") as source:
        buffer = source.read(BLOCK_SIZE)
        # skip the XML declaration and the start tag of the root element
        first_record = re.search(rf"<{record_tag}[\s/>]", buffer)
        if first_record is None:
            if source.read(1):
                raise ValueError(f"no <{record_tag}> found in the first {BLOCK_SIZE} characters")
            ET.parse(file)  # an empty list is fine, a damaged file is not
            return
        buffer = buffer[first_record.start() :]
        while True:
            end = buffer.rfind(end_tag)
            if end >= 0:
                end += len(end_tag)
                yield from parse_block(buffer[:end])
                buffer = buffer[end:]
            data = source.read(BLOCK_SIZE)
            if not data:
                break
            buffer += data

    if not re.fullmatch(r"\s*</[^<>]+>\s*", buffer):
        raise ValueError(f"incomplete file, unexpected end: {buffer[-200:]!r}")
